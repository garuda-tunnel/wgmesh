# Tests

Python tiers share the pinned controller toolchain in `requirements.txt`:

```sh
uv venv
uv pip install -r tests/requirements.txt
```

Run from the repository root. Use a private, short pytest base directory:
shared temporary directories may be swept while tests are running.

```sh
test_tmp=$(mktemp -d)
.venv/bin/ansible-lint
.venv/bin/ruff format --check tests
.venv/bin/ruff check tests
.venv/bin/mypy
.venv/bin/vulture
.venv/bin/pytest tests/controller --basetemp="$test_tmp/controller"
```

There is no coverage or mutation run (gfn-python's pytest-cov, mutmut,
pytest_deduplicate): the Python code is test harness, and the production
Ansible runs in subprocesses. There is no Molecule tier: the mesh is proven
end to end on the consumer's disposable stand.

## Controller tier (`controller/`)

- `test_input_guards.py` launches the installed `infra.wgmesh.mesh` against
  an unroutable documentation address and reads the JSON callback. Rejections
  must fail in `Inputs` with a message naming the input (invalid key contents
  are censored with `no_log` and never printed); accepted inputs must get to
  the first task of `Mesh` (unreachable).
- `test_render.py` renders the role templates through `render_mesh.yml` and
  checks the netplan file, the FRR config, the sysctl drop-in and the FRR
  ordering drop-in: what the role writes, not what netplan or FRR make of it.

`launch.py` installs the working tree once per session with
`ansible-galaxy collection install --no-deps` and launches playbooks with the
same `ansible.cfg`, inventory shape and
`-i inventory.json --limit @limit -e @vars.json` form as ansible-role.
