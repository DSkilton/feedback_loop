# Private feedback attachments

Only the assigned learner can attach evidence to work in progress or ready for review. The learner and assigned tutor need a current cohort enrolment to download it. Each action accepts up to five PDF, PNG, JPEG or UTF-8 text files, each up to 2 MiB.

## Configuration

| Application mode | Behaviour |
| --- | --- |
| Explicit local demo, both settings absent | Plain synthetic attachments for offline teaching and tests. No malware scanner is used. |
| Outside demo, both settings absent | Upload and download are unavailable. Normal authentication rules still apply first. |
| Both settings provided | Scan on upload and download. Encrypt each payload before committing it. |
| Partial configuration, relative paths or missing or invalid key | Startup fails. An unreachable or inconclusive scanner blocks the operation. |

Use only synthetic material. Keep demo databases separate from protected databases. The built-in PostgreSQL rehearsal directly seeds synthetic bytes to test backup fidelity. It does not exercise the scanner.

For a supervised local test on Linux, install the MVP requirements and run an approved ClamAV daemon with current signatures. Configure a private Unix socket accessible to the app account. Check its file, stream and scan limits against the allowed attachment size. Use a local development database.

| Variable | Value |
| --- | --- |
| `FEEDBACK_LOOP_EVIDENCE_KEY_FILE` | Absolute path to a read-only secret containing exactly 32 random bytes, outside the project and the database. |
| `FEEDBACK_LOOP_CLAMD_SOCKET` | Absolute path of the daemon's Unix socket, mounted into the web process if it runs in a container. |

For a disposable test from the repository root, adjust the socket path to match the local daemon.

```sh
set -eu
umask 077
drill=$(mktemp -d)
export FEEDBACK_LOOP_EVIDENCE_KEY_FILE="$drill/key"
export FEEDBACK_LOOP_CLAMD_SOCKET=/run/clamav/clamd.ctl
export FEEDBACK_LOOP_DB_URL="sqlite:///$drill/synthetic.db"
export FEEDBACK_LOOP_DEMO_MODE=1
export FEEDBACK_LOOP_DEPLOYMENT_MODE=local
export FEEDBACK_LOOP_AUTH_MODE=disabled
python -c 'import os, pathlib, secrets; pathlib.Path(os.environ["FEEDBACK_LOOP_EVIDENCE_KEY_FILE"]).write_bytes(secrets.token_bytes(32))'
python -c 'from mvp.evidence import EvidenceProtection; EvidenceProtection.from_environment(False).scan(b"Synthetic review note"); print("Scanner accepted sample")'
python -m uvicorn mvp.api:app --host 127.0.0.1 --port 8000
```

1. Start work as the synthetic learner. Attach a small text file, then download it as the assigned tutor. Check that the content matches.
2. Stop the test app and point the socket setting at an unused absolute path. Restart the app against the same test database and key. Both upload and download should fail with HTTP 503. No attachment or timeline event should be added.
3. Restore the correct socket path and restart. Confirm the existing attachment is readable again. Stop the app, remove the disposable key and database from the private test directory, then close the test shell.
4. Run `python -m pytest -q mvp/tests/test_evidence.py` in a clean test environment. These tests simulate scanner replies, including a detection, a timeout and malformed responses.

## Protection and recovery

The app sends the file bytes using the [ClamAV INSTREAM protocol](https://docs.clamav.net/manual/Usage/ClamdProtocol.html). It accepts only a complete clean result. A detection blocks the file with HTTP 422. A missing result, timeout or scanner error returns HTTP 503. The app rechecks access after scanning and sends successful downloads as attachments with browser caching disabled.

The existing database binary column stores a version marker, a random 12-byte nonce and the [AES-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM) ciphertext and authentication tag. The record ID, feedback ID, author, filename, media type, caption and digest are bound to the ciphertext. These metadata remain readable in the database. The protected reader refuses legacy plaintext and changed records. There is no automatic conversion or key rotation.

Keep the matching key available separately for every retained encrypted backup. Test recovery with a copy before changing keys. Access to the key, database, scanner socket, temporary upload files and backups must be reviewed together. Set request limits at the proxy as multipart parsing can spool uploads before endpoint validation. Confirm scanner health, signature updates and handling of unreadable files with College IT before a pilot. Institutional approval and production deployment remain outstanding.

Use the [retention rehearsal](retention.md) to test expiry on a disposable copy. No automated deletion is enabled.
