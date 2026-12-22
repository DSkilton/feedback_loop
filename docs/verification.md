# Independent assignment verification (issue #31)

Tutors create a draft from **Assignments / IV** for an assigned class. A draft contains the title, module and brief. Every change creates a retained numbered revision and clears previous approval and verifier allocation. The assigned author submits the current revision with a review deadline, and the selected independent coordinator records either amendments required or approval, with a meaningful written note. Only the author may release the exact approved revision, and the verifier must still be eligible at release time.

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> AwaitingIV: submit
  AwaitingIV --> AmendmentsRequired: request amendments
  AwaitingIV --> Approved: approve
  AmendmentsRequired --> Draft: revise
  AwaitingIV --> Draft: revise
  Approved --> Draft: revise
  Approved --> Released: release exact revision
```

The coordinator for the course and academic year is the default and has no competing candidate when independent. If the coordinator teaches the target class or authored the assignment, the alternative dropdown is restricted to other currently allocated course coordinators for that academic year who neither teach the class nor authored the draft. No coordinator means no submission. This conservative alternative eligibility policy requires College confirmation; no ordinary lecturer is automatically authorised. Shared-department courses still have exactly one coordinator for the year.

Only current assigned authors and eligible selected reviewers can access drafts, private notes and revision history. Learners can see only released briefs for their own class. Release inserts the assignment and cohort link transactionally, making it available to the existing feedback-entry workflow. Existing synthetic assignments predate IV and are preserved rather than inventing historical approvals; real legacy assignment migration needs separate institutional review. Released revisions are immutable; replacing a released assignment is a separate future versioning policy.

The workflow persists submission/decision/release events, actor, revision, note and timestamps. Version-checked writes reject stale submissions. IV notices are retained separately from feedback notifications and displayed on the IV screen; the existing reminder worker adds a daily, deduplicated notice for eligible reviewers on or after their deadline unless they opt out of reminders. Use the same configured database for the worker and app. It does not send Teams notifications or desktop alerts for IV yet.

The local prototype does not publish to Microsoft Teams, prevent direct Teams publishing, generate template documents, or process real college data. The pre-release IV form, policy for alternative verifiers and institutional permission/migration and concurrent allocation-change controls require review before deployment. The app verifies only the stored title/module/brief; external attachments and later assessment rubric changes are not part of a verified brief.

## Tests

Run `python -m pytest -q mvp/tests/test_verification.py` and the Cypress verification journey. The API suite covers shared courses, conflict and alternate selection, revoked allocation, required notes, amendments, exact revisions, release, stale versions, learner privacy and reminder deduplication.
