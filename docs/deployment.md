# Non-production PostgreSQL staging and release preparation

Local demo remains unchanged. The staging compose is intentionally bound to loopback, runs the web process with a non-root UID/read-only filesystem, and does not expose PostgreSQL. The staging mode rejects demo identities, Entra sign-in and non-PostgreSQL databases; it also rejects an unversioned or mismatched schema. Production mode deliberately fails to start. Do not load real learner information into this environment.

## Start empty staging

The synthetic [recovery rehearsal](#rehearse-a-synthetic-recovery) generates all its own credentials. For a persistent staging instance, set three independent secrets in your local secret store. Use at least 32 random letters, digits, underscores or hyphens per value. Avoid committing them, printing them or sharing rendered Compose configuration.

| Environment variable | PostgreSQL login | Purpose |
| --- | --- | --- |
| `FEEDBACK_LOOP_DB_PASSWORD` | `feedback` | Bootstrap administrator for the isolated cluster. |
| `FEEDBACK_LOOP_MIGRATION_PASSWORD` | `feedback_migrator` | Database owner for Alembic, grants, backup and restore. |
| `FEEDBACK_LOOP_RUNTIME_PASSWORD` | `feedback_runtime` | Web application with restricted data access. |

Compose builds separate migration and web URLs for the `feedback` database. It ignores a host `FEEDBACK_LOOP_DB_URL`. The database container receives all three secrets for initial provisioning. Access to Docker must remain restricted to trusted operators. The web container only receives the runtime login.

```bash
docker compose -f compose.staging.yml up -d --wait postgres
docker compose -f compose.staging.yml --profile migration run --rm migrate
docker compose -f compose.staging.yml exec -T postgres psql -X -U feedback_migrator -d feedback -f /runtime.sql
docker compose -f compose.staging.yml up -d web
curl --fail http://127.0.0.1:8000/healthz
```

[Role creation](../deployment/roles.sql) runs only on a fresh cluster. A previous staging volume requires a separately reviewed migration into a new cluster. Reusing an existing volume or editing its environment does not provision roles or rotate passwords. Never delete an existing volume to force initialisation.

Apply the [runtime grants](../deployment/runtime.sql) after each schema migration and restore, before web startup. This script assumes a dedicated Feedback Loop database and resets public and runtime grants in the public schema. Review the table list as part of any new migration. The web login can append audit events and evidence, while changes and deletions on those tables are denied. The login cannot modify the Alembic version, create tables or assume other roles. Staging checks the connected role and effective privileges at startup.

The Alembic baseline is a frozen revision for an empty database, not a conversion of existing SQLite files. Never stamp existing databases without schema/data reconciliation. Review every future migration, run backup and dry-run on a copy, migrate in a maintenance window, verify the expected revision and start the app. The health endpoint only returns a generic database-up/down status. CI checks a clean PostgreSQL migration and staging authentication denial; local migration tests compare the schema with metadata.

## Rehearse a synthetic recovery

Run this from the repository root with Python 3.11+ and Docker Compose v2 with Linux containers and `up --wait` support. Use a local development engine with a Unix socket or Windows named pipe so the HTTP probes reach the right machine. The host needs no PostgreSQL installation or database credentials.

```sh
python deployment/rehearse.py
```

The same command runs in the `postgres-recovery` GitHub Actions job. Each run generates two unique Compose project names and passwords. It ignores inherited Feedback Loop settings and Compose project files, keeps PostgreSQL off the host network and publishes each web app on a temporary loopback port. Ordinary staging still defaults to port 8000.

| Stage | What a passing run proves |
| --- | --- |
| Source | A fresh PostgreSQL 16 cluster accepts the Alembic migration. One synthetic feedback thread has a learner comment, a small attachment, a tutor review, a timeline and a structured audit history. |
| Permissions | On both clusters the web login can issue feedback updates. PostgreSQL rejects table creation, Alembic version changes, audit edits and evidence deletion. |
| Backup | The staging image starts. A custom-format `pg_dump` leaves the source snapshot unchanged. The archive stays in memory. |
| Recovery | A second cluster receives a new `feedback_restored` database from `template0`. A single-transaction `pg_restore` succeeds without migrating or seeding the target. |
| Before startup | `alembic check`, the revision, row counts, ordered data and sequence values agree. Checks include evidence bytes and ownership, tutor approval and reporting counters. This runs before the app can initialise missing reporting state. |
| After startup | Both apps report healthy with authentication disabled. Demo identities get HTTP 403 from the board and evidence endpoints. The restored data still matches. |
| Database outage | With the restored web process still running, stopping its PostgreSQL service changes `/healthz` to HTTP 503. Restarting the database returns it to 200. The access and data checks pass again. |

A successful run prints `PASS` after cleanup. The timings cover the dump, database creation and restore, and the interval from database creation through the first restored app and data checks. The latter excludes provisioning, image builds and the separate database restart test. These measurements describe a small synthetic fixture. The College still needs to agree acceptable downtime and data loss and test them at representative scale.

[Initial backup and restore on 24 December 2026](https://github.com/DSkilton/feedback_loop/actions/runs/51632869898/job/159596245843) used revision `20261222_initial`. It verified 30 rows across 15 populated tables and 24 sequences. The 117,581-byte archive took 0.19 s to create, the restore took 0.43 s and recovery through final verification took 23.22 s.

On failure, inspect the failing step and rerun from scratch after correcting it. The script attempts to remove its own containers, volumes, networks and locally built images on exit. If interrupted, use `docker compose ls -a` and the exact `feedback-drill-...` names printed at startup to identify leftovers. Never remove a shared staging volume. No dump or password is required for a rerun.

## Manual backup for authorised staging operators

Keep real learner data out of staging. Store any retained backup in encrypted, access-controlled storage and follow the agreed retention schedule. The manual example below uses a POSIX shell and a separate, previously unused database name. For the automated rehearsal above, Python transfers the binary archive directly on both Windows and Linux.

```sh
set -eu
umask 077
archive=$(mktemp ./feedback-staging-XXXXXXXX.dump)
docker compose -f compose.staging.yml exec -T postgres pg_dump -U feedback_migrator -d feedback -Fc > "$archive"
docker compose -f compose.staging.yml exec -T postgres createdb -U feedback -T template0 -O feedback_migrator feedback_restore_test
docker compose -f compose.staging.yml exec -T postgres pg_restore -U feedback_migrator --single-transaction --exit-on-error --no-owner --no-privileges -d feedback_restore_test < "$archive"
docker compose -f compose.staging.yml exec -T postgres psql -X -U feedback_migrator -d feedback_restore_test -f /runtime.sql
```

Stop if the target exists. Check the restored revision, counts, history, evidence and application behaviour against the source before using the restored copy. Record elapsed times and discrepancies. This example reapplies the reviewed runtime grants using existing cluster roles. It omits custom grants, cluster role backups and external files. Rehearse those separately before a production release.

## Release blockers

- College IT, DPO and safeguarding approval, DPIA, responsibilities, data retention, access review and verified offboarding.
- Approved HTTPS reverse proxy, TLS, dedicated secrets, session revocation, security/penetration testing and monitoring.
- Secure private evidence storage, malware scanning and download policy; current small local DB evidence is not deployment-approved.
- Production-grade backups and audited restore drills, migration/rollback testing on a copy, production privilege review and secret rotation, process/worker recovery and concurrent allocation-change guarantees.
- Approved Word templates and human review; live Entra/Graph tenant credentials, permissions, identity mapping, Teams installed app and tested external delivery worker scheduling.
- Manual accessibility and learner/tutor co-design acceptance.

No live deployment has occurred. Staging health is not a certificate of production readiness.
