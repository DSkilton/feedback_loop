import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from fastapi.testclient import TestClient

from mvp.api import create_app
from mvp.evidence import ClamAV, EvidenceProtection
from mvp.tests.helpers import versioned_status_post

ENDPOINT = "/api/threads/1/evidence"
CONTENT = b"Boundary value test results"
CLEAN = b"stream: OK\x00"
FLAGGED = b"stream: Test-Signature FOUND\x00"


def scanner_reply(monkeypatch, *chunks):
    stream = Mock()
    stream.recv.side_effect = [*chunks, b""]
    monkeypatch.setattr(ClamAV, "_connect", lambda self: nullcontext(stream))
    return stream


@pytest.fixture
def protected(tmp_path, monkeypatch):
    key = tmp_path / "attachment.key"
    key.write_bytes(AESGCM.generate_key(bit_length=256))
    monkeypatch.setenv("FEEDBACK_LOOP_EVIDENCE_KEY_FILE", str(key))
    monkeypatch.setenv("FEEDBACK_LOOP_CLAMD_SOCKET", str(tmp_path / "test.sock"))
    db = tmp_path / "protected.db"
    with TestClient(create_app(db_url=f"sqlite:///{db}", demo_mode=True)) as client:
        client.headers["X-Demo-User"] = "learner-1"
        assert versioned_status_post(client, "/api/threads/1/status", json={"status": "IN_PROGRESS"}).is_success
        yield client, db


def upload(client):
    return client.post(ENDPOINT, files={"file": ("report.txt", CONTENT, "text/plain")})


def test_invalid_protection_never_falls_back_to_demo(tmp_path, monkeypatch):
    monkeypatch.delenv("FEEDBACK_LOOP_EVIDENCE_KEY_FILE", raising=False)
    monkeypatch.delenv("FEEDBACK_LOOP_CLAMD_SOCKET", raising=False)
    with pytest.raises(HTTPException) as caught:
        EvidenceProtection.from_environment(False).scan(CONTENT)
    assert caught.value.status_code == 503
    key = tmp_path / "bad.key"
    key.write_bytes(b"short")
    monkeypatch.setenv("FEEDBACK_LOOP_EVIDENCE_KEY_FILE", str(key))
    with pytest.raises(ValueError, match="both"):
        EvidenceProtection.from_environment(True)
    monkeypatch.setenv("FEEDBACK_LOOP_CLAMD_SOCKET", str(tmp_path / "test.sock"))
    with pytest.raises(ValueError, match="32 raw"):
        EvidenceProtection.from_environment(True)


def test_scans_before_storage_and_delivery(protected, monkeypatch):
    client, db = protected
    stream = scanner_reply(monkeypatch, b"stream: O", b"K\x00")
    uploaded = upload(client)
    assert uploaded.status_code == 201
    stream.sendall.assert_called_once_with(b"zINSTREAM\x00" + len(CONTENT).to_bytes(4, "big") + CONTENT + bytes(4))
    with sqlite3.connect(db) as conn:
        stored = conn.execute("SELECT data FROM mvp_evidence").fetchone()[0]
        assert CONTENT not in stored
        assert not conn.execute("SELECT 1 FROM mvp_events WHERE description LIKE '%report.txt%'").fetchall()
    url = f"{ENDPOINT}/{uploaded.json()['id']}"
    stream = scanner_reply(monkeypatch, CLEAN)
    assert client.get(url, headers={"X-Demo-User": "learner-2"}).status_code == 404
    stream.sendall.assert_not_called()
    response = client.get(url, headers={"X-Demo-User": "tutor-1"})
    assert response.content == CONTENT and response.headers["cache-control"] == "no-store"
    stream.sendall.assert_called_once()
    scanner_reply(monkeypatch, FLAGGED)
    blocked = client.get(url)
    assert blocked.status_code == 422 and CONTENT not in blocked.content
    scanner_reply(monkeypatch, TimeoutError())
    assert client.get(url).status_code == 503


@pytest.mark.parametrize("reply, code", [
    (FLAGGED, 422), (TimeoutError(), 503), (b"stream: OK", 503),
    (CLEAN + b"unexpected", 503), (b"stream: limit exceeded ERROR\x00", 503), (b"x" * 4097, 503),
])
def test_unclean_or_inconclusive_scan_never_persists(protected, monkeypatch, reply, code):
    client, db = protected
    scanner_reply(monkeypatch, reply)
    response = upload(client)
    assert response.status_code == code and b"Test-Signature" not in response.content
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM mvp_evidence").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM mvp_events WHERE description LIKE 'Attached evidence%'").fetchone() == (0,)


def test_changed_metadata_and_payload_are_never_served(protected, monkeypatch):
    client, db = protected
    scanner_reply(monkeypatch, CLEAN)
    assert upload(client).status_code == 201
    stream = scanner_reply(monkeypatch, CLEAN)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mvp_evidence SET caption='altered'")
    assert client.get(ENDPOINT + "/1").status_code == 409
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE mvp_evidence SET caption='', data=?", (CONTENT,))
    assert client.get(ENDPOINT + "/1").status_code == 409
    stream.sendall.assert_not_called()


def test_rechecks_status_after_scan(protected, monkeypatch):
    client, db = protected

    def change_status(self, data):
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE mvp_feedback SET status='CLOSED', version=version+1 WHERE id=1")

    monkeypatch.setattr(ClamAV, "scan", change_status)
    assert upload(client).status_code == 409
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM mvp_evidence").fetchone() == (0,)


def test_parallel_uploads_cannot_exceed_limit(protected, monkeypatch):
    client, db = protected
    monkeypatch.setattr(ClamAV, "scan", lambda self, data: None)
    for _ in range(4):
        assert upload(client).status_code == 201
    pending = Barrier(2, timeout=10)
    monkeypatch.setattr(ClamAV, "scan", lambda self, data: pending.wait())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(upload, [client, client]))
    assert sorted(r.status_code for r in results) == [201, 409]
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM mvp_evidence").fetchone() == (5,)


def test_revoked_tutor_cannot_receive_an_inflight_download(protected, monkeypatch):
    client, db = protected
    scanner_reply(monkeypatch, CLEAN)
    assert upload(client).status_code == 201

    def revoke(self, data):
        with sqlite3.connect(db) as conn:
            conn.execute("DELETE FROM mvp_enrolments WHERE user_id='tutor-1'")

    monkeypatch.setattr(ClamAV, "scan", revoke)
    response = client.get(ENDPOINT + "/1", headers={"X-Demo-User": "tutor-1"})
    assert response.status_code == 404 and CONTENT not in response.content
