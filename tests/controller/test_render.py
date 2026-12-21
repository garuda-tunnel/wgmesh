"""Render the files of role ``mesh`` on the controller and check their contract.

Covers the netplan file (dummy interface, unnumbered WireGuard links), the FRR config
(OSPF over the links, MD5, the route source), the sysctl drop-in, the FRR ordering
drop-in and the udev rule of the underlay transmit queue. The templates run through
Ansible's real ``template`` action in ``render_mesh.yml`` with the role's defaults and
constants. Not covered here: netplan and FRR accepting the files and building the
mesh, and udev applying the rule (the consumer's stand), and the playbook's input
guards (``test_input_guards.py``).

Run with ``.venv/bin/pytest tests/controller/test_render.py``.
"""

from __future__ import annotations

import configparser
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

HERE = Path(__file__).parent
# Fixture values, not keys: gitleaks generic-api-key allowed per line.
PRIVATE_KEY = "cHJpdmF0ZS1rZXktb2YtdGhlLWh1Yi1maXh0dXJlLTA="  # gitleaks:allow
OUT1_KEY = "cHVibGljLWtleS1vZi10aGUtb3V0MS1maXh0dXJlLTA="  # gitleaks:allow
OUT2_KEY = "cHVibGljLWtleS1vZi10aGUtb3V0Mi1maXh0dXJlLTA="  # gitleaks:allow
OSPF_KEY = "fixtureospfkey16"  # gitleaks:allow
CASE: dict[str, Any] = {
    "mesh_node": "hub",
    "mesh_address": "10.200.0.10",
    "mesh_subnet": "10.200.0.0/24",
    "mesh_public_key": "cHVibGljLWtleS1vZi10aGUtaHViLWZpeHR1cmUtMDA=",
    "mesh_links": [
        {
            "peer": "out1",
            "peer_address": "10.200.0.11",
            "peer_public_key": OUT1_KEY,
            "listen_port": 51811,
            "endpoint": "203.0.113.42:51810",
        },
        {
            "peer": "out2",
            "peer_address": "10.200.0.12",
            "peer_public_key": OUT2_KEY,
            "listen_port": 51812,
            "endpoint": "203.0.113.43:51810",
        },
    ],
    "mesh_underlay_interface": "ens4",
    "mesh_private_key": PRIVATE_KEY,
    "mesh_ospf_key": OSPF_KEY,
}
ROLE = HERE.parent.parent / "roles" / "mesh"
# udev's own rule that gives a network interface its final NAME.
UDEV_NAMING_RULES = "80-net-setup-link.rules"


