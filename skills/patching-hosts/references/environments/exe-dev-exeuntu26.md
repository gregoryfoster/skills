# exe.dev VMs on the exeuntu26 image (Ubuntu 26.04)

What was read on Ubuntu 26.04, where it differs from [the exeuntu profile](exe-dev-exeuntu.md), whose rule holds here: every fact carries its source and date, and a measurement stays true of the run that made it.

**All of it is one reading** (#935, 2026-12-29): throwaway VMs on `exeuntu26:main-fcfc147`, built 2026-12-23, with a few layers on top and seeded data only. No host of the cohort has been patched on 26.04 yet.

## What ran

- **The probe,** with a refresh and a dry run, with Postgres 18 and Valkey 9 running: exit 0, nothing on stderr, and no wrong reading found.
- **A maintenance run:** a recovery point, 11 packages (`libc6` and `sudo` among them) and the reboot chain. The host came back `running`, with both stores up.

**Not measured:** a held Postgres or Docker step, and Qdrant.

## What differs from 24.04

| | 26.04 | 24.04 |
|---|---|---|
| systemd | 259 | 255 |
| apt / unattended-upgrades / needrestart | 3.2 / 2.12 / 3.11 | 2.8 / 2.9 / 3.6 |
| coreutils | uutils 0.10 | GNU 9.4 |
| Ubuntu's own Postgres / Redis / Valkey | 18 / 8.0 / 9.0 | 16 / 7.0 / 7.2 |

- **The image ships no Tailscale,** so a host that needs it installs it, and its apt origin with it ([exe-dev-tailscale.md](exe-dev-tailscale.md)).
- **`org.opencontainers.image.created` is Ubuntu's date, not the build's.** The probe reports the label as `environment.image_conf` ([the profile](exe-dev-exeuntu.md#detection)), so don't date an exeuntu26 host by it.

A data store moved here can't always go back: [datastores.md](../datastores.md#going-back-from-2604-to-2404).
