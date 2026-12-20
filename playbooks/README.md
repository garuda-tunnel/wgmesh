# Collection playbooks

The supported launcher is `ansible-role` v1.0.1. It installs the collection
with `--no-deps` and launches its FQCN with a static inventory, a limit file
and JSON extra vars:

```sh
ansible-playbook infra.wgmesh.mesh -i inventory.json --limit @limit -e @vars.json
```

All plays target `hosts: all`: the inventory has no custom groups. Top-level
extra vars override host vars and cannot be replaced by `set_fact`.
Connection settings come exclusively from the inventory.

## `mesh`: plays in order

| Play | User | Tags | Responsibilities |
|---|---|---|---|
| `Inputs` | Controller only | `always` | [`mesh`, entry `inputs`](../roles/mesh/README.md): validate every input and the key files on the controller. Connects to no node and changes nothing. |
| `Mesh` | Inventory user with `become` | none | [`mesh`](../roles/mesh/README.md): install the packages, the sysctl drop-in, the netplan file and the FRR config; apply netplan and the FRR config (`frr-reload.py`). |

`Mesh` uses the documented play-level `become` exception in
[`AGENTS.md`](../AGENTS.md).
