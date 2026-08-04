# Portable restore (trial VM → new host)

How to move **bg-brochure + OpenClaw agent state** off a short-lived VM and
bring it back online elsewhere. This is the companion to
`deploy/export-portable.sh`.

For **database-only** rollback on the same machine, see
[RUNBOOK.md](./RUNBOOK.md) (Backups).

## What the portable archive contains

Produced by `deploy/export-portable.sh` as:

`~/backups/bg-brochure-portable-<UTC>.tar.gz.gpg`

| Path in archive | Meaning |
|-----------------|--------|
| `meta/MANIFEST.txt` | Host, git SHA, openclaw version, sizes |
| `db/bgbrochure-*.sql.gz` | Fresh logical Postgres dump |
| `data/` | Brochure PDFs, raw ingest, fixtures, inbox |
| `openclaw/` | Config, identity, sqlite state, workspace memory, sessions, extensions |
| `secrets/bg-brochure.env` | Project `.env` (DB URL, Telegram token, …) |
| `secrets/openclaw-bg-brochure.env` | OpenClaw-side env (`DATABASE_URL`, embed URL, …) |

**Not included (reinstall on the new host):**

- Python `.venv`
- Global OpenClaw npm package / Node
- `~/.openclaw/tools` (host tooling cache)
- Docker named volumes (restored via SQL dump instead)
- Ollama models (this VM only *forwards* to Windows Ollama)

## Export (source VM)

```bash
cd ~/bg-brochure
./deploy/export-portable.sh
# enter a strong passphrase twice (or: GPG_PASSPHRASE='…' ./deploy/export-portable.sh)

# verify listing
gpg -d ~/backups/bg-brochure-portable-*.tar.gz.gpg | tar -tzf - | head

# copy OFF the trial disk (required)
scp ~/backups/bg-brochure-portable-YYYYMMDDTHHMMSSZ.tar.gz.gpg you@laptop:~/backups/
```

Dry-run (no encryption, leaves a stage directory):

```bash
EXPORT_PORTABLE_DRY_RUN=1 ./deploy/export-portable.sh
```

Re-run export every few days until the VM expires; only the latest archive is
needed if dumps and state are current.

## Restore (target host)

### 0. Prerequisites

- Linux (or WSL2) with Docker Engine + Compose plugin
- Python 3.11+ recommended
- Node.js + npm (for OpenClaw)
- `gpg`, `rsync`, `git`
- Enough disk: archive ~1GB + DB volume + data + venv

### 1. Decrypt the archive

```bash
mkdir -p ~/restore-staging
gpg -d /path/to/bg-brochure-portable-….tar.gz.gpg \
  | tar -xzf - -C ~/restore-staging
cat ~/restore-staging/meta/MANIFEST.txt
```

Note `git_sha`, `openclaw_version`, and `home` from the manifest.

### 2. Application code

```bash
git clone https://github.com/b0zhkov/bg_brochure.git ~/bg-brochure
cd ~/bg-brochure
# optional: pin to exported commit
# git checkout <git_sha from MANIFEST>

python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e ".[dev]"   # or: pip install -r requirements.txt && pip install -e .
```

### 3. Secrets

```bash
# project env (DB password, TELEGRAM_BOT_TOKEN, …)
cp -a ~/restore-staging/secrets/bg-brochure.env ~/bg-brochure/.env
chmod 600 ~/bg-brochure/.env

# edit DATABASE_URL host/password if the new machine differs
# $EDITOR ~/bg-brochure/.env
```

### 4. Postgres via Docker

```bash
cd ~/bg-brochure
# ensure .env has POSTGRES_* matching the dump era (or update dump role later)
docker compose up -d db
# wait until healthy
docker compose ps

# Fresh volume already applied sql/001_schema.sql. For a dump restore into a
# DB that already has objects, DROP/CREATE first (two separate -c invocations):
docker exec bg-brochure-db psql -U bgbrochure -d postgres -c "DROP DATABASE bgbrochure;"
docker exec bg-brochure-db psql -U bgbrochure -d postgres -c "CREATE DATABASE bgbrochure;"

gunzip -c ~/restore-staging/db/bgbrochure-*.sql.gz \
  | docker exec -i bg-brochure-db psql -U bgbrochure -d bgbrochure

source .venv/bin/activate
bg-brochure-migrate --format json
bg-brochure-status --format json   # expect promotions/stores/baselines > 0
```

If role/password in the dump era differ from `.env`, align `POSTGRES_PASSWORD`
and `DATABASE_URL` before `docker compose up`, or recreate the volume after
editing `.env`.

### 5. Project data files

