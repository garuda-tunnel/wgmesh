# Workarounds

Deliberate workarounds of this collection. Each entry names its scope, how it
works, why the required behaviour depends on it, and when to remove it.

## FRR reload

- **Scope:** `roles/mesh/tasks/main.yml`, the tasks "List the running FRR
  daemons", "Enable and start FRR" and "Apply the FRR configuration".
- **Problem:** `systemctl reload frr` runs `frrinit.sh reload`, which restarts
  watchfrr, the unit's main process. With systemd 259 the reload job is
  cancelled and the unit goes to `stop-sigterm`; systemd kills FRR after the
  stop timeout and restarts it (FRR 10.5.1 on Ubuntu 26.04, upstream
  FRRouting/frr#20430, Debian bug 1125203). The role applies its config on
  every run, so every run would drop OSPF for minutes.
- **How:** the role never reloads through systemd. It restarts the unit while
  the host's FRR runs no ospfd (fresh install, or a run interrupted after enabling
  ospfd in `/etc/frr/daemons`), which starts the new daemon list, and applies
  `frr.conf` with `frr-reload.py --reload` on every run, which changes only the
  difference and leaves watchfrr alone.
- **Remove when:** the supported FRR package reloads through systemd without
  stopping the unit (the upstream issue is closed and the fix is in the
  distribution's package). Then go back to `state: reloaded`.
