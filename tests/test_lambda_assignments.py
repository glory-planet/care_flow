from datetime import datetime

from dashboard.data_store import DEFAULT_STORE_PATH, append_session, save_patient_assignments
from dashboard.lambda_assignments import handler
from tests.lambda_test_helpers import make_event, response_body


def test_get_assignments_returns_assignments_with_completed_flag():
    save_patient_assignments(DEFAULT_STORE_PATH, "p1", [{"exercise_key": "1", "target_reps": 12}])
    today = datetime.now().strftime("%Y-%m-%dT00:00:00")
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "a", "exercise_key": "1", "patient_id": "p1",
        "ended_at": today, "target_reached": True,
    })

    event = make_event("GET /api/patients/{patient_id}/assignments", path_params={"patient_id": "p1"})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    body = response_body(resp)
    assert body == [{"exercise_key": "1", "target_reps": 12, "patient_id": "p1", "completed": True}]


def test_get_assignments_returns_empty_list_when_none_assigned():
    event = make_event("GET /api/patients/{patient_id}/assignments", path_params={"patient_id": "no-such-patient"})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == []


def test_post_assignments_saves_and_replaces():
    event = make_event(
        "POST /api/patients/{patient_id}/assignments",
        path_params={"patient_id": "p1"},
        body={"assignments": [{"exercise_key": "1", "target_reps": 10}]},
    )
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"ok": True}

    from dashboard.data_store import get_patient_assignments
    assignments = get_patient_assignments(DEFAULT_STORE_PATH, "p1")
    assert assignments[0]["exercise_key"] == "1"


def test_unknown_route_returns_404():
    event = make_event("DELETE /api/patients/{patient_id}/assignments", path_params={"patient_id": "p1"})
    resp = handler(event, None)
    assert resp["statusCode"] == 404
