# Feedback Loop data flows and processing register

**Draft for College review · 24 December 2026 · No live tenant approved.** Read with the [impact assessment](pilot-privacy.md) and [learner explanation](learner-privacy.md). Fictional class records only. A volunteer's observation, an operator ID or a connection log may still identify a person.

## Local rehearsal

The facilitator uses a fresh profile and a disposable database on one machine. A role switch grants access to fictional views. The facilitator sheet keeps counts in page memory. Choosing print creates a separate copy.

```mermaid
flowchart TD
  A["Disposable browser profile"] -->|"Demo identity and fictional work"| B["Loopback API"]
  A -->|"Class drafts"| C["Local browser storage"]
  B -->|"Feedback, files and audit events"| D["Disposable database"]
  B -->|"Authorised download"| E["Local files"]
  F["Facilitator sheet"] -->|"Optional print"| G["Approved aggregate record"]
  C --> H["End of session clean-up"]
  D --> H
  E --> H
```

No sign-in, outbound notifications or Microsoft reads are needed. The local demo can store unencrypted attachments. Discard the browser profile, downloads and database after the exercise. Do not use the identity switch on a shared network.

## Optional Microsoft test boundary

This separate design is disabled in the rehearsal. IT would have to approve an isolated, synthetic-only tenant and two distinct applications. A tutor lookup reads the assignment list of submissions, which can contain recipients outside the local selection. Only approved matches proceed to resource lookup. Opening a link leaves the application.

```mermaid
flowchart TD
  A["Tester browser"] -->|"Sign in"| B["Single-tenant Entra"]
  B -->|"Code via HTTPS callback"| C["Feedback Loop server"]
  C -->|"Exchange code and verify token"| B
  D["IT approval file"] -->|"Object IDs, roles and scope"| C
  D --> E["Provisioning operator"]
  E -->|"Accounts and enrolment audit"| F["Pilot database"]
  C -->|"Check role and class"| F
  C -->|"Separate app credential"| G["Graph token endpoint"]
  C -->|"Approved assignment read"| H["Graph Education"]
  H -->|"Status and resource metadata"| C
  C -->|"Scoped view and signed session"| A
  A -->|"Optional link, Microsoft permissions"| I["Teams or SharePoint"]
```

The Graph application permission is tenant-wide. Local mappings restrict the app's behaviour but cannot reduce the grant itself. Keep credentials and maps off the client and out of logs. The lookup does not save a submission binding, publish feedback or copy files. An explicitly entered Teams reference or work link is stored with feedback. See the [Microsoft integration guide](../mvp/docs/college-integration.md).

## Proposed protected file and review path

The learner can attach work to their own eligible thread. File protection outside the demo requires an encryption key and a local scanner. If either service is unavailable the file path must fail closed. Other feedback fields remain readable in the database.

```mermaid
flowchart TD
  L["Enrolled learner"] -->|"File and caption"| S["Authorised upload"]
  S -->|"Temporary bytes"| V["Local malware scanner"]
  V -->|"Clean result"| K["Encrypt file payload"]
  K --> D["Database"]
  D -->|"Decrypt and rescan"| T["Authorised download"]
  T --> P["Assigned learner or tutor"]
  D -->|"Feedback, notes and links"| O["Allocated oversight and Quality"]
  D -->|"Totals"| R["Quality reports"]
  D -->|"Separate copy"| B["Restricted backups"]
  D -->|"Approved expiry minus holds"| X["Attachment removal and audit"]
```

A rejected scan must not create an attachment. Validate temporary storage, log redaction, signature updates, key recovery and proxy limits. Restrict every copy. Raw attachments are excluded from Oversight. Comments, review notes, work URLs and some file metadata can be visible there.

## Draft controller register

Proposed controller **Middlesbrough College**. Confirm legal entity, address, contact, DPO, joint-controller status if relevant, processors, subprocessors and contracts in the private register. Owner proposed for each row below. No hosting region, destination country, transfer safeguard or disposal period is approved. Resolve these for every row, including support access, before collecting identifiable records.

| Purpose and owner | People, source and minimum data | Recipients and stores | Proposed trigger and disposal check |
| --- | --- | --- | --- |
| Admit the right users · IT | Test learners and staff, IT roster and Entra, name, object/local ID, role, dates, class, signed session | IT, service, private mapping file, identity provider, browser and database | Disable on exit or transfer, revoke sessions, reconcile classes, check access denial, expire identity history on its own approved schedule |
| Teach and review · curriculum lead | Learner and tutor, assignment, criterion, next step, target, link, comment, judgement, timing, status and in-app notice | Participants, authorised oversight, Quality, service and database | Review at course end and after appeal windows, hold disputed records, verify removal of linked records and reports |
| Check a submission · IT | Assignment recipients and tutor, class and submission IDs, status and permitted resource URLs from Graph | Separate Microsoft services, server memory, assigned tutor browser and Microsoft access logs | Clear view on selection change, close and sign out, confirm log and token expiry separately |
| Verify and moderate · quality lead | Staff and learners, assessment metadata, sample, decision, reviewer, optional marks and generated documents | Assigned reviewers, authorised staff, database, downloaded documents and print queues | Review after verification and appeals, reconcile exports and returned copies |
| Show progress · tutor | Learner, attachment bytes, name, hash, caption, author and event | Local scanner, temporary storage, application, database, authorised participants and downloads | Apply approved closure and age window with holds, verify disposal of originals, metadata, temporary and downloaded copies |
| Operate and recover · IT | Account holders and operators, identifiers, security events, change history, IP or device logs if enabled, backups | Restricted support staff, host, monitoring suppliers and backup store to confirm | Minimise logging, set distinct log and backup expiry, rerun removal and hold checks after a restore |
| Evaluate usability · facilitator | Volunteers, task counts, prompted and blocked totals, agreed non-identifying themes | In-memory tally, optional private aggregate report, approved College review group | Clear immediately after transfer, suppress distinctive combinations, review at sprint close and dispose on agreed date |

Production devices and browsers may also create caches, history, previews, crash reports, downloaded work and offline drafts. These require their own disposal checks. GitHub and CI accept synthetic fixtures and aggregate test metrics only. Do not place a completed private assessment or approval record here.

**Required private addendum per row** — accountable role, policy reference, lawful basis, data location, supplier and subprocessor list, countries, transfer mechanism and assessment where needed, access review date, retention interval, trigger, hold authority, deletion method, evidence reference and next review date. Record any new purpose before enabling it.

[ICO documentation guidance](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/accountability-and-governance/guide-to-accountability-and-governance/documentation/) · [Evidence protection](evidence.md) · [Retention procedure](retention.md) · [Organisation and oversight](organisation.md)
