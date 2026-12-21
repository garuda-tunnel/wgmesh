"""Exercise the input guards of ``infra.wgmesh.mesh`` before any host change.

The ``Inputs`` play (role ``mesh``, entry ``inputs``) validates every input: types
through the role's ``meta/argument_specs.yml``, everything else through asserts on the
controller. Each case runs the installed collection through ``tests/launch.py`` (the
ansible-role launch) and reads the ``json`` stdout callback. A rejected input fails in a
task of ``Inputs`` and no later play has a result for the node. An accepted input passes
every guard and first fails in play ``Mesh``: waiting for the SSH of the unroutable node
(TEST-NET-1) times out after ``mesh_connection_seconds`` (1 here).

Run with ``.venv/bin/pytest tests/controller/test_input_guards.py``.
"""

from __future__ import annotations

import json
import secrets
from typing import TYPE_CHECKING, Any

import pytest

# tests/ is on the pytest pythonpath (pyproject.toml).
from launch import run_playbook

if TYPE_CHECKING:
    from pathlib import Path

PLAYBOOK = "infra.wgmesh.mesh"
INPUTS_PLAY = "Inputs"
MESH_PLAY = "Mesh"
WAIT_TASK = "infra.wgmesh.mesh : Wait for the node's SSH"
NODE: dict[str, Any] = {
    "ansible_host": "192.0.2.10",
    "ansible_port": 22,
    "ansible_user": "admin",
    "ansible_ssh_private_key_file": "/nonexistent/key",
    "ansible_host_key_checking": True,
    "ansible_ssh_common_args": "-o StrictHostKeyChecking=yes",
}
PUBLIC_KEY = "cHVibGljLWtleS1vZi10aGUtb3V0MS1maXh0dXJlLTA="
LINK: dict[str, Any] = {
    "peer": "out1",
    "peer_address": "10.200.0.11",
    "peer_public_key": PUBLIC_KEY,
    "listen_port": 51811,
    "endpoint": "203.0.113.42:51810",
}
BASE_VARS: dict[str, Any] = {
    "mesh_node": "hub",
    "mesh_address": "10.200.0.10",
    "mesh_subnet": "10.200.0.0/24",
    "mesh_public_key": "cHVibGljLWtleS1vZi10aGUtaHViLWZpeHR1cmUtMDA=",
    "mesh_ospf_key_sha256": "0" * 64,
    "mesh_connection_seconds": 1,
    "mesh_links": [
        LINK,
        LINK | {"peer": "out2", "peer_address": "10.200.0.12", "listen_port": 51812},
    ],
}
SECOND = LINK | {"peer": "out2", "peer_address": "10.200.0.12"}

