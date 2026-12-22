import io
import json

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from mvp.api import create_app
from mvp.documents import DocumentReceipt, render_template, sha


def template():
    doc = Document()
    doc.add_heading("Synthetic feedback form")
    run = doc.add_paragraph().add_run("{{learner}}")
    run.bold = True
    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    cell.text = "{{feedback}}"
    doc.sections[0].header.paragraphs[0].text = "{{assignment}}"
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


def test_preserves_template_structure_and_rejects_missing_fields():
    raw = template()
    result = Document(io.BytesIO(render_template(raw, {"learner":"Synthetic Learner", "feedback":"Teacher's note", "assignment":"Project"})))
    assert result.paragraphs[1].runs[0].bold
    assert result.paragraphs[1].text == "Synthetic Learner"
    assert result.tables[0].cell(0, 0).text == "Teacher's note"
    assert result.sections[0].header.paragraphs[0].text == "Project"
    with pytest.raises(ValueError):
        render_template(raw, {"learner":"Test"})


def test_document_scope_catalogue_and_receipts(tmp_path, monkeypatch):
    raw = template()
    path = tmp_path / "feedback.docx"
    path.write_bytes(raw)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"learner_feedback":{"file":path.name, "version":"1", "sha256":sha(raw), "required_fields":["learner","feedback","assignment"]}}))
    monkeypatch.setenv("FEEDBACK_LOOP_TEMPLATE_CATALOGUE", str(manifest))
    url = f"sqlite:///{tmp_path / 'docs.db'}"
    client = TestClient(create_app(db_url=url, demo_mode=True))
    for actor in ("learner-1","admin-1","tutor-2"):
        assert client.post("/api/documents/feedback/1", headers={"X-Demo-User":actor}).status_code == 404
    headers = {"X-Demo-User":"tutor-1"}
    one = client.post("/api/documents/feedback/1", headers=headers)
    two = client.post("/api/documents/feedback/1", headers=headers)
    assert one.status_code == 200, one.text
    assert one.headers["x-document-source-sha256"] == two.headers["x-document-source-sha256"]
    with Session(create_engine(url)) as db:
        assert len(db.scalars(select(DocumentReceipt)).all()) == 2
    path.write_bytes(b"invalid")
    assert client.post("/api/documents/feedback/1", headers=headers).status_code == 503
