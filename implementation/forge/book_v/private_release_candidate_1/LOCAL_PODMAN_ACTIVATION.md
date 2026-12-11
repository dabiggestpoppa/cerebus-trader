# Local Podman activation (BA-58)

## Verdict

`PRIVATE_LOCAL_PODMAN_ACTIVATED`

The qualified release runs on this machine with rootless Podman in WSL2. No
cloud host, no remote access, no public exposure, no paid service and no
external inference were used. BA-56 and BA-57 stay closed.

## Release identity actually running

| Identity | Value |
|---|---|
| Release | `CEREBUS PRIVATE ALPHA v0.1.0-rc1` |
| Qualified code SHA | `767197e5c7a0488c37fbbcfc57a37dc264e4a304` |
| Deployed checkout | `3570edc9ac7224deb774f299d9595072698a9bfe` |
| Application tree (`git rev-parse HEAD:app`) | `4cb749f978ba06e2da04d839f9c1523c30e27f42` |
| Schema | `007` (migrations 001–007 applied) |
| Application image | `localhost/cerebus-private-staging_app:latest` (300 MB) |
| Migration image | `localhost/cerebus-private-staging_migrate:latest` (300 MB) |
| Database image | `docker.io/pgvector/pgvector:pg16` (489 MB) |
| Base image | `docker.io/library/python:3.11-slim` (130 MB) |
| Deployment target | this workstation, WSL2, loopback only |

The image was built locally from the qualified `Dockerfile` at the qualified
commit. The Docker qualification is unchanged: same `Dockerfile`, same
`docker-compose.private-staging.yml`, no override file, no image rebuild from
different sources.

Image identity stays runner-local: the images are tagged locally and were never
pushed to a registry, so there is no registry digest. Reproducibility remains
`UNRESOLVED` for the same reason recorded in `RELEASE_MANIFEST.json` (base image
tag not digest-pinned, `requirements.txt` uses version ranges).

## Host inspected

| Item | Measured |
|---|---|
| OS | Windows 11 Home, build 10.0.26300, 64-bit |
| CPU | AMD Ryzen 3 4300G, 4 cores / 8 logical processors |
| RAM (Windows) | 7,737,884 KiB visible (≈ 7.4 GiB) |
| Free disk on `C:` before | 26.53 GB |
| Free disk on `C:` after | 25.55 GB |
| WSL2 distro | Ubuntu 24.04.5 LTS, kernel `6.6.114.1-microsoft-standard-WSL2` |
| WSL2 VM resources | 3.6 GiB RAM, 1 GiB swap, cgroup v2 |
| Container runtime | Podman 4.9.3, rootless, overlay graph driver |
| Network backend | netavark 1.4.0 + aardvark-dns 1.4.0 |
| Compose provider | podman-compose 1.0.6 |

No container runtime existed on this host before this activation. Docker Desktop
was not installed.

## Installed components and exact commands

Run as root inside the distro:

```bash
apt-get install -y --no-install-recommends podman podman-compose uidmap \
  slirp4netns fuse-overlayfs passt netavark aardvark-dns ca-certificates
useradd --create-home --uid 1000 --shell /bin/bash cerebus
usermod --add-subuids 100000-165535 --add-subgids 100000-165535 cerebus
loginctl enable-linger cerebus
```

Rootless mode needs a non-root user. The distro shipped only `root` and had no
subuid ranges, so a dedicated user `cerebus` (uid 1000) was created.

One Podman-specific setting is required, in `~/.config/containers/containers.conf`:

```ini
[network]
network_backend = "netavark"
```

Ubuntu's Podman defaults to the CNI backend with no container DNS. The qualified
compose file addresses the database as `postgres`, so the CNI default fails at
migration time with `OperationalError` (name resolution). Netavark provides
container-name DNS. No compose file change was needed for this.

## Deployment checkout

```bash
git clone /mnt/c/Users/wifik/Desktop/larger-lab/cerebus-trader ~/cerebus-trader
cd ~/cerebus-trader
git checkout 3570edc9ac7224deb774f299d9595072698a9bfe
git rev-parse HEAD          # 3570edc9ac7224deb774f299d9595072698a9bfe
git rev-parse HEAD:app      # 4cb749f978ba06e2da04d839f9c1523c30e27f42
```

The checkout lives on the WSL ext4 filesystem, so secret-file permissions are
enforced. The tracked corpus (96 files, 1.2 MB, 10 evidence cards) travels with
the qualified commit and stays on this machine.

## Secret file

`.env.private-staging` in the checkout root, mode `600`, owner `cerebus`, git
ignored. The 40-character URL-safe database password was generated with
`secrets` and written straight to the file; the value was never printed, echoed
or placed on a command line.

## Exact startup commands

All commands run from Git Bash on Windows:

```bash
# 1. Start the distro (it stops when Windows restarts)
wsl.exe -d Ubuntu-24.04 -u cerebus -- bash -lc 'cd ~/cerebus-trader && \
  export XDG_RUNTIME_DIR=/run/user/1000 && \
  podman-compose --env-file .env.private-staging -f docker-compose.private-staging.yml up -d'

# 2. Wait for readiness
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
```