REJECTED: dict[str, tuple[dict[str, Any], str]] = {
    # case: (extra-var overrides, text the failure must contain)
    "rejects_bad_node_name": ({"mesh_node": "Hub"}, "mesh_node"),
    "rejects_13_character_node_name": ({"mesh_node": "a" * 13}, "mesh_node"),
    "rejects_address_with_prefix": ({"mesh_address": "10.200.0.10/24"}, "mesh_address"),
    "rejects_subnet_without_prefix": ({"mesh_subnet": "10.200.0.0"}, "mesh_subnet"),
    "rejects_mtu_1501": ({"mesh_mtu": 1501}, "mesh_mtu"),
    "rejects_empty_links": ({"mesh_links": []}, "mesh_links"),
    "rejects_duplicate_listen_port": ({"mesh_links": [LINK, SECOND]}, "listen_port"),
    "rejects_link_to_itself": (
        {"mesh_links": [LINK | {"peer": "hub"}]},
        "mesh_links",
    ),
    "rejects_peer_with_own_address": (
        {"mesh_links": [LINK | {"peer_address": "10.200.0.10"}]},
        "mesh_links",
    ),
    "rejects_bad_public_key": (
        {"mesh_links": [LINK | {"peer_public_key": "short"}]},
        "mesh_links",
    ),
    "rejects_endpoint_without_port": (
        {"mesh_links": [LINK | {"endpoint": "203.0.113.42"}]},
        "mesh_links",
    ),
    "rejects_relative_key_path": (
        {"mesh_private_key_file": "keys/hub.key"},
        "mesh_private_key_file",
    ),
    "rejects_bad_before_unit": ({"mesh_before_units": ["k3s"]}, "mesh_before_units"),
    "rejects_zero_connection_wait": (
        {"mesh_connection_seconds": 0},
        "mesh_connection_seconds",
    ),
    "rejects_underlay_name_with_space": (
        {"mesh_underlay_interface": "eth0 up"},
        "mesh_underlay_interface",
    ),
    "rejects_link_as_underlay": (
        {"mesh_underlay_interface": "wg-out1"},
        "mesh_underlay_interface",
    ),
    "rejects_txqueuelen_below_1000": (
        {"mesh_underlay_interface": "eth0", "mesh_underlay_txqueuelen": 999},
        "mesh_underlay_txqueuelen",
    ),
}
ACCEPTED: dict[str, dict[str, Any]] = {
    "accepts_valid_inputs": {},
    "accepts_hostname_endpoint_and_custom_units": {
        "mesh_links": [LINK | {"endpoint": "node-b.example.net:51810"}],
        "mesh_before_units": ["stub.service"],
    },
    "accepts_underlay_interface": {"mesh_underlay_interface": "ens4"},
}


@pytest.fixture
def key_files(tmp_path: Path) -> dict[str, str]:
    """Write a throwaway private key and OSPF key, as the caller's controller files."""
    private = tmp_path / "hub.key"
    private.write_text("cHJpdmF0ZS1rZXktb2YtdGhlLWh1Yi1maXh0dXJlLTA=\n", "utf-8")
    ospf = tmp_path / "ospf.key"
    ospf.write_text(secrets.token_hex(8), "utf-8")
    for path in (private, ospf):
        path.chmod(0o600)
    return {"mesh_private_key_file": str(private), "mesh_ospf_key_file": str(ospf)}


def run_mesh(variables: dict[str, Any]) -> tuple[str, list[tuple[str, str, Any]]]:
    """Run the playbook on ``NODE``; return its output and (play, task, result)."""
    result = run_playbook(
        fqcn=PLAYBOOK,
        inventory={"all": {"hosts": {"node": NODE}}},
        limit=["node"],
        extra_vars=variables,
        env={"ANSIBLE_STDOUT_CALLBACK": "json"},
    )
    assert result.returncode != 0, result.stdout + result.stderr
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"no json report:\n{result.stdout}\n{result.stderr}")
    return result.stdout + result.stderr, [
        (play["play"]["name"], task["task"]["name"], task["hosts"]["node"])
        for play in report["plays"]
        for task in play["tasks"]
        if "node" in task["hosts"]
    ]


def first_failure(results: list[tuple[str, str, Any]]) -> tuple[int, str, str, Any]:
    """Return index, play, task and result of the first failed or unreachable task."""
    for index, (play, task, outcome) in enumerate(results):
        if outcome.get("failed") or outcome.get("unreachable"):
            return index, play, task, outcome
    return pytest.fail(f"no task failed: {results}")


@pytest.mark.parametrize(("overrides", "named"), REJECTED.values(), ids=REJECTED.keys())
def test_mesh_inputs_rejected(
    overrides: dict[str, Any], named: str, key_files: dict[str, str]
) -> None:
    """Verify an invalid input fails in the ``Inputs`` play, naming the input.

    Validates: argument specs plus asserts, and the rule that every input check runs
        before the first task that reaches the node.
    Code: roles/mesh/meta/argument_specs.yml (entry ``inputs``);
        roles/mesh/tasks/inputs.yml; playbooks/mesh.yml (play ``Inputs``)

    Assertion: the first failure is a failed (not unreachable) task of ``Inputs`` whose
    message names the input, and no later play has a result. A guard that moved into
    ``Mesh`` would fail there, after the SSH wait, instead.

    Method:
    1. Arrange: the valid base inputs with one case's override.
    2. Act: run the playbook against the unroutable node.
    3. Assert: failing play, task kind, the named input, no later results.
    """
    _, results = run_mesh(BASE_VARS | key_files | overrides)

    index, play, task, outcome = first_failure(results)
    assert play == INPUTS_PLAY, (task, outcome)
    assert outcome.get("failed"), (task, outcome)
    assert not outcome.get("unreachable"), (task, outcome)
    assert named in str(outcome.get("msg")), (task, outcome)
    assert all(later == INPUTS_PLAY for later, _, _ in results[index:]), results


