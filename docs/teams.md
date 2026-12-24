# Read-only Teams test pilot

The adapter is **off by default**. Use it only with a dedicated, College-approved Microsoft 365 Education test tenant containing synthetic accounts and work. The code cannot establish that tenant contents are synthetic or that an approval reference is genuine. College IT must verify these before connecting. Keep the existing manual Teams process available.

## What the tutor can do

An assigned tutor can look up submission status and open eligible work links for an approved assignment. Feedback Loop calls Microsoft Graph only on a deliberate lookup. It matches individual recipients by the Entra object ID in the approved identity file. Unmapped and group submissions are skipped. Duplicate matches stop the lookup.

| Operation | What happens |
| --- | --- |
| `GET /api/teams/available` | Lists approved local assignment and cohort IDs for this tutor. No call to Microsoft. |
| `POST /api/teams/submissions?cohort_id=computing-26&assignment_id=java` | Requires an authenticated tutor session and CSRF token. Returns only local learner IDs, statuses and eligible links. |
| Publish or republish feedback, return work, read grades, send notifications | Disabled for the live pilot. The application cannot create a publication from a live lookup. |

Lookups check the current role, tutor access, learner approvals, cohort enrolment and local assignment before the call and again before returning data. A missing learner enrolment or revoked learner approval disables that mapping. A lookup never downloads the files or stores a publication binding. Returned links can contain sensitive information. Keep them out of logs and screenshots. Any link deliberately saved as part of a local feedback record is subject to that record’s retention policy.

## Before enabling a connection

1. Obtain a recorded approval for the test tenant, named operators, permitted assignments, individual synthetic learners and tutors, test dates and removal plan. Keep production and real learner data out of this test. The staging deployment remains closed to live authentication.
2. Configure the application’s existing single-tenant Entra sign-in, HTTPS callback and approved identity file. Use the local deployment with `FEEDBACK_LOOP_AUTH_MODE=entra` and demo mode off. Establish the local cohort, assignment and current enrolments first.
3. Use a **separate single-tenant app registration** for Graph. Grant only the Microsoft Graph application permission `EduAssignments.ReadBasic.All` with administrator consent. The application permission covers the tenant. The local mapping restricts this adapter, but cannot limit a compromised credential. Verify the actual grants in Entra. The client credentials flow requests the app’s pre-consented permissions through `https://graph.microsoft.com/.default`.
4. Mount a dedicated Graph secret in a private, read-only file outside the repository. Set `FEEDBACK_LOOP_GRAPH_SECRET_FILE` to its absolute path. Use a separate credential from the sign-in app and session key. Keep request headers, bodies, full URLs, tokens and secret files out of diagnostics.
5. Set `FEEDBACK_LOOP_GRAPH_PILOT_PATH` to the absolute path of a separate, access-controlled UTF-8 JSON file like the example below. Both paths are required. Startup rejects incomplete settings, an unapproved tenant, ambiguous assignments, unknown identities or an incorrect role. Startup makes no Graph request.

```json
{
  "tenant_id": "11111111-1111-4111-8111-111111111111",
  "client_id": "22222222-2222-4222-8222-222222222222",
  "approval": "TEST-26",
  "synthetic_only": true,
  "sharepoint_hosts": ["example-test.sharepoint.com"],
  "assignments": [
    {
      "cohort_id": "computing-26",
      "assignment_id": "java",
      "class_id": "33333333-3333-4333-8333-333333333333",
      "graph_assignment_id": "44444444-4444-4444-8444-444444444444",
      "tutors": ["tutor-1"],
      "learners": ["learner-1"]
    }
  ]
}
```

Replace every example value with approved test values. Use lower-case GUIDs. The tenant must match sign-in. The client ID identifies the Graph reader. Tutor and learner entries are unique **local IDs** resolved through the active Entra identity file. The class and assignment GUIDs come from College IT. Use exact SharePoint hosts for this tenant, including any approved personal site host. An empty list disables SharePoint links. The adapter also accepts HTTPS links on `teams.microsoft.com` and `teams.cloud.microsoft`. Opening a link is a separate user action governed by Microsoft access controls.

## Tutor workflow

Open **Share feedback** and select the mapped cohort, assignment and learner. Only an eligible tutor can see **Check Teams submission** for a mapped assignment. The button requests that learner’s status and opens no links automatically. The server reads the assignment submission list, then requests resources only for that selected learner. Changing the selection or closing the dialog clears results. The read-only response is never saved as a verified publication binding.

Use the existing manual link and confirmation if a submission is missing or Teams is unavailable. A lookup cannot confirm that feedback was recorded. Class-wide browser drafts are limited to the synthetic demo.

## Check and stop the pilot

Run the offline check in the approved server environment. It reads configuration and checks the enabled identities. It does not check tenant contents, consent, live connectivity or local database enrolments.

```sh
python -m mvp.graph_pilot
```

Only an authorised test operator should run this next command, after the approval checks. It obtains an application token and reads one page of submission IDs for the selected binding, requesting at most one ID. It prints a success or failure message and discards the response.

```sh
python -m mvp.graph_pilot --probe --cohort-id computing-26 --assignment-id java
```

Use a synthetic tutor to check an approved class and an unrelated account to confirm denial. A failed lookup returns a generic error. Honour any `Retry-After` interval before trying again. The client follows no redirects and limits paging to the same Graph collection. Tests use `httpx.MockTransport` and simulated sign-in. A passing suite does not confirm a live connection.

To stop, remove **both** Graph environment variables and restart the application. Revoke the app grant and secret, remove mounted files and check the test tenant’s access logs. Restart after changing the Graph settings or rotating credentials. Follow the institution’s review and retention process before considering any other use.

## Microsoft references

- [List submissions and required permissions](https://learn.microsoft.com/en-us/graph/api/educationassignment-list-submissions?view=graph-rest-1.0)
- [List submitted resources and required permissions](https://learn.microsoft.com/en-us/graph/api/educationsubmission-list-submittedresources?view=graph-rest-1.0)
- [Individual submission recipient](https://learn.microsoft.com/en-us/graph/api/resources/educationsubmissionindividualrecipient?view=graph-rest-1.0)
- [Entra client credentials flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow)