First-time startup, in the proven order, from inside the distro:

```bash
export XDG_RUNTIME_DIR=/run/user/1000
cd ~/cerebus-trader
C="podman-compose --env-file .env.private-staging -f docker-compose.private-staging.yml"

$C build app migrate                     # 1. build application image
$C up -d postgres                        # 2. start PostgreSQL only
$C exec -T postgres pg_isready -U cerebus -d cerebus   # 3. database health
$C run --rm migrate                      # 4. apply migrations explicitly
$C run --rm migrate python -m app.forge.persistence.sql.migrate --check  # 5. schema = OK
$C up -d app                             # 6. start CEREBUS
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness          # 7. READY
```

Stop the stack without losing data:

```bash
$C down
```

`down` removes the containers and keeps the named volumes. `down -v` deletes the
database volume — do not use it.

Automatic start after a Windows restart is **not** provided. Ubuntu's
`podman-restart.service` only restarts containers whose policy is `always`; the
qualified compose file uses `unless-stopped`, which Podman leaves stopped. The
operator runs the start command above. Booting the distro alone does not start
the application.

## Local URL

```
http://127.0.0.1:8443/cerebus
```

Verified from Windows: readiness `200` and `/cerebus` `200` in 24 ms.

## Operator credential

```bash
# Provision (inside the app container, 1–1440 minute session)
podman exec cerebus-private-staging_app_1 \
  python -m scripts.ba55_provision_operator provision \
  --email ops@local.invalid --role RESEARCH_ADMIN --ttl-minutes 1440 \
  --token-out /tmp/op.token
podman exec cerebus-private-staging_app_1 cat /tmp/op.token > ~/.secrets/operator.token
chmod 600 ~/.secrets/operator.token
podman exec cerebus-private-staging_app_1 rm -f /tmp/op.token

# Status / revoke
podman exec cerebus-private-staging_app_1 python -m scripts.ba55_provision_operator status
podman exec cerebus-private-staging_app_1 python -m scripts.ba55_provision_operator revoke --session-id <id>
```

The live credential is at `~/.secrets/operator.token` in the distro (mode 600,
owner `cerebus`). Only the SHA-256 digest is stored in the database. The token
is never written into the repository, a log, a screenshot or this record.

## Measured resource usage

| Measure | Value |
|---|---|
| Application container memory | 65.2 MB |
| PostgreSQL container memory | 6.2 MB |
| Containers total | 2, 13 processes |
| WSL2 VM RAM used | 573 MB of 3,602 MB (of which 370 MB is `vmmemWSL` on Windows) |
| Container storage on disk | 713 MB (images 707 MB, volumes 66 MB) |
| PostgreSQL database size | 8,583 kB |
| Corpus in the checkout | 1.2 MB, 96 files, 10 evidence cards |
| Image build time | 36 s |
| Backup file | 35,486 bytes |

The stack is small: about 70 MB of container memory and under 1 GB of disk. The
workstation has room for it; the low free RAM of the host (≈ 1 GB free of 7.4
GiB before the run) did not stop the stack.

## Acceptance results (executed on this machine)

| Check | Result |
|---|---|
| Image build from qualified `Dockerfile` | PASS (36 s, 300 MB) |
| PostgreSQL 16 + pgvector health (`pg_isready`) | PASS |
| Explicit migration of 001–007 | PASS (`compatibility_before=BEHIND`, `outcome=APPLIED`, `compatibility_after=OK`) |
| Schema compatibility check | PASS (`compatibility_before=OK`, exit 0) |
| Repeated migration is a no-op | PASS (`outcome=CURRENT`) |
| Schema chain in the database | `1,2,3,4,5,6,7` |
| Application readiness | PASS (`READY`, 7 dependencies) |
| Canonical corpus mounted read-only inside the container | PASS (10 cards, composition `READY`, 10 evidence) |
| Ask CEREBUS | PASS (governed `REFUSAL` / `INSUFFICIENT_EVIDENCE`, HTTP 200, rendered on screen) |
| Models surface | PASS (8 models, all registry resolved, gold model materializable) |
| Research surface | PASS (10 evidence, statistics labelled `UNRATIFIED`, gate `EV-GATE-09`) |
| Markets surface | PASS (6 instruments, all `NOT_CONFIGURED`, unavailability stated) |
| Browser acceptance (Playwright, Chromium 127) | PASS (27 of 27 checks, exit 0) |
| Session survives restart | PASS (`/ask/session/verify` 200 after restart) |
| Snapshot identity survives restart | PASS (`SNAP.LOCAL-PODMAN.V1`, digest unchanged) |
| Revocation | PASS (`200` revoke, then `401` on every protected route) |
| Revocation persists across restart | PASS (`401` after restart) |
| Session/snapshot/revocation survive a full WSL restart | PASS (200 / same digest / 401) |
| Backup | PASS (`pg_dump -Fc`, 35,486 bytes, SHA-256 recorded) |
| Isolated restore verification | PASS (chain 1–7, snapshot digest equal, row counts equal, revoked session preserved) |
| Public exposure | PASS (Windows listener `127.0.0.1:8443` only, no host `5432` listener) |
| Read-only root filesystem | PASS (write refused) |
| Read-only corpus mount | PASS (write refused) |
| Non-root container identity | PASS (`uid=10001(cerebus)`) |
| `no-new-privileges` | PASS (set on both containers) |
| Missing credential | `401` |