@pytest.mark.parametrize(
    ("file_key", "value"),
    [
        ("mesh_private_key_file", "not-a-key-" + secrets.token_hex(8)),
        ("mesh_ospf_key_file", secrets.token_hex(9)),
        ("mesh_ospf_key_file", secrets.token_hex(4) + " " + secrets.token_hex(4)),
    ],
    ids=[
        "rejects_bad_private_key",
        "rejects_17_char_ospf_key",
        "rejects_ospf_space",
    ],
)
def test_mesh_rejects_bad_key_contents_without_leaking_them(
    file_key: str, value: str, key_files: dict[str, str]
) -> None:
    """Refuse malformed key file contents under ``no_log``, before reaching the node.

    Validates: the key files are read on the controller only; a WireGuard key must be
        44 base64 characters, an FRR MD5 key 1 to 16 printable characters without
        whitespace. The contents never reach the output.
    Code: roles/mesh/tasks/inputs.yml

    Assertion: the first failure is a censored, failed task of ``Inputs``; no later
    play runs; the file contents appear nowhere in the callback output.
    """
    path = key_files[file_key]
    with open(path, "w", encoding="utf-8") as handle:  # noqa: PTH123 - str path
        handle.write(value)

    output, results = run_mesh(BASE_VARS | key_files)

    index, play, task, outcome = first_failure(results)
    assert play == INPUTS_PLAY, (task, outcome)
    assert outcome.get("failed"), (task, outcome)
    assert outcome.get("censored"), (task, outcome)
    assert all(later == INPUTS_PLAY for later, _, _ in results[index:]), results
    assert value not in output


def test_mesh_rejects_a_missing_key_file(
    key_files: dict[str, str], tmp_path: Path
) -> None:
    """Refuse a key path that is not a readable file on the controller.

    Validates: the caller hands paths; a missing file is reported by path.
    Code: roles/mesh/tasks/inputs.yml

    Assertion: the first failure is a failed task of ``Inputs`` naming the path.
    """
    missing = str(tmp_path / "absent" / "ospf.key")

    _, results = run_mesh(BASE_VARS | key_files | {"mesh_ospf_key_file": missing})

    _, play, task, outcome = first_failure(results)
    assert play == INPUTS_PLAY, (task, outcome)
    assert outcome.get("failed"), (task, outcome)
    assert missing in str(outcome.get("msg")), (task, outcome)


@pytest.mark.parametrize("overrides", ACCEPTED.values(), ids=ACCEPTED.keys())
def test_mesh_inputs_accepted(
    overrides: dict[str, Any], key_files: dict[str, str]
) -> None:
    """Verify valid inputs pass every guard of ``Inputs``.

    Validates: the guards refuse only what they must (a hostname endpoint and a custom
        unit list are valid).
    Code: roles/mesh/tasks/inputs.yml; playbooks/mesh.yml

    Assertion: no task failed in ``Inputs``; the first failure is the SSH wait, the
    first task of ``Mesh``, timing out: nothing touches a node before it answers.
    """
    _, results = run_mesh(BASE_VARS | key_files | overrides)

    _, play, task, outcome = first_failure(results)
    assert (play, task) == (MESH_PLAY, WAIT_TASK), (task, outcome)
    assert outcome.get("failed"), (task, outcome)
