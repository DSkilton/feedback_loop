# Computing learner and tutor QA pilot

## Purpose

Test whether the Feedback Loop Kanban board makes feedback easier to **understand, act on and discuss**. Feedback remains teacher-authored. The application must not replace a tutor's professional judgement or pastoral relationship.

## Prepare a synthetic session

This is a test plan and a blank recording sheet. No learner outcomes have been collected. Arrange any supervised sessions through the College's approved process. Participation is optional. Offer a break or an alternative input method and let anyone stop at any point.

Use an isolated development machine, a fresh browser profile with notifications off and a new disposable database per pair. From the repository root, after the [local setup](../README.md#run-locally), run the following in a fresh PowerShell session.

```powershell
$session = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$env:FEEDBACK_LOOP_DB_URL = "sqlite:///" + (Join-Path $session.FullName 'pilot.sqlite3').Replace('\', '/')
$env:FEEDBACK_LOOP_DEMO_MODE = '1'
$env:FEEDBACK_LOOP_DEPLOYMENT_MODE = 'local'
$env:FEEDBACK_LOOP_AUTH_MODE = 'disabled'
Set-Content -LiteralPath (Join-Path $session.FullName 'boundary.txt') -Value 'Synthetic example. Zero accepted. Negative value rejected.' -Encoding utf8
$session.FullName
python -m uvicorn mvp.api:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000> on that machine. Keep the [facilitator sheet](http://127.0.0.1:8000/assets/pilot-session.html) in a separate facilitator window, or print the [standalone file](../web/pilot-session.html) before starting. It holds task counts in memory only. Use one tally per pair per task. Close it between groups after transferring the combined totals to the approved record. Use the seeded fictional accounts only. All references to Teams are simulated. Never open a live tenant, enter real coursework or add personal details. The role selector is a demo control. It grants access to other fictional views and does not test College sign-in.

## Suggested roles and session

- Two to five volunteer computing learners plus one or two computing tutors.
- One tutor moderates the practice dataset and observes usability rather than assessing individual learners.
- Approximately a short classroom workshop with think-aloud discussion and an anonymous usability questionnaire, when approved through College processes.
- Record reproducible bugs without naming learners or including work samples.

## Facilitator script for 25 minutes

Introduce the session with “We are trying out the software. You can ask for help, pause or skip anything. Please tell us what you expect each button to do.” Give the task before the hint. Count a task as prompted only if the facilitator explains how to do it. Using assistive technology is independent work.

| Time | Ask the pair to do this | Observe |
| --- | --- | --- |
| 0–4 min | Switch to Alex Taylor and find the Java feedback about setters. Explain the next step in your own words. | Can the learner distinguish this action from the longer-term target? |
| 4–10 min | Start the action, post a question and attach the prepared `boundary.txt` file. Submit for review with a fictional explanation. | Does the learner find the attachment and comment confirmation? Who do they think can close the loop? |
| 10–15 min | Switch to Jo Morgan, open the same action and inspect the evidence. Return the work once. Switch back to Alex to explain another change and resubmit. | Is the difference between returning and closing work clear? |
| 15–19 min | As Jo, record a judgement, explain the decision and close the action. As Alex, find the completed action and the review note. | Can both people identify the result and how to find it later? |
| 19–23 min | Repeat the opening and closing of dialogs with the keyboard, then check a phone-width layout. | Is focus visible throughout? Is any text or control clipped? |
| 23–25 min | Ask the questions below. Offer time to answer separately. | Record common themes and missing features in aggregate only. |

For keyboard checks, use Tab to reach **Skip to main content** and Enter to activate it. From the tutor board use Tab and Enter to open **Share feedback**, then **Add criterion**. Escape should return to **Add criterion**, then a second Escape should return to **Share feedback**. On a feedback card, first read the assignment and status, open the conversation and press Escape. Focus should return to that card. After a status change, it should follow the card to its new column.

For manual screen-reader checks, record the browser and assistive technology combination, for example NVDA with Firefox. Listen for the dialog name, control labels, short confirmation after posting a comment and the explanation when a required next step is missing. Check that changing a filter announces the record count without rereading the board. Repeat at 200% zoom and at 320 CSS pixels. If a check cannot be run, mark it untested. Passing browser automation alone cannot establish screen-reader usability.

## Additional checks for the facilitator

### Learner tasks

- [ ] Locate the next step on a Java/database assignment.
- [ ] Explain in their own words what the tutor is asking them to improve.
- [ ] Move an action to **In progress** using mouse **and keyboard**.
- [ ] Leave a question for the tutor, then find the reply in the timeline.
- [ ] Attach a small PDF/TXT evidence file and describe what it shows.
- [ ] Submit an improvement for tutor review with a short explanation of their changes.
- [ ] Verify that the learner **cannot close** the feedback loop.
- [ ] Check the experience at phone, tablet and desktop widths.
- [ ] Describe which labels, symbols or steps are confusing or unnecessary.

### Tutor tasks

- [ ] Use a fictional Teams reference such as Demo Java 01 and simulate the confirmation.
- [ ] Create a teacher-authored entry in Feedback Loop with its Teams reference.
- [ ] Try to submit the entry without confirming initial feedback was recorded in Teams; it should be rejected.
- [ ] Set **Feedback requires student action** and include one short, actionable next step.
- [ ] Review evidence from an assigned learner and return work for improvements.
- [ ] Close a reviewed action, then reopen it and explain the reason.
- [ ] Mark the same development focus on **two different assignments** and locate it in the recurring focus panel.
- [ ] Discuss whether the focus panel improves tutor conversations or risks being misunderstood as a judgement about the learner.

### Course, criterion and long-term target QA

- [ ] Compare tutor Jo Morgan's Computing Pilot A cohort against tutor Sam Patel's Pilot B cohort. Neither should see the other's learner feedback.
- [ ] Check that the learner cohort view contains no classmate roster.
- [ ] Tutor selects a Java assignment criterion from the rubric and writes personal feedback in their own words.
- [ ] Tutor adds a new criterion code and description for an authorised assignment.
- [ ] Tutor creates a long-term improvement target and links feedback from **two different assignments**.
- [ ] Learner can see the target and assignments, but cannot mark the target achieved.
- [ ] Tutor cannot mark the target achieved until at least one linked feedback action has been closed.
- [ ] Tutor writes a short professional explanation, marks the target achieved, and can reopen it with another explanation.
- [ ] Verify that manually tagged repeated needs are separated by teaching cohort.
- [ ] Ask whether the distinction between a one-off feedback **action** and a longer-term **target** is clear to learners.
- [ ] Demonstrate that no teacher or learner can self-enrol into another cohort.

### Quality / IT tests

- [ ] Quality sees totals on Reports. Separately, check the wider **read-only Oversight** view. Quality can see names, feedback, timelines and review notes across courses. Allocated staff should see only their scope. Neither route should allow a Quality user to download private attachments. Do not enter pastoral records.
- [ ] Another learner cannot view or download a classmate's attachments.
- [ ] Try harmless unsupported files, a renamed text file with a PDF extension and an oversized text fixture. Confirm refusal without supplying any actual malware.
- [ ] Anonymous requests and untrusted identity headers are rejected when development mode is disabled.
- [ ] Navigate the entire interface with keyboard only; assess focus order, labels and visibility.
- [ ] Check screen reader announcements and contrast against WCAG 2.2 AA.
- [ ] No requests are sent to an AI model or an external student-feedback service.

## Learner feedback questions

1. Could you find what to do next without help?
2. What did you think **Ready for review** meant?
3. Could you identify who decides whether an improvement is complete?
4. Did the timeline help explain the feedback conversation?
5. Did you feel the teacher's own words were clear and personal?
6. What should be changed before this is offered to more learners?

## Aggregate results sheet

Copy this blank table into an approved internal record. Collect totals only. Omit names, participant codes, identifying quotations, timings by person, screenshots, contact details and real work. Use one tally per attempted task. Keep skipped or untested tasks separate from attempts.

Build or commit ______ · Test device and browser ______ · Input methods tested ______ · Session count ______

| Task | Independent | With a prompt | Blocked | Skipped or untested | Main obstacle |
| --- | --- | --- | --- | --- | --- |
| Find and explain the next action | | | | | |
| Start work, discuss and attach evidence | | | | | |
| Submit and identify who decides | | | | | |
| Return, resubmit and complete | | | | | |
| Find the completed action and tutor note | | | | | |
| Navigate dialogs and restore keyboard focus | | | | | |
| Use the narrow layout | | | | | |

Compare independent completions out of attempted tasks at the understanding, action and completion stages. Report small counts directly. Repeat the same tasks after a change and record what improved or remains unclear. Never grade learners from these observations.

**Stop the session** if anyone sees another account's restricted evidence, can close their own action or accidentally enters personal information. Keep sensitive incidents in the approved internal reporting process. For ordinary usability bugs, record only the fictional role, build, browser, reproduction steps, expected behaviour, actual behaviour and impact. Reproduce independently with synthetic data before opening any public issue.

**Decision** ☐ Repeat after fixes ☐ Ready for further supervised testing ☐ Incomplete

Proceed only when all participating learners can locate the next action, access checks pass and no essential task is blocked. Record unresolved barriers, owners and retest dates. This decision concerns another supervised test only.

Top issue ______ · Proposed change ______ · Owner role ______ · Retest date ______ · Result ______

Afterwards, stop the server, close the PowerShell session and remove the disposable browser profile, synthetic database directory and any downloaded sample files. Keep only the approved aggregate notes.

## Repeat the automated journeys

With a separate, freshly seeded local synthetic server running, install the repository's browser dependencies and run the focused regression suite from the repository root.

```sh
npm install --no-package-lock
npm run test:e2e -- --spec "cypress/e2e/accessibility.cy.js,cypress/e2e/supervised-pilot.cy.js"
```

The automated journeys exercise keyboard activation, dialog focus, role switching, a tutor and learner conversation, direct rejection of learner closure, information-only reopening and a 320-pixel layout. The supervised rehearsal also uses a fresh fictional action, a text upload, an authorised download, two denied downloads, a return, resubmission and tutor sign-off. Keep the human observations and automated results separate.

## After a supervised session

| Stage | Independent / attempted | Shared obstacle | Change to try | Retest result |
| --- | --- | --- | --- | --- |
| Understand the next action | — | — | — | — |
| Act and submit | — | — | — | — |
| Revise and find the decision | — | — | — | — |

Use the corresponding task counts from the sheet. Include prompted and blocked tasks in attempts. Mark missing stages untested. If a stage combines two tasks, add both numerators and both denominators and label the unit as tasks. Take any stop condition to the designated College contact first. For a reproducible, non-sensitive issue, use the fictional steps and propose one change with the expected outcome for the next session. The facilitator and the College decide whether to repeat.
