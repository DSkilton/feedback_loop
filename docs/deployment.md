# Non-production PostgreSQL staging and release preparation

Local demo remains unchanged. The staging compose is intentionally bound to loopback, runs the web process with a non-root UID/read-only filesystem, and does not expose PostgreSQL. The staging mode rejects demo identities, Entra sign-in and non-PostgreSQL databases; it also rejects an unversioned or mismatched schema. Production mode deliberately fails to start. Do not load real learner information into this environment.

## Start empty staging

Set FEEDBACK_LOOP_DB_PASSWORD to a unique staging secret and FEEDBACK_LOOP_DB_URL to a matching URL (postgresql+psycopg://feedback:<URL-encoded password>@postgres:5432/feedback). Keep values in a protected local secret store; do not commit them. Then:

```bash
docker compose -f compose.staging.yml up -d postgres
docker compose -f compose.staging.yml --profile migration run --rm migrate
docker compose -f compose.staging.yml up -d web
curl --fail http://127.0.0.1:8000/healthz
```

The Alembic baseline is a frozen revision for an empty database, not a conversion of existing SQLite files. Never stamp existing databases without schema/data reconciliation. Review every future migration, run backup and dry-run on a copy, migrate in a maintenance window, verify the expected revision and start the app. The health endpoint only returns a generic database-up/down status. CI checks a clean PostgreSQL migration and staging authentication denial; local migration tests compare the schema with metadata.

## Backup and restore rehearsal (synthetic staging only)

Run database backups from an authorised account and store them in encrypted, restricted storage. Do not print or commit credentials. Example commands from the compose directory:

```bash
umask 077
docker compose -f compose.staging.yml exec -T postgres pg_dump -U feedback -d feedback -Fc > feedback-staging.dump
docker compose -f compose.staging.yml exec -T postgres createdb -U feedback feedback_restore_test
docker compose -f compose.staging.yml exec -T postgres pg_restore -U feedback -d feedback_restore_test < feedback-staging.dump
```

Verify the restored schema version, row counts, audit history and application checks using an isolated instance. Do not overwrite the source database. Remove rehearsal artifacts according to approved retention. Record backup and restore time and recovery targets. This runbook has not been rehearsed against a College database.

## Release blockers

- College IT, DPO and safeguarding approval, DPIA, responsibilities, data retention, access review and verified offboarding.
- Approved HTTPS reverse proxy, TLS, dedicated secrets, session revocation, security/penetration testing and monitoring.
- Secure private evidence storage, malware scanning and download policy; current small local DB evidence is not deployment-approved.
- Production-grade backups and audited restore drills, migration/rollback testing on a copy, database privilege separation, process/worker recovery and concurrent allocation-change guarantees.
- Approved Word templates and human review; live Entra/Graph tenant credentials, permissions, identity mapping, Teams installed app and tested external delivery worker scheduling.
- Manual accessibility and learner/tutor co-design acceptance.

No live deployment has occurred. Staging health is not a certificate of production readiness.
