# Microsoft integration and pilot limits

Use fictional accounts and assignments in an isolated, approved test environment. Local demo identity switching, Microsoft sign-in and the locked-down PostgreSQL staging drill are separate paths. Production remains disabled. No live tenant result is claimed here.

## Microsoft Entra ID

1. IT registers a single-tenant web application with a dedicated HTTPS callback at `/auth/callback`. Require an assigned app role. Use `Feedback.Learner`, `Feedback.Tutor` or `Feedback.Quality`. Quality reporting and roster management have different permissions.
2. Use a fresh isolated database and follow [provisioning and offboarding](../../docs/provisioning.md) to approve fictional users, roles, effective dates and classes. Sign-in cannot create a user or grant a teaching group. Reserve the shorter identity mapping for already provisioned accounts with separate controls.
3. Serve only over a trusted HTTPS endpoint. Keep demo mode off. Provide secrets from an approved service outside the checkout and logs. Example variable names follow.

~~~text
FEEDBACK_LOOP_AUTH_MODE=entra
FEEDBACK_LOOP_ENTRA_TENANT_ID=<approved-tenant-uuid>
FEEDBACK_LOOP_ENTRA_CLIENT_ID=<registered-application-uuid>
FEEDBACK_LOOP_ENTRA_CLIENT_SECRET=<retrieved-from-secret-manager>
FEEDBACK_LOOP_ENTRA_REDIRECT_URI=https://<approved-host>/auth/callback
FEEDBACK_LOOP_SESSION_SECRET=<random-secret-at-least-32-characters>
FEEDBACK_LOOP_ENTRA_ALLOWLIST_PATH=/run/secrets/approved-identity-map.json
~~~

The server uses OIDC with PKCE. It verifies tenant, issuer, audience, object ID, matching application role and local account. A signed HTTPS-only cookie holds session information and a CSRF token. Its contents are readable by the holder. Keep identifiers out of logs. Changes to the approved file invalidate sessions. Removing a role solely in the tenant may take time to affect an existing session. Suspend local access immediately when required.

## Teams and evidence

The normal workflow is manual. Record initial feedback in Teams, add the assignment reference and confirm the handoff in Feedback Loop. A reference alone cannot prove what was recorded. Full identifiers allow duplicate checks. Teachers write the feedback and decide when to close it. The recurring focus panel groups tutor-entered tags over at least two assignments for discussion.

Review [Teams assignment access](../../docs/teams.md) separately. Signing in never implies permission to publish or access an entire tenant. Do not configure publishing or activity delivery for the read-only test.

[Attachment protection](../../docs/evidence.md) requires a separate encryption key and local scanner outside the demo. [Evidence expiry](../../docs/retention.md) needs an authorised operator and an agreed policy. The unconfigured demonstration stores synthetic files in plaintext.

## Evidence to collect before any wider pilot

- IT verifies each role, unmapped and disabled accounts, class transfer, revoked sessions, HTTPS, secret rotation and recovery. Record pass or fail in a private register.
- The College confirms data protection, safeguarding, accessibility, hosting, incident response, access review and retention decisions.
- Run the [supervised synthetic session](qa-pilot.md) separately. Use the [deployment drill](../../docs/deployment.md) for database recovery. Neither exercise establishes permission to use identifiable records.
