"""Launch a collection playbook the way ansible-role's ``scripts/run.sh`` does.

ansible-role (the OpenTofu module that runs this collection) installs the collection
with ``ansible-galaxy collection install --no-deps -p <dir> <source>``, writes the
inventory, the limit and the variables to files, and runs ``ansible-playbook <playbook>
-i inventory.json --limit @limit -e @vars.json`` with ``ANSIBLE_CONFIG``
(``tests/ansible.cfg``, a copy of ansible-role's file) and ``ANSIBLE_COLLECTIONS_PATH``
on the install directory. The controller tier uses this launcher so it exercises the
collection exactly as consumers receive it.

The toolchain is the test venv's (``tests/requirements.txt`` pins the same ``ansible``
and ``ansible-core`` as ansible-role's ``requirements.txt``).
"""

from __future__ import annotations

import atexit
import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ANSIBLE_CONFIG = Path(__file__).resolve().with_name("ansible.cfg")
BIN = Path(sys.executable).parent
PLAYBOOK_TIMEOUT_SECONDS = 900


@functools.cache
def session_collections() -> Path:
    """Install this repository once per test session; removed when the session exits."""
    directory = Path(tempfile.mkdtemp(prefix="wgmesh-collections-"))
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    subprocess.run(
        [
            str(BIN / "ansible-galaxy"),
            "collection",
            "install",
            "--no-deps",
            "--force",
            "-p",
            str(directory),
            str(REPO_ROOT),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=os.environ | {"ANSIBLE_CONFIG": str(ANSIBLE_CONFIG)},
        timeout=120,
    )
    return directory


def run_playbook(
    fqcn: str,
    inventory: dict[str, Any],
    limit: list[str],
    extra_vars: dict[str, Any],
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``fqcn`` like ansible-role and return the result without raising on it.

    ``inventory`` has the shape of ansible-role's ``local.inventory``
    (``{"all": {"hosts": {name: hostvars}}}``); an empty ``limit`` runs every host.
    ``env`` is merged over the inherited environment.
    """
    work = Path(tempfile.mkdtemp(prefix="wgmesh-run-"))
    try:
        files = {
            "inventory.json": json.dumps(inventory),
            "vars.json": json.dumps(extra_vars),
            "limit": "\n".join(limit),
        }
        for name, content in files.items():
            path = work / name
            path.write_text(content, encoding="utf-8")
            path.chmod(0o600)
        command = [
            str(BIN / "ansible-playbook"),
            fqcn,
            "-i",
            str(work / "inventory.json"),
        ]
        if limit:
            command += ["--limit", f"@{work / 'limit'}"]
        command += ["-e", f"@{work / 'vars.json'}"]
        environment = os.environ | {
            "ANSIBLE_CONFIG": str(ANSIBLE_CONFIG),
            "ANSIBLE_COLLECTIONS_PATH": str(session_collections()),
        }
        environment.update(env or {})
        return subprocess.run(
            command,
            cwd=work,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=PLAYBOOK_TIMEOUT_SECONDS,
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)
