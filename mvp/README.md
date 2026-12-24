# Feedback Loop — Computing pilot

A **teacher-led** platform for closing the feedback loop. The learner and tutor interface is a responsive Kanban board; the quality-assurance interface is a separate aggregate reporting dashboard.

**Developer setup:** The identity switch is available in local mode and is not production authentication. Keep local mode bound to `127.0.0.1`; an Entra ID adapter is available for a separately configured deployment.

## Principles

- Teachers write all feedback themselves. **No AI-generated feedback.**
- Teachers record initial assessment feedback in **Microsoft Teams and Feedback Loop**. They must tick a **manual Teams confirmation** box when adding the next step; Teams class/assignment/submission IDs are optional to prevent exact duplicates. There is **no automatic Teams sync**.
- Follow-up comments and next-step progress take place in Feedback Loop.
- A tutor ticks **Feedback requires student action** to create a learner action. If unticked, it is shared for information only.
- Learners can advance or revise their work but cannot close the loop. A tutor must review and explicitly close it.
- When a learner requests tutor review they must explain what they changed; the explanation is stored in the progress timeline.
- Learners can attach small **PDF, PNG, JPEG and TXT evidence files** (up to 2 MiB each, five per action) on their own active feedback. Downloads remain private to the learner and their tutor.
- Tutors see **recurring development focus tags** when they have marked the same area on at least two different assignments for a learner. These are professional observations, never AI-inferred weaknesses.
- Students and tutors belong to an approved **teaching cohort**. Tutors see only assigned learners and cohort assignments. A second fictional cohort is included to test access boundaries.
- Tutors can select assignment-specific **assessment criteria/rubrics** and write short personal feedback against them.
- Teachers can create long-term **learner improvement targets**, link feedback from several assignments, then confirm achievement or reopen the target with a written professional judgement. Learners can read their own targets but cannot close them.
- Individual student boards are private. Quality staff and allocated staff have scoped, read-only oversight; teaching writes remain cohort/owner scoped.
- Pastoral notes are not part of the current feedback or reporting models.

## Run locally

Python 3.11+ is recommended.

~~~bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r mvp/requirements.txt
FEEDBACK_LOOP_DEMO_MODE=1 python -m uvicorn mvp.api:app --host 127.0.0.1 --port 8000
~~~

On Windows PowerShell, set the environment variable first:

~~~powershell
$env:FEEDBACK_LOOP_DEMO_MODE="1"
python -m uvicorn mvp.api:app --host 127.0.0.1 --port 8000
~~~

Open <http://127.0.0.1:8000>. The local development environment starts with two computing cohorts, tutors, learners, rubrics, long-term targets and a QA administrator. Switch views using the selector. The SQLite file `feedback_loop_mvp.db` is local and must not be committed. For development schema changes, reset the local database as needed; any deployed database requires reviewed migrations.

## Tests

~~~bash
python -m pytest -q mvp/tests
node --check mvp/web/app.js
~~~

Read [cohort, rubric and long-term target architecture](docs/learning-foundations.md) for the data model, teacher workflows and access rules.

## Architecture and design patterns

See **[State Machine, Observer and CQRS-style read models](docs/design-patterns.md)** for the diagram, transition table and SOLID rationale.

The quality reporting projection can now be **checked and repaired independently of the dashboard**, with restricted operator permissions and audit records. See the [reconciliation runbook](docs/reconciliation.md) (issue #23).

- `mvp/workflow.py` centrally controls valid learner/tutor state transitions. Only a tutor may close feedback.
- `mvp/events.py` publishes typed changes to independent, synchronous audit and reporting observers.
- `mvp/reporting.py` maintains aggregate counters in the same database transaction; the QA dashboard reads counters without scanning individual feedback each time.
- `mvp_domain_events` records structured workflow provenance, including explicit tutor approval of closure.
- These improvements retain the existing browser interface and do **not** introduce full event sourcing, external messaging or automatic feedback writing.

The `mvp_report_counters` and `mvp_domain_events` tables are created automatically for local development; an existing database is backfilled once. Use reviewed migrations for deployment.

Read [Microsoft integration setup](docs/college-integration.md) before configuring Entra ID. Authentication is disabled by default unless development mode or Entra ID is explicitly selected.

The original teaching prototype is preserved on `archive/teaching-prototype-2025`; `master` now contains the integrated MVP.

## Additional implemented workflows

- [Independent assignment verification](../docs/verification.md): draft revisions, independent coordinator review, amendments, exact-revision release, deadline notices and class-scoped released briefs (issue #31).

- Bulk teacher feedback, recoverable IndexedDB drafts, idempotent independent learner saves, meaningful teacher review decisions and version-checked status changes (PR #25).
- [Organisation and staff allocations](../docs/organisation.md) (PR #28), including scoped oversight and one coordinator per course/year.
- [Notification inbox and reminder worker](../docs/notifications.md) (PR #29); no live Teams delivery.
- [CSV/XLSX roster validation and preview-first import](../docs/rosters.md) (PR #30).

[Continuous integration](https://github.com/DSkilton/feedback_loop/actions/workflows/python-app.yml) covers Python, JavaScript syntax, browser journeys, PostgreSQL migrations and the synthetic recovery rehearsal. Accessibility, security and institutional approval remain separate gates. Run `npm install` then `npm run test:e2e` against a separate local seeded demo server.

## Workflow

\`Action required → In progress → Ready for review → Completed\`

- Learner: Action required ↔ In progress ↔ Ready for review (within the supported transitions).
- Tutor: review submitted work, return it for more work, or close it. Tutor can reopen a closed loop.
- Information-only feedback does not enter the actionable board and can be marked reviewed by a tutor.
- Every status change is recorded in a timeline. Tutor and learner can add comments.
- Quality reporting shows aggregate counts and tutor-tagged focus areas, not individual pastoral notes.

## Deliberately out of scope for this MVP

Live College authentication, a verified IT-managed roster, Graph/Teams synchronisation, production scheduler deployment, genuine pastoral records, production pre-release IV policy and template approval, secure evidence storage and malware scanning, reviewed production migrations, exports and retention policy remain outstanding. Local roster import and notifications are not live institutional integrations.

## Learner QA

Use the [learner and tutor QA guide](docs/qa-pilot.md) to review accessibility, clarity, mobile layout and feedback-loop progression.

## Extension workstreams

- [Template-driven documents](../docs/documents.md) and [post-assessment moderation](../docs/moderation.md). Approved template catalogue required.
- [Teams submitted work](../docs/teams.md), [feedback publication outbox](../docs/teams-publication.md) and [activity delivery](../docs/teams-activity.md): tested with injected mocks; no live tenant enabled.
- [PostgreSQL staging and release gates](../docs/deployment.md): run `python deployment/rehearse.py` from the repository root to check the staging image, backup and recovery using synthetic data. Production deployment remains blocked.
