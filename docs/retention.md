# Evidence retention rehearsal

Use a disposable synthetic database. No retention period is built in, no scheduler runs and the web app has no deletion endpoint. The College still needs to approve retention periods, holds, access, operator identity and disposal of backup copies.

## What the operator can do

The command reviews one teaching cohort. Both the latest closure and attachment must be older than the policy window, measured at midnight UTC. Open work, held feedback IDs, recent files and other cohorts are excluded. Supply the hold list explicitly after confirming it against the approved register. Use non-personal ticket references.

A preview returns counts and a confirmation token without filenames, usernames or file contents. Applying that token checks the database address, operator, scope, dates, holds, versions and selected evidence again. A changed preview stops deletion. A successful transaction removes the matching attachment rows, including captions and stored bytes, and appends one timeline event per affected thread. If the audit fails the whole transaction rolls back.

## Test locally

Use a synthetic SQLite database that already contains a QA administrator and closed work. Keep the policy outside version control. This example illustrates the file format with a fictional window and no holds.

```json
{"cohort":"computing-26","closed_days":90,"hold_feedback_ids":[],"reference":"PILOT-EXAMPLE"}
```

Set these values in a separate operator shell. Use the path to your disposable copy.

```powershell
$env:FEEDBACK_LOOP_RETENTION_DB_URL = 'sqlite:///C:/Temp/synthetic-copy.db'
$env:FEEDBACK_LOOP_RETENTION_ACTOR = 'admin-1'
python -m mvp.retention --policy C:/Temp/synthetic-policy.json
```

Check the cutoff and count. Recheck the holds and authorisation before applying. Use the exact preview token from this run only.

```powershell
python -m mvp.retention --policy C:/Temp/synthetic-policy.json --apply 'PREVIEW_TOKEN'
```

Run the preview again to confirm the remaining eligible count. An empty preview makes no changes. SQLite relies on local file permissions. Anyone with direct file access can bypass the application.

## PostgreSQL staging

After the schema and runtime grants exist, the database administrator can provision the separate operator once against an isolated cluster.

```sh
docker compose -f compose.staging.yml exec -T postgres psql -X -U feedback -d feedback < deployment/retention.sql
```

The role initially has no login. The administrator must set a separate secret with `\password feedback_retention` in psql and explicitly enable login for the operator window. Use the `postgresql+psycopg` driver, a direct URL with the `feedback_retention` login in `FEEDBACK_LOOP_RETENTION_DB_URL`, and an existing administrator ID for attribution. Never pass the URL on the command line. Disable the login afterwards. Do not give credentials to the web process.

The grants permit locking the feedback row during application, reading selection fields and deleting evidence. They exclude reading the file bytes, names and captions. The role can append timeline entries. The preview and holds are enforced by this command. Direct SQL access can bypass them, so keep the credentials restricted to the supervised operator. Reapply grants after a restore using the same role, omitting the role creation statement if it already exists.

## Discard local class drafts

In the synthetic tutor view open **Class feedback** and choose the cohort and assignment. Wait for **Saved locally**, select **Discard local drafts** and check the tutor, cohort and assignment in the confirmation. Cancelling keeps the drafts. Confirming removes editable drafts for that selection in this browser only. If another tab changes a draft first, reload and review it before trying again.

A submission awaiting confirmation keeps its draft and shared settings to support safe retries. Other assignments, other accounts, published work and the server database stay unchanged. Use a fresh browser profile for each supervised trial and remove that profile afterwards.

## Limits

Feedback, conversations, moderation, audit history and other records remain. Legacy timeline entries may contain original filenames. This procedure does not erase downloaded files, local drafts, exported documents, Teams records, replicas or backups. Reconcile holds and prior removals before a restored copy returns to service. Test those processes and agree separate retention rules before handling real learner information.
