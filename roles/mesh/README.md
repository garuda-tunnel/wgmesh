# Role `mesh`

Joins the node to a full mesh of kernel WireGuard point-to-point links routed
by OSPF. Run by `playbooks/mesh.yml`: entry `inputs` in play `Inputs`, entry
`main` in play `Mesh`.

## What it installs

| Path | What |
|---|---|
| packages `wireguard-tools`, `frr`, `frr-pythontools`, `iputils-ping` | From the distribution archive (`frr-reload.py`; `ping` for the underlay check). |
| `/etc/sysctl.d/60-wgmesh.conf` | `net.ipv4.conf.wg-<peer>.rp_filter = 0` per link, nothing host-wide. Written before the links exist: udev applies it when a link is created. |
| `/etc/netplan/60-wgmesh.yaml` (`root:root 0600`) | Dummy `mesh_interface` with the node /32 and an `unreachable` route for `mesh_subnet`; one WireGuard tunnel `wg-<peer>` per link with the node /32, the private key, its `listen_port`, and one peer (`allowed-ips: 0.0.0.0/0`, the `endpoint`). |
| `/etc/frr/daemons` | `ospfd=yes`. |
| `/etc/frr/frr.conf` (`frr:frr 0640`) | OSPF area 0, router-id = the node address; `mesh_interface` passive; on every link point-to-point, hello 1 s, dead 4 s, MD5 key 1; routes installed with `src` = the node address. |
| `/etc/systemd/system/frr.service.d/10-wgmesh.conf` | `Before=` the units in `mesh_before_units`. |
| `/etc/udev/rules.d/90-wgmesh.rules` (only with `mesh_underlay_interface`) | Sets the underlay NIC's `tx_queue_len` to `mesh_underlay_txqueuelen` (10000) whenever the NIC appears; the role also sets it at once with `ip link`. WireGuard hands encrypted packets to the NIC in bursts that overflow the default queue of 1000. netplan has no setting for it, and a `.link` file of ours would replace netplan's (only the first matching `.link` applies). |

netplan renders its own copy of each link, private key included, into
`/run/systemd/network/` (tmpfs); that copy is netplan's.

## Invariants

- **Waits for the node.** The first task waits up to `mesh_connection_seconds`
  (300) for SSH, so a run right after a reboot or a cloud resize does not fail.

- **Kernel data plane.** networkd owns the links; FRR only routes. An FRR
  restart does not drop a tunnel, and no user-space process carries packets.
- **Routing, not cryptokey routing.** Every link allows `0.0.0.0/0` and
  networkd installs no route for it: the link carries whatever OSPF routes
  into it, so a blocked direct path fails over to transit through another
  node (dead interval 4 s).
- **Node addresses only.** OSPF advertises the /32s of the mesh interfaces
  and nothing else: no `redistribute`, no default route. A mesh address
  without a route hits the `unreachable` subnet route instead of the default
  route.
- **Authenticated OSPF.** A node forwards foreign packets into its links, so
  arriving on a link proves nothing: every link requires the MD5 key.
- **Apply every run.** `netplan apply`, `sysctl -p` and `frr-reload.py` run on
  every run, not from handlers: a run interrupted after a file was written
  still applies on retry. An unchanged file changes nothing on the node.
- **No `systemctl reload frr`** ([workaround](../../WORKAROUNDS.md#frr-reload)):
  the role restarts FRR only while the host's FRR runs no ospfd (first run;
  read with `vtysh -c "show daemons"`, which ignores FRR containers on the
  node) and otherwise applies the config with `frr-reload.py`. It fails when
  ospfd is still not running afterwards.
- **Ordering only.** The FRR drop-in orders the listed units after FRR and
  never makes them depend on it.
- **Keys stay on the controller side.** Only paths are inputs. The files are
  read on the controller with `no_log` and written only into the netplan file
  and `frr.conf`. `frr-reload.py` runs at log level `warning` (at `info` it
  logs every added line, the key with it) and under `no_log`; on a failure
  read `/var/log/frr/frr-reload.log` on the node, which can then hold the
  failing line. While it runs, the key also passes through FRR's own reload
  temp files and `vtysh` arguments on the node.
- **Inputs before changes.** Play `Inputs` checks every input and the key
  file contents on the controller before any node is contacted.
- **The underlay carries the mesh's packets.** After configuring the node, the
  role pings each peer's underlay address (the `endpoint` without its port)
  with `mesh_mtu + 60` bytes (a full-size mesh packet encrypted by WireGuard)
  and DF set, up to 3 probes. No reply fails the run: lower `mesh_mtu` or fix
  the path. A peer that answers no plain ping cannot be judged (down, or ICMP
  filtered): the role warns and leaves that path unchecked, and never fails
  for it.

## Shortcuts

- `shortcut: no removal; before the run that drops a peer from mesh_links,
  run "ip link delete wg-<peer>" on the node, else frr-reload.py cannot delete
  the live interface and the run fails (after such a failure, also restart
  frr: the reload leaves FRR's config datastore locked); upgrade when nodes
  leave a live mesh often.`
- `shortcut: every node needs a reachable endpoint; upgrade with optional
  endpoints when a node sits behind NAT.`

## Variables

Inputs, types and defaults: [`meta/argument_specs.yml`](meta/argument_specs.yml)
(defaults in [`defaults/main.yml`](defaults/main.yml)); render with
`ansible-doc -t role -r roles mesh`. Constants (paths, OSPF timers):
[`vars/main.yml`](vars/main.yml).
