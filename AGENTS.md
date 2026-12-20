# AGENTS.md

Rules for humans and automated agents working in this repository.

## Ground rules

- Agents must follow the organization-wide coding rules:
  https://github.com/GFN-CIS/coding-agent-public-rules
  (that repository is the source of truth; its text is intentionally
  not copied here).
- Everything in this repository - code, comments, commits, docs and
  test names - is in English.
- This collection is generic: names, charts or profiles of any project that
  consumes it must never appear in code, docs or tests. It knows the units FRR
  starts before only through `mesh_before_units`.

- Every Ansible role keeps its documentation next to it: `README.md` (what
  it does and why, invariants, what it reads from other roles) and
  `meta/argument_specs.yml` (its inputs, enforced by Ansible on role entry).
  `playbooks/README.md` only describes the plays and links the roles.

## Architecture rule: Ansible owns the host

- Every host change and check is an Ansible task reached through the
  collection's `playbooks/`, running on the controller over SSH. Ansible
  itself stays on the controller; its modules execute on the target over SSH.
- OpenTofu launch glue belongs to the separate `ansible-role` module.
  It owns controller toolchain pins, inventory, limits and run hashing.
  Playbooks target `all` and read connection data only from inventory.
- No secret in any input, extra var, state value or log: the WireGuard
  private key and the OSPF key are controller-local file paths, read on the
  controller with `no_log`.

## Documented exceptions

- Every host-management play except `Inputs` sets `become: true` at play level, against
  the rule to scope `become` per task: every task of those plays changes or
  reads root-owned host state, so per-task `become` would only repeat it.
  `Inputs` changes no host and never becomes root; its controller helpers
  explicitly delegate to localhost without become.

## Review checklist (blocking)

A PR is blocked if it:

- violates coding-agent-public-rules,
- adds consumer-specific code, names or profiles,
- adds host logic to shell instead of Ansible.

## Verification

Use the commands and prerequisites in [tests/README.md](tests/README.md).

Only the controller and lint tiers run on a developer workstation. Anything
that changes a host runs on a dedicated disposable stand host with nested KVM
(garuda-stand or a GCP test VM), never on a workstation.