def render(tmp_path: Path) -> Path:
    """Render the role templates for ``CASE``; return their directory."""
    output = tmp_path / "rendered"
    output.mkdir()
    varfile = tmp_path / "vars.json"
    varfile.write_text(
        json.dumps(CASE | {"output_dir": str(output)}),
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            str(Path(sys.executable).parent / "ansible-playbook"),
            "-i",
            "localhost,",
            str(HERE / "render_mesh.yml"),
            "-e",
            f"@{varfile}",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return output


def frr_blocks(text: str) -> dict[str, list[str]]:
    """Split an FRR config into ``{block header: its indented lines}``."""
    blocks: dict[str, list[str]] = {}
    current: list[str] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("!"):
            continue
        if line.startswith(" "):
            current.append(line.strip())
        elif line != "exit":
            current = blocks.setdefault(line, [])
    return blocks


def test_netplan_has_the_dummy_and_one_unnumbered_link_per_peer(
    tmp_path: Path,
) -> None:
    """Verify the netplan file of a node: ``mesh0`` plus one WireGuard link per peer.

    Validates: D1 (one point-to-point interface per peer, ``allowed-ips`` 0.0.0.0/0, no
        routes from it), D2 (unnumbered: every interface carries the node /32), D4 (the
        ``unreachable`` subnet route on ``mesh0``), D6 (the caller's port and endpoint
        verbatim), D9 (MTU 1380).
    Code: roles/mesh/templates/netplan.yaml.j2

    Assertion: the parsed YAML has exactly ``mesh0`` as a dummy device with the /32 and
    the unreachable subnet route, and exactly ``wg-out1``/``wg-out2`` as WireGuard
    tunnels with the private key, the caller's port, the /32, MTU 1380 and one peer
    each (public key, ``0.0.0.0/0``, endpoint); no tunnel has routes or a table.

    Method:
    1. Arrange: node hub (.10) with links to out1 (.11) and out2 (.12).
    2. Act: render and parse the YAML.
    3. Assert: the structure above.
    """
    plan = yaml.safe_load((render(tmp_path) / "netplan.yaml").read_text("utf-8"))

    network = plan["network"]
    assert network["version"] == 2
    assert network["dummy-devices"] == {
        "mesh0": {
            "mtu": 1380,
            "addresses": ["10.200.0.10/32"],
            "routes": [{"to": "10.200.0.0/24", "type": "unreachable"}],
        }
    }
    expected = {
        "wg-out1": (51811, OUT1_KEY, "203.0.113.42:51810"),
        "wg-out2": (51812, OUT2_KEY, "203.0.113.43:51810"),
    }
    assert set(network["tunnels"]) == set(expected)
    for name, (port, public, endpoint) in expected.items():
        assert network["tunnels"][name] == {
            "mode": "wireguard",
            "port": port,
            "key": PRIVATE_KEY,
            "mtu": 1380,
            "addresses": ["10.200.0.10/32"],
            "peers": [
                {
                    "keys": {"public": public},
                    "allowed-ips": ["0.0.0.0/0"],
                    "endpoint": endpoint,
                }
            ],
        }, name


def test_frr_runs_authenticated_ospf_on_the_links_only(tmp_path: Path) -> None:
    """Verify the FRR config: OSPF with MD5 on every link, node /32s only, route source.

    Validates: D3 (area 0, router-id, point-to-point, hello 1 / dead 4, ``mesh0``
        passive, MD5 on every link, no redistribution) and D4 (routes installed with
        ``src`` = the node address).
    Code: roles/mesh/templates/frr.conf.j2

    Assertion: ``router ospf`` has the router-id; ``mesh0`` is in area 0 and passive;
    each ``wg-*`` block holds area 0, point-to-point, hello 1, dead 4,
    message-digest auth and key 1 with the OSPF key; a route-map sets
    ``src 10.200.0.10`` and is applied by ``ip protocol ospf``; neither
    ``redistribute`` nor ``default-information`` appears anywhere.
    """
    text = (render(tmp_path) / "frr.conf").read_text("utf-8")
    blocks = frr_blocks(text)

    assert "ospf router-id 10.200.0.10" in blocks["router ospf"]
    assert set(blocks["interface mesh0"]) == {"ip ospf area 0", "ip ospf passive"}
    for peer in ("out1", "out2"):
        assert set(blocks[f"interface wg-{peer}"]) == {
            "ip ospf area 0",
            "ip ospf network point-to-point",
            "ip ospf hello-interval 1",
            "ip ospf dead-interval 4",
            "ip ospf authentication message-digest",
            f"ip ospf message-digest-key 1 md5 {OSPF_KEY}",
        }, peer
    route_maps = [header for header in blocks if header.startswith("route-map ")]
    assert len(route_maps) == 1
    assert blocks[route_maps[0]] == ["set src 10.200.0.10"]
    name = route_maps[0].split()[1]
    assert f"ip protocol ospf route-map {name}" in blocks
    assert "redistribute" not in text
    assert "default-information" not in text


def test_sysctl_drop_in_relaxes_only_the_managed_links(tmp_path: Path) -> None:
    """Verify the sysctl drop-in names exactly the managed links.

    Validates: D5: the role owns only its links' ``rp_filter``; host-wide keys belong
        to the host bootstrap.
    Code: roles/mesh/templates/sysctl.conf.j2

    Assertion: the non-comment lines are exactly one
    ``net.ipv4.conf.wg-<peer>.rp_filter = 0`` per link: no glob, no host-wide key.
    """
    text = (render(tmp_path) / "sysctl.conf").read_text("utf-8")
    lines = [
        line for line in text.splitlines() if line.strip() and not line.startswith("#")
    ]

    assert sorted(lines) == [
        "net.ipv4.conf.wg-out1.rp_filter = 0",
        "net.ipv4.conf.wg-out2.rp_filter = 0",
    ]


def test_frr_starts_before_the_listed_units_without_a_dependency(
    tmp_path: Path,
) -> None:
    """Verify the FRR drop-in orders the listed units after FRR and nothing else.

    Validates: ``mesh_before_units`` start after the host routing; an FRR restart
        never restarts them (ordering only).
    Code: roles/mesh/templates/frr-order.conf.j2

    Assertion: the drop-in has only ``[Unit]`` with ``Before`` = the default list.
    """
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.read_string((render(tmp_path) / "frr-order.conf").read_text("utf-8"))

    assert parser.sections() == ["Unit"]
    assert dict(parser["Unit"]) == {"before": "k3s.service k3s-agent.service"}


def test_udev_rule_sets_the_underlay_queue_once_the_nic_is_named(
    tmp_path: Path,
) -> None:
    """Verify the udev rule lengthens the named underlay NIC's queue after naming.

    Validates: the underlay NIC keeps ``mesh_underlay_txqueuelen`` after a reboot or a
        re-added NIC; WireGuard's bursts overflow the default queue of 1000 and drop.
    Code: roles/mesh/templates/udev.rules.j2, roles/mesh/vars/main.yml
        (``mesh_udev_rules_file``)

    Assertion: the only rule matches ``add`` events of the net device named
    ``mesh_underlay_interface`` and writes ``tx_queue_len`` = the default 10000; the
    rules file sorts after udev's naming rules, without which ``NAME`` is still empty.
    """
    text = (render(tmp_path) / "udev.rules").read_text("utf-8")
    rules = [
        line for line in text.splitlines() if line.strip() and not line.startswith("#")
    ]
    constants = yaml.safe_load((ROLE / "vars" / "main.yml").read_text("utf-8"))

    assert len(rules) == 1
    assert sorted(part.strip() for part in rules[0].split(",")) == [
        'ACTION=="add"',
        'ATTR{tx_queue_len}="10000"',
        'NAME=="ens4"',
        'SUBSYSTEM=="net"',
    ]
    assert Path(constants["mesh_udev_rules_file"]).name > UDEV_NAMING_RULES
