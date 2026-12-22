from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from mvp.api import create_app, Feedback
from mvp.organisation import CourseCoordinator


def test_independent_moderation_and_stale_record(tmp_path):
    url=f"sqlite:///{tmp_path/'moderation.db'}"
    client=TestClient(create_app(db_url=url,demo_mode=True))
    engine=create_engine(url)
    with Session(engine) as db:
        db.add(CourseCoordinator(course_id="computing",academic_year="2026/27",staff_id="tutor-2"))
        db.commit()
    author={"X-Demo-User":"tutor-1"}
    reviewer={"X-Demo-User":"tutor-2"}
    payload={"feedback_id":1,"expected_version":1,"kind":"double_marking","verifier_id":"tutor-2","sampling_reason":"Representative sample","original_mark":60,"maximum_mark":100}
    assert client.post("/api/moderation",json={**payload,"verifier_id":"tutor-1"},headers=author).status_code==422
    response=client.post("/api/moderation",json=payload,headers=author)
    assert response.status_code==201,response.text
    key=response.json()["id"]
    assert client.post("/api/moderation",json=payload,headers=author).status_code==409
    assert client.get("/api/moderation",headers={"X-Demo-User":"learner-1"}).status_code==403
    decision={"decision":"agreed","note":"Independent checking completed.","second_mark":61}
    assert client.post(f"/api/moderation/{key}/decision",json=decision,headers=author).status_code==404
    assert client.post(f"/api/moderation/{key}/decision",json={**decision,"second_mark":101},headers=reviewer).status_code==422
    assert client.post(f"/api/moderation/{key}/decision",json=decision,headers=reviewer).json()["second_mark"]==61
    assert client.post(f"/api/moderation/{key}/decision",json=decision,headers=reviewer).status_code==409
    with Session(engine) as db:
        db.get(Feedback,1).version+=1
        db.commit()
    assert client.get("/api/moderation",headers=author).json()["reviews"][0]["stale"]
    assert client.post(f"/api/documents/moderation/{key}/double_marking",headers=author).status_code==409
