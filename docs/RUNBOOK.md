# RUNBOOK

Operational procedures for bg-brochure. Written for the single-operator scale
this project runs at today — not a multi-team on-call doc.

## Scheduled jobs

Two schedulers are in play, deliberately split:

- **systemd --user timers** (`~/.config/systemd/user/`, symlinked from
  `deploy/`) own anything that has a systemd unit: `bg-brochure-ingest.timer`
  (daily, broshura + brochure PDFs), `bg-brochure-gc.timer` (daily, expire
  stale promotions), `bg-brochure-kolkostruva.timer` (daily, official feed).
  All three now have `OnFailure=bg-brochure-alert@%n.service`, which sends a
  Telegram alert (via `deploy/alert-on-failure.sh`) if the unit fails.
- **OpenClaw cron** (`openclaw cron list`) owns everything without a systemd
  equivalent: `grocery-db-backup`, `grocery-golden-eval`,
  `grocery-catalog-boost`, `grocery-catalog-health`.

Do not add a job to both schedulers for the same task — this happened once
(broshura ingest and GC were each running from both a systemd timer and an
OpenClaw cron entry) and was reconciled by deleting the cron duplicates,
since systemd's timers have `Persistent=true` (catch-up after downtime) and
now have failure alerting, which cron jobs here don't.

Check current health: `systemctl --user list-timers` and `openclaw cron list --json`.

## Backups

`grocery-db-backup` (OpenClaw cron, 02:30 Europe/Sofia) runs
`deploy/backup-db.sh`: `pg_dump --no-owner --no-acl` over the TCP
`DATABASE_URL` (falls back to `docker exec ... pg_dump` if no TCP path is
configured), gzipped to `~/backups/bg-brochure/bgbrochure-<STAMP>.sql.gz`,
7-day retention (`BG_BROCHURE_BACKUP_KEEP_DAYS`).

### Full portable extract (leave this VM)

To take the **agent + DB + data + secrets** off a short-lived host as one
encrypted archive, use `deploy/export-portable.sh`. Restore steps:
[PORTABLE-RESTORE.md](./PORTABLE-RESTORE.md).

### Restoring from a backup

The dump has **no `--clean`/`DROP TABLE` statements** — restoring it into a
database that already has tables will conflict. Two scenarios:

**Same running container, need to roll back to a known-good state:**

```bash
# 1. Stop everything that writes to the DB
systemctl --user stop bg-brochure-ingest.timer bg-brochure-gc.timer bg-brochure-kolkostruva.timer

# 2. Drop and recreate the (now-empty) database — MUST be two separate
#    invocations. psql sends a "STMT1; STMT2;" -c argument as one implicit
#    transaction, and DROP/CREATE DATABASE cannot run inside a transaction
#    block (confirmed by actually hitting this error during the restore
#    drill below — combining them fails with
#    "ERROR: DROP DATABASE cannot run inside a transaction block").
docker exec bg-brochure-db psql -U bgbrochure -d postgres -c "DROP DATABASE bgbrochure;"
docker exec bg-brochure-db psql -U bgbrochure -d postgres -c "CREATE DATABASE bgbrochure;"

# 3. Restore
gunzip -c ~/backups/bg-brochure/bgbrochure-<STAMP>.sql.gz \
  | docker exec -i bg-brochure-db psql -U bgbrochure -d bgbrochure

# 4. Sanity-check the schema matches HEAD (idempotent, safe to run anytime)
bg-brochure-migrate --format json

# 5. Verify
bg-brochure-status --format json   # expect active_promotions>0, stores>0, baselines>0

# 6. Re-enable the timers
systemctl --user start bg-brochure-ingest.timer bg-brochure-gc.timer bg-brochure-kolkostruva.timer
```

**Fresh volume (disaster recovery — `bg_brochure_pgdata` itself is gone):**

```bash
# 1. Bring up a clean db container (builds pgvector+PostGIS image, runs
#    sql/001_schema.sql via docker-entrypoint-initdb.d)
docker compose up -d db
# wait for the healthcheck to go healthy: docker compose ps

# 2-6. Same DROP/CREATE/restore/migrate/verify/re-enable steps as above
```

**Never run `docker compose down -v` or `docker volume rm bg_brochure_pgdata`
in production.** Plain `docker compose down` preserves the named volume;
`-v` destroys it, and there is no undo short of the last backup.

This procedure was drilled end-to-end against the `db-test` compose profile
(port 55432) using the real `bgbrochure-20260801T233000Z.sql.gz` backup:
restore succeeded (18,350 baselines, 1,188 promotions, 109 stores),
`bg-brochure-migrate` confirmed the schema matched HEAD with no changes
needed, and `bg-brochure-status` reported `healthy=true` against the restored
data. `db-test` was reset to a bare migrated-only state afterward so it
doesn't interfere with the pytest suite. Re-run this drill periodically —
schema changes (new `sql/*.sql` migrations) could change what "restore then
migrate" needs to handle.

## Troubleshooting a silent/failed job

1. `systemctl --user list-timers` — confirms a timer actually fired
   (`LAST`/`PASSED` columns) and is enabled.
2. `journalctl --user -u <unit-name> -n 100` — first stop for any failure,
   silent or alerted.
3. For kolkostruva specifically: `data/raw/kolkostruva/kolkostruva-last.json`
   (via `bg-brochure-status --format json`'s `kolkostruva_age_hours` /
   `last_kolkostruva_report` fields) shows the last successful run and any
   per-file errors it recorded — a single corrupt upstream CSV for one chain
   is reported in `errors` but does not abort the whole run (fixed after a
   real truncated-file incident on 2026-07-31's Billa export).
4. Check `data/raw/unit-failure-alerts.log` for the alert history if Telegram
   delivery itself might have failed silently.

## Product decisions worth knowing about

See `docs/tech_stores.md` for why generic electronics queries (bare
"телевизор", etc.) are refused rather than answered from lower-confidence
scraped data.