Postgres client and server are both 16.16. Every check above ran on this host in
this session; none is copied from the hosted lane.

## Podman-specific behaviour found

1. **CNI has no container DNS.** Fixed with `network_backend = "netavark"` in the
   user `containers.conf`. Without it, migration fails with `OperationalError`.
2. **`HEALTHCHECK` in the `Dockerfile` is dropped.** Podman defaults to the OCI
   image format, which has no `HEALTHCHECK` field, so it prints a warning. This
   has no effect here: the compose file defines the same health check explicitly.
3. **`unless-stopped` is not restarted by `podman-restart.service`.** That unit
   only starts `always`. Start the stack after a restart with the command above.
4. **podman-compose prints the full command line**, including
   `POSTGRES_PASSWORD` and the database URL. Console output from
   `podman-compose` must not be pasted into chat, tickets or logs.
5. **Benign repeated message.** `podman-compose run` retries the `postgres`
   container name and prints `container name ... is already in use` before it
   starts the running container. The command still succeeds; the migrate run
   reported `outcome=APPLIED`.

## Export and restore for a later cloud VPS

Everything needed to move this deployment to a Linux host is local. No secret is
copied to the target. Commands run in the distro.

**1. Database**

```bash
podman exec cerebus-private-staging_postgres_1 \
  pg_dump -U cerebus -d cerebus -Fc > ~/cerebus-backups/cerebus.dump
sha256sum ~/cerebus-backups/cerebus.dump > ~/cerebus-backups/cerebus.dump.sha256
```

Record three things: file name, SHA-256 digest, release SHA. The dump is a copy
of proprietary material — move it only over an authorized channel.

**2. Corpus and configuration**

Both are tracked in the repository at the deployed commit, so the target gets
them from the checkout, not from a copy:

```bash
git -C ~/cerebus-trader rev-parse HEAD        # 3570edc...
git -C ~/cerebus-trader ls-files corpus | wc -l   # 96 files
```

**3. Durable state outside the database**

`/app/data/position_state.json` is the only file the application writes outside
PostgreSQL. Copy it from the volume:

```bash
podman run --rm -v cerebus-private-staging_cerebus-data:/data:ro \
  docker.io/library/python:3.11-slim cat /data/position_state.json \
  > ~/cerebus-backups/position_state.json
```

Logs (`cerebus-logs`) are diagnostic only and are not migrated.

**4. Operator credentials are not migrated**

Only token digests exist in the database, and a session is bound to a bounded
TTL. Do not copy `.env.private-staging`, `~/.secrets/*.token` or any database
password. Create a new secret file and a new operator session on the target.
Revoke local sessions before handover.

**5. Restore order on the target**

Checkout the qualified SHA, create the new `.env.private-staging`, start
PostgreSQL, apply the migration chain by running the `migrate` service **before**
restoring the dump only if the dump predates a migration; otherwise restore the
dump into the fresh database and verify the chain reads `1,…,7`:

```bash
podman exec -i <postgres> pg_restore -U cerebus -d cerebus --no-owner --exit-on-error < cerebus.dump
podman exec <postgres> psql -U cerebus -d cerebus -tAc \
  "SELECT string_agg(version::text, ',' ORDER BY version) FROM forge_schema_migrations;"
```

Then verify the snapshot digests and row counts against the recorded source
values, start the application and check readiness. Never restore over a running
source database.

## Security posture verified here

* Application published on loopback only: `127.0.0.1:8443` on Windows, bound by
  `rootlessport` inside the distro.
* No published PostgreSQL port; database reachable only on the compose network.
* Container root filesystem read-only; only `/app/data`, `/app/logs` and `/tmp`
  are writable.
* Container process is uid 10001 inside a rootless user namespace; the host side
  maps into the `cerebus` subuid range.
* Corpus and configs mounted read-only; write attempts refused.
* `no-new-privileges` on the application and database containers.
* Secret file mode `600`, git ignored; no credential in an image layer, a log, a
  screenshot or this record.

## Remaining operator actions

1. Start the stack after every Windows restart (one command, see above).
2. Re-provision the operator session when its TTL expires.
3. Keep `~/.secrets/operator.token` and `.env.private-staging` owner-only.
4. Do not paste `podman-compose` console output into chat or tickets (it prints
   the database password).
5. Take a backup before any change, and record its digest and release SHA.
6. Cloud hosting stays deferred; when it starts, use `PRIVATE_HOSTING_RUNBOOK.md`
   and the export procedure above.

## Boundaries unchanged

Deterministic local inference only; live-market status unqualified; Gold
materialization partial; statistics unratified; no structural projections; no
trade execution; no protected corpus transmission. `EV-GATE-01`, `EV-GATE-07`
and `EV-GATE-09` stay OPEN, `BG-C` stays BLOCKED, and commercial production stays
unauthorized.
