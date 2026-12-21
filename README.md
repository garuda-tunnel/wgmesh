# infra.wgmesh

Generic Ansible collection that joins apt-based hosts with systemd-networkd and
netplan (Ubuntu) to a host-level full mesh: one kernel WireGuard
point-to-point link per peer, routed by OSPF in FRR. Ansible runs on the
controller, not on the target.

Playbook: **`infra.wgmesh.mesh`**. Each node gets a dummy interface `mesh0`
with its mesh address /32 and one unnumbered link `wg-<peer>` per other node.
OSPF advertises the node addresses only, so traffic between two nodes takes
the direct link while it works and moves to a path through a third node within
seconds when it does not.

## Usage

Use `ansible-role` v1.0.1 with this repository as its collection source, one
call per node (the links and keys differ per node). The caller computes the
ports and endpoints and generates the keys.

```hcl
module "mesh" {
  source = "git::https://github.com/garuda-tunnel/ansible-role.git?ref=v1.0.1"

  collection = {
    source = "git+https://github.com/garuda-tunnel/wgmesh.git"
    ref    = "v1.0.3"
  }
  playbook = "infra.wgmesh.mesh"
  hosts = {
    hub = {
      address              = "192.0.2.10"
      user                 = "admin"
      ssh_private_key_file = "/secure/controller.ed25519"
    }
  }
  limit      = ["hub"]
  generation = "instance-0001"
  vars = {
    mesh_node            = "hub"
    mesh_address         = "10.200.0.10"
    mesh_subnet          = "10.200.0.0/24"
    mesh_public_key      = "<hub public key>"
    mesh_ospf_key_sha256 = "<sha256 of the OSPF key>"
    mesh_links = [{
      peer            = "edge1"
      peer_address    = "10.200.0.11"
      peer_public_key = "<edge1 public key>"
      listen_port     = 51811               # this node's port for the link
      endpoint        = "192.0.2.11:51810"  # edge1's port for the link
    }]
    mesh_private_key_file = "/secure/mesh/hub.key"
    mesh_ospf_key_file    = "/secure/mesh/ospf.key"
  }
}
```

- Every node needs an endpoint reachable from every other node (no NAT
  traversal), and both ends of a link must agree: A's `endpoint` for B is
  B's `listen_port` for A.
- The keys are controller files: the inputs carry paths only. The public key
  and the OSPF key hash are inputs so that a rotation re-runs the role.
- The host must forward IPv4 (`net.ipv4.ip_forward = 1`) for transit and must
  not filter reverse paths host-wide (`net.ipv4.conf.all.rp_filter = 0`): those
  host-wide settings are the caller's. The role relaxes only its own links.
- The inventory user needs passwordless sudo.
- The role checks that the underlay carries `mesh_mtu + 60` bytes to each
  peer (a DF ping) and fails when a path does not; a peer that answers no
  ping at all is only reported.
- systemd 257 or later: older systemd-networkd does not apply a changed
  `.netdev` (key, port, endpoint) to an existing link until a reboot.

Inputs: [`roles/mesh/meta/argument_specs.yml`](roles/mesh/meta/argument_specs.yml).
Plays: [`playbooks/README.md`](playbooks/README.md). Behaviour and invariants:
[`roles/mesh/README.md`](roles/mesh/README.md).

## Development

Rules: [`AGENTS.md`](AGENTS.md). Tests: [`tests/README.md`](tests/README.md).
Lint and controller tests run locally and in CI. The mesh itself is proven on
the consumer's disposable stand, never on a workstation.