```bash
rsync -a ~/restore-staging/data/ ~/bg-brochure/data/
```

### 6. OpenClaw

Install the **same major version** as `openclaw_version` in the manifest
(export host used `2026.7.1-x`):

```bash
# example — use the install method you normally use for OpenClaw
npm install -g openclaw@2026.7.1-2   # pin if possible
```

Restore state:

```bash
mkdir -p ~/.openclaw
rsync -a ~/restore-staging/openclaw/ ~/.openclaw/
chmod 700 ~/.openclaw
chmod 600 ~/.openclaw/openclaw.json ~/.openclaw/bg-brochure.env 2>/dev/null || true

# OpenClaw-side env (paths + DATABASE_URL)
if [[ -f ~/restore-staging/secrets/openclaw-bg-brochure.env ]]; then
  cp -a ~/restore-staging/secrets/openclaw-bg-brochure.env ~/.openclaw/bg-brochure.env
  chmod 600 ~/.openclaw/bg-brochure.env
fi
```

**Rewrite absolute paths** if the new home/user differs from the manifest
(`home:` line — often `/home/bozhkov`):

```bash
OLD_HOME="/home/bozhkov"          # from MANIFEST
NEW_HOME="${HOME}"

# config + env (examples; review diffs)
sed -i "s|${OLD_HOME}|${NEW_HOME}|g" \
  ~/.openclaw/openclaw.json \
  ~/.openclaw/bg-brochure.env \
  ~/bg-brochure/.env

# confirm no stale paths remain
grep -R "/home/bozhkov" ~/.openclaw/openclaw.json ~/.openclaw/bg-brochure.env ~/bg-brochure/.env || true
```

Point the LLM at whatever serves Ollama (or another provider) on the new host:

```bash
# models.providers.ollama.baseUrl in openclaw.json
# was http://127.0.0.1:11435 on the trial VM (Windows forward)
```

Start the gateway (OpenClaw’s own installer may write a user unit; otherwise):

```bash
# if you use the repo’s pattern:
# systemctl --user enable --now openclaw-gateway.service
openclaw gateway --port 18789
```

### 7. systemd timers (optional but recommended)

```bash
cd ~/bg-brochure
mkdir -p ~/.config/systemd/user
cp -a deploy/bg-brochure-*.service deploy/bg-brochure-*.timer \
  deploy/bg-brochure-alert@.service \
  ~/.config/systemd/user/
# edit WorkingDirectory / paths inside units if they hard-code the old home
systemctl --user daemon-reload
systemctl --user enable --now bg-brochure-embed-server.service
systemctl --user enable --now bg-brochure-ingest.timer bg-brochure-gc.timer bg-brochure-kolkostruva.timer
```

### 8. Smoke tests

```bash
source ~/bg-brochure/.venv/bin/activate
bg-brochure-status --format json
# one real shop query via Telegram or openclaw TUI
# confirm gateway listens on 18789 (loopback)
```

### 9. Security after cutover

If the trial VM will be destroyed or may be inspected:

1. **Rotate** `TELEGRAM_BOT_TOKEN` with BotFather; update `.env` / OpenClaw channel config.
2. **Rotate** OpenClaw gateway `gateway.auth.token` in `openclaw.json`.
3. Change `POSTGRES_PASSWORD` and update `DATABASE_URL` (then recreate or `ALTER USER`).
4. Shred local copies of the unencrypted stage: `rm -rf ~/restore-staging`.
5. Keep the `.gpg` only in places you control; passphrase in a password manager.

## What “Docker” does and does not solve

| Concern | Docker? |
|---------|---------|
| Postgres + PostGIS + pgvector | Yes — `docker compose` |
| App code | Git + venv (image optional later) |
| OpenClaw identity / chat memory / sessions | **No** — restore `~/.openclaw` |
| Secrets | **No** — encrypted archive + chmod 600 files |
| Ollama weights | Separate machine / install |

A single “agent container” that also embeds secrets and sqlite would be *less*
portable and *less* safe than this split. Use Docker for the database;
use the gpg bundle for everything that must survive the trial.

## Quick checklist

- [ ] Archive decrypted; MANIFEST read
- [ ] Repo cloned; venv installed
- [ ] `.env` + `~/.openclaw/bg-brochure.env` in place (chmod 600)
- [ ] `docker compose up -d db` healthy; dump restored; migrate + status OK
- [ ] `data/` rsynced
- [ ] OpenClaw installed; `~/.openclaw` restored; paths + Ollama URL fixed
- [ ] Gateway up; one end-to-end message
- [ ] Tokens rotated if old VM is untrusted
- [ ] Encrypted archive stored off-box; passphrase offline
