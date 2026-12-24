# Feedback Loop

**Teacher-led feedback, learner-led improvement.**

Feedback Loop is a computing learner co-design project for a potential Middlesbrough College pilot. Its goal is to make feedback a genuine conversation with visible next steps, student progress, and tutor review. Teachers write **all** feedback; the product does **not** generate feedback using AI.

## New prototype

See **[MVP setup and instructions](mvp/README.md)**.

The prototype provides:
- Learner and tutor **Kanban** board with next steps and two-way discussion.
- **Feedback requires student action** checkbox.
- Learner progress evidence when requesting tutor review.
- **Tutor-only** feedback closure and reopening.
- Separate **aggregate QA reporting** dashboard.
- A manually recorded Teams reference for initial assessment feedback.
- Class-wide feedback entry with recoverable local drafts, independent saves and version checks.
- Course, department and staff allocation oversight, private notifications, review reminders and validated CSV/XLSX roster preview/import.

> The local identity switch is a development tool. Keep the demo server bound to `127.0.0.1`.

### Run the MVP locally

~~~bash
python -m pip install -r mvp/requirements.txt
FEEDBACK_LOOP_DEMO_MODE=1 python -m uvicorn mvp.api:app --host 127.0.0.1 --port 8000
~~~

Open http://127.0.0.1:8000.

PowerShell and full developer instructions are in [mvp/README.md](mvp/README.md).

### Repository branches

- `master` — integrated web MVP.
- `archive/teaching-prototype-2025` — preserved original teaching prototype.
- Feature branches correspond to individual GitHub tickets and are merged after passing CI.

### Pilot preparation

Use fictional records only. There is no approved Microsoft test tenant and no human trial result.

| Review | Where to start |
| --- | --- |
| Privacy and safeguarding | [Draft impact assessment](docs/pilot-privacy.md), [data flows and processing register](docs/pilot-data-flows.md), [learner explanation](docs/learner-privacy.md) |
| Account and class access | [Microsoft integration](mvp/docs/college-integration.md), [provisioning and revocation](docs/provisioning.md), [oversight](docs/organisation.md) |
| Session planning | [Supervised rehearsal](mvp/docs/qa-pilot.md) and [class performance checks](docs/performance.md) |

Reports show totals. Quality also has a separate read-only oversight screen with individual feedback across courses. Review that scope before handling personal records. Private attachment downloads are restricted to the authorised participants.

### Development roadmap

The MVP includes independent assignment verification, moderation and document generation. Teams integration is tested with simulated services. Live College sign-in and production deployment remain disabled.

For [PostgreSQL staging and recovery](docs/deployment.md), run `python deployment/rehearse.py` with Docker Compose v2. The drill creates and removes two isolated environments using synthetic data.

Follow the [issues](https://github.com/DSkilton/feedback_loop/issues) for Microsoft integration, learner and tutor co-design, accessible UI improvements, reporting and deployment work.
