# Template-driven Word documents

The local application never downloads or commits College templates. An administrator configures a private, read-only template catalogue with FEEDBACK_LOOP_TEMPLATE_CATALOGUE pointing to a JSON file outside the repository. Each supported document kind contains a relative .docx filename, an approved version, a SHA-256 digest, and required recorded fields. For example (synthetic names only):

```json
{"learner_feedback":{"file":"feedback.docx","version":"approved-1","sha256":"<actual SHA-256>","required_fields":["learner","assignment","feedback"]},"pre_release_iv":{"file":"iv.docx","version":"approved-1","sha256":"<actual SHA-256>","required_fields":["assignment","verifier","decision","review_note","revision"]}}
```

Use placeholders such as {{learner}}, {{assignment}} and {{feedback}} in a single Word run. The renderer preserves surrounding formatting, tables and headers/footers; split placeholders, missing fields, changed template hashes, macros, embedded objects and external relationships are rejected. A real approved template must be mapped and visually checked; arbitrary existing template cells are not inferred. No signatures or marks are invented. Blank optional fields must be intentionally omitted from the template. Every successful download creates a private receipt recording source/template/output SHA-256, actor, version and time.

The tutor can download a feedback sheet from their own feedback thread. An author or currently authorised IV can download an approved revision's IV form. The UI is disabled by data absence (requests fail closed without an approved catalogue). The remaining assessment and moderation forms use the same renderer once corresponding professional decisions have been captured. Synthetic test fixtures are generated in memory. Do not configure genuine student data before institutional approval.
