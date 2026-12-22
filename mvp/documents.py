from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from fastapi import Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, Session, mapped_column

from .base import Base
from .verification import AssignmentRevision, Verification, VerificationEvent, VerificationPolicy

TOKEN = re.compile(r"\{\{([a-z_]+)\}\}")
MAX_TEMPLATE = 5 * 1024 * 1024
MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class DocumentReceipt(Base):
    __tablename__ = "mvp_document_receipts"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("mvp_users.id"))
    kind: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(80))
    template_version: Mapped[str] = mapped_column(String(80))
    template_digest: Mapped[str] = mapped_column(String(64))
    source_digest: Mapped[str] = mapped_column(String(64))
    output_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def paragraphs(container):
    yield from container.paragraphs
    for table in container.tables:
        seen = set()
        for row in table.rows:
            for cell in row.cells:
                if cell._tc in seen:
                    continue
                seen.add(cell._tc)
                yield from paragraphs(cell)


def render_template(raw, fields):
    if len(raw) > MAX_TEMPLATE:
        raise ValueError("Template is too large.")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 500 or sum(x.file_size for x in entries) > 40 * 1024 * 1024:
            raise ValueError("Invalid template expansion.")
        if any("vbaproject" in x.filename.lower() or "/embeddings/" in x.filename.lower() for x in entries):
            raise ValueError("Macros and embedded objects are not permitted.")
    doc = Document(io.BytesIO(raw))
    for part in doc.part.package.parts:
        if any(rel.is_external for rel in part.rels.values()):
            raise ValueError("External template relationships are not permitted.")
    containers = [doc]
    seen = set()
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer,
                     section.even_page_header, section.even_page_footer):
            if part.part not in seen:
                containers.append(part)
                seen.add(part.part)
    used = set()
    for container in containers:
        for paragraph in paragraphs(container):
            expected = TOKEN.findall(paragraph.text)
            found = []
            for run in paragraph.runs:
                for token in TOKEN.findall(run.text):
                    if token not in fields or fields[token] is None:
                        raise ValueError("Required document field unavailable: " + token)
                    found.append(token)
                if TOKEN.search(run.text):
                    run.text = TOKEN.sub(lambda match: str(fields[match.group(1)]), run.text)
            if sorted(found) != sorted(expected):
                raise ValueError("Template placeholders must occupy complete Word runs.")
            used.update(found)
    if not used:
        raise ValueError("Template contains no approved placeholders.")
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


class TemplateCatalogue:
    def __init__(self, manifest=None):
        self.manifest = Path(manifest) if manifest else None

    def load(self, kind):
        if not self.manifest:
            raise HTTPException(503, "No approved Word template catalogue configured.")
        try:
            config = json.loads(self.manifest.read_text(encoding="utf-8"))
            entry = config[kind]
            root = self.manifest.resolve().parent
            path = (root / entry["file"]).resolve()
            if root not in path.parents or path.suffix.lower() != ".docx":
                raise ValueError("Invalid template file.")
            with path.open("rb") as stream:
                raw = stream.read(MAX_TEMPLATE + 1)
            if len(raw) > MAX_TEMPLATE or sha(raw) != entry["sha256"] or not entry["version"]:
                raise ValueError("Template version/hash mismatch.")
            required = entry.get("required_fields", [])
            if not isinstance(required, list) or not required or not all(isinstance(k, str) for k in required):
                raise ValueError("Template required fields must be specified.")
            return raw, entry["version"], required
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(503, "Approved template unavailable or invalid.") from exc


def generate_document(db, catalogue, person, kind, subject, fields):
    raw, version, required = catalogue.load(kind)
    missing = [key for key in required if fields.get(key) is None or str(fields.get(key)).strip() == ""]
    if missing:
        raise HTTPException(422, "Required recorded fields missing: " + ", ".join(missing))
    try:
        output = render_template(raw, fields)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        raise HTTPException(422, "Approved template cannot be rendered: " + str(exc)) from exc
    source_digest = sha(json.dumps(fields, sort_keys=True, default=str).encode())
    receipt = DocumentReceipt(actor_id=person.id, kind=kind, subject=str(subject), template_version=version,
        template_digest=sha(raw), source_digest=source_digest, output_digest=sha(output))
    db.add(receipt)
    db.commit()
    return Response(output, media_type=MEDIA_TYPE, headers={"Content-Disposition": f'attachment; filename="{kind}-{subject}.docx"',
        "Cache-Control":"no-store", "X-Document-Receipt":str(receipt.id), "X-Document-Source-SHA256":source_digest})


def register_document_routes(app, database, actor, User, Course, Cohort, Enrollment, Assignment, Feedback):
    catalogue = TemplateCatalogue(os.getenv("FEEDBACK_LOOP_TEMPLATE_CATALOGUE"))
    policy = VerificationPolicy(User, Cohort, Enrollment)

    @app.post("/api/documents/feedback/{fid}")
    def feedback_sheet(fid: int, person=Depends(actor), db: Session = Depends(database)):
        row = db.get(Feedback, fid)
        if not row or person.role != "tutor" or row.tutor_id != person.id or not policy.member(db, person.id, row.cohort_id, "tutor"):
            raise HTTPException(404, "Feedback not found.")
        cohort = db.get(Cohort, row.cohort_id)
        assignment = db.get(Assignment, row.assignment_id)
        fields = {"course":db.get(Course, cohort.course_id).title, "cohort":cohort.name, "academic_year":cohort.academic_year,
            "module":assignment.module, "assignment":assignment.title, "learner":db.get(User, row.learner_id).name,
            "tutor":person.name, "feedback":row.feedback_text, "next_step":row.next_step, "criterion":row.criterion,
            "judgement":row.judgement, "recorded_date":row.created_at.date().isoformat(), "revision":row.version}
        return generate_document(db, catalogue, person, "learner_feedback", fid, fields)

    @app.post("/api/documents/verification/{key}")
    def verification_form(key: str, person=Depends(actor), db: Session = Depends(database)):
        row = db.get(Verification, key)
        if not row or not (policy.author(db, row, person) or policy.verifier(db, row, person)):
            raise HTTPException(404, "Assignment not found.")
        if row.status not in ("approved", "released") or row.approved_revision != row.revision:
            raise HTTPException(409, "Current revision is not approved.")
        if row.status != "released" and row.verifier_id not in policy.candidates(db, row):
            raise HTTPException(409, "Current approval is no longer valid.")
        from sqlalchemy import select
        event = db.scalar(select(VerificationEvent).where(VerificationEvent.verification_id == row.id, VerificationEvent.revision == row.revision,
            VerificationEvent.action == "approved").order_by(VerificationEvent.id.desc()).limit(1))
        if not event:
            raise HTTPException(409, "Recorded approval unavailable.")
        revision = db.get(AssignmentRevision, (row.id, row.revision))
        cohort = db.get(Cohort, row.cohort_id)
        fields = {"course":db.get(Course, cohort.course_id).title, "cohort":cohort.name, "academic_year":cohort.academic_year,
            "module":revision.module, "assignment":revision.title, "brief":revision.brief, "revision":row.revision,
            "tutor":db.get(User, row.author_id).name, "verifier":db.get(User, event.actor_id).name,
            "decision":event.action, "review_note":event.note, "recorded_date":event.created_at.date().isoformat()}
        return generate_document(db, catalogue, person, "pre_release_iv", row.id, fields)
