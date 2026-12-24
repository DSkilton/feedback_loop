# Provision synthetic Entra pilot accounts

IT controls the identity file, the provisioning login and the operator setting. Keep them outside the repository. The CLI changes only the pilot database. It cannot register an Entra account, grant directory roles, create a class or publish to Teams. Sign-in never creates accounts. Use fabricated data until institutional review and tenant approval are complete.

## Prepare a private identity file

Start with an existing, migrated test database, a separately approved local administrator and reviewed class IDs. For a local rehearsal, use a disposable copy of the seeded demo database. Stop the demo server and keep it isolated from the sign-in service.

Save this synthetic example as UTF-8 JSON outside the checkout. Adjust the inclusive UTC dates for your test window.

```json
{
  "33333333-3333-4333-8333-333333333333": {
    "user_id": "staff-1",
    "name": "Synthetic Tutor",
    "role": "tutor",
    "enabled": true,
    "cohorts": ["computing-26"],
    "valid_from": "2026-09-01",
    "valid_until": "2027-07-31"
  }
}
```

Each key is a tenant-specific Entra object ID. Each local ID may appear once. Use stable learner or staff IDs with up to 40 letters, digits, hyphens or underscores. Verify the tenant, object ID, local ID, name, role and **complete** class list against the approved roster. Omitted classes will be removed for managed accounts. No account is matched by email or display name.

Managed profiles support only `learner` and `tutor`. Any existing account must already have the same name and role. A changed role, account transfer or conflicting enrolment stops the transaction. Disable the account and request a separate reviewed migration for changes of role or identity. Keep privileged roles and annual oversight responsibilities under separate review.

The original two-field `user_id` and `role` format still allows access to manually maintained, existing accounts. It has no automatic expiry or membership reconciliation. Never use it for new pilot participants. Previously managed identities cannot revert to it. Protect and retain the `entra_provision` audit records because they bind each tenant and object ID to its local account.

## Preview and apply

Run from the repository root with the MVP dependencies installed. This PowerShell example assumes the seeded synthetic administrator `admin-1` and class `computing-26` already exist. Only an administrator listed in `FEEDBACK_LOOP_ORGANISATION_ADMIN_USERS` may be named as operator. Secure the runner and its environment as the operator setting is a local attribution, not an interactive sign-in.

```powershell
$env:FEEDBACK_LOOP_DEPLOYMENT_MODE = "local"
$env:FEEDBACK_LOOP_PROVISION_DB_URL = "sqlite:///C:/pilot/pilot.db"
$env:FEEDBACK_LOOP_PROVISION_OPERATOR = "admin-1"
$env:FEEDBACK_LOOP_ORGANISATION_ADMIN_USERS = "admin-1"
$env:FEEDBACK_LOOP_ENTRA_ALLOWLIST_PATH = "C:/pilot/identities.json"
$env:FEEDBACK_LOOP_ENTRA_TENANT_ID = "11111111-1111-4111-8111-111111111111"
python -m mvp.provision
```

1. Compare the proposed account, membership, inactive and changed-profile counts with the approval. Investigate every unexpected removal. Preview is read-only.
2. Copy the returned `preview` value into the command below. The token detects a changed plan and does not grant permissions.
3. Run the preview again. Expect zero changed profiles, zero new accounts and no membership changes. The inactive count still includes all disabled and out-of-window profiles.

```powershell
python -m mvp.provision --apply PREVIEW_TOKEN
python -m mvp.provision
```

Apply checks the plan again and commits once. If the file, database state or UTC day changes, obtain a fresh preview. The audit stores the operator, local ID, change counts, activation state and identity/profile fingerprints. Treat these as sensitive records.

## Restrict database access

SQLite is for local rehearsals only. For PostgreSQL staging use a separate, non-owner login `feedback_provision` and inject its `postgresql+psycopg` URL from a secret store into `FEEDBACK_LOOP_PROVISION_DB_URL`. The command never defaults to the web application URL. Apply the [staging runtime grants](../deployment/runtime.sql) first to restrict default public access. Have the owner grant only these permissions to a login with no role memberships, elevated attributes, database creation, temporary tables or schema creation access.

```sql
GRANT CONNECT ON DATABASE feedback TO feedback_provision;
GRANT USAGE ON SCHEMA public TO feedback_provision;
GRANT SELECT ON mvp_users, mvp_cohorts, mvp_enrolments, mvp_organisation_changes TO feedback_provision;
GRANT INSERT ON mvp_users, mvp_enrolments, mvp_organisation_changes TO feedback_provision;
GRANT DELETE ON mvp_enrolments TO feedback_provision;
GRANT USAGE ON SEQUENCE mvp_enrolments_id_seq, mvp_organisation_changes_id_seq TO feedback_provision;
```

Account creation, secure connection settings, schema migration and initial operator setup are separate IT tasks. Keep provisioning credentials out of the web container. Production mode is blocked.

## Verify sign-in and revoke access

Use the [College integration guide](../mvp/docs/college-integration.md) to configure a dedicated single-tenant application. Verify HTTPS, the exact callback, an assigned application role, token issuer, tenant, audience and object ID. Test one learner and one tutor with synthetic records. Confirm that a different class, a conflicting role, an unlisted account and a demo header cannot grant access.

Mount the protected mapping directory read-only for the web process. Have IT replace the file atomically on every instance. The next authenticated request checks the current file, dates, approved binding and local enrolments. Changing the mapping invalidates existing sessions. The session also expires at the earlier of the ID token expiry and eight hours. Directory-only changes may take until the next sign-in to appear.

To revoke access, set `enabled` to `false`, publish the file and test the previous session. Preview and apply to remove teaching memberships. Review oversight assignments and revoke the directory app role separately. An omitted account loses sign-in but the CLI leaves its database rows untouched. Run reconciliation at the start and end of each enrolment window. Deactivation retains feedback history.

Microsoft references cover [ID token claims](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference), [claims validation](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation) and [the authorization code flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow).
