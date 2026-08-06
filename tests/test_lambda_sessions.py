from unittest.mock import patch

from dashboard.data_store import DEFAULT_STORE_PATH, append_session, save_patient_assignments
from dashboard.lambda_sessions import handler, build_stats_summary
from tests.lambda_test_helpers import make_event, response_body


def test_get_sessions_returns_newest_first():
    append_session(DEFAULT_STORE_PATH, {"session_id": "a", "exercise_key": "1", "ended_at": "2026-08-01T09:00:00"})
    append_session(DEFAULT_STORE_PATH, {"session_id": "b", "exercise_key": "1", "ended_at": "2026-08-02T09:00:00"})

    event = make_event("GET /api/sessions")
    resp = handler(event, None)

    ids = [s["session_id"] for s in response_body(resp)]
    assert ids == ["b", "a"]


def test_get_video_missing_session_returns_404():
    event = make_event("GET /api/video/{session_id}", path_params={"session_id": "does-not-exist"})
    resp = handler(event, None)
    assert resp["statusCode"] == 404


def test_get_video_redirects_to_presigned_url(monkeypatch):
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "a", "exercise_key": "1", "ended_at": "2026-08-01T09:00:00",
        "video_path": "sessions/web/a/exercise.webm",
    })

    import dashboard.lambda_sessions as lambda_sessions_module
    monkeypatch.setattr(
        lambda_sessions_module, "get_playback_url",
        lambda s3_key: f"https://s3.example.com/{s3_key}?signed=1",
    )

    event = make_event("GET /api/video/{session_id}", path_params={"session_id": "a"})
    resp = handler(event, None)

    assert resp["statusCode"] == 302
    assert resp["headers"]["Location"] == "https://s3.example.com/sessions/web/a/exercise.webm?signed=1"


def test_get_video_returns_404_when_no_video_path():
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "a", "exercise_key": "1", "ended_at": "2026-08-01T09:00:00", "video_path": None,
    })
    event = make_event("GET /api/video/{session_id}", path_params={"session_id": "a"})
    resp = handler(event, None)
    assert resp["statusCode"] == 404


def test_get_video_returns_404_when_presigned_url_fails(monkeypatch):
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "a", "exercise_key": "1", "ended_at": "2026-08-01T09:00:00",
        "video_path": "sessions/web/a/exercise.webm",
    })

    import dashboard.lambda_sessions as lambda_sessions_module

    def _boom(s3_key):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(lambda_sessions_module, "get_playback_url", _boom)

    event = make_event("GET /api/video/{session_id}", path_params={"session_id": "a"})
    resp = handler(event, None)
    assert resp["statusCode"] == 404


def test_get_patient_sessions_supports_date_filter():
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "a", "exercise_key": "1", "patient_id": "p1", "ended_at": "2026-08-01T09:00:00",
    })
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "b", "exercise_key": "1", "patient_id": "p1", "ended_at": "2026-08-02T09:00:00",
    })

    event = make_event(
        "GET /api/patients/{patient_id}/sessions", path_params={"patient_id": "p1"}, query={"date": "2026-08-02"},
    )
    resp = handler(event, None)

    ids = [s["session_id"] for s in response_body(resp)]
    assert ids == ["b"]


def test_patient_stats_includes_attendance_rate():
    save_patient_assignments(DEFAULT_STORE_PATH, "p1", [{"exercise_key": "1", "target_reps": 12}])
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "a", "exercise_key": "1", "patient_id": "p1",
        "ended_at": "2026-08-04T09:00:00", "target_reached": True,
    })
    append_session(DEFAULT_STORE_PATH, {
        "session_id": "b", "exercise_key": "1", "patient_id": "p1",
        "ended_at": "2026-08-03T09:00:00", "target_reached": False,
    })

    with patch("dashboard.lambda_sessions.date") as mock_date:
        mock_date.today.return_value = __import__("datetime").date(2026, 8, 5)
        mock_date.side_effect = lambda *a, **kw: __import__("datetime").date(*a, **kw)
        event = make_event("GET /api/patients/{patient_id}/stats", path_params={"patient_id": "p1"})
        resp = handler(event, None)

    body = response_body(resp)
    assert body["attendance"]["active_days"] == 2
    assert body["attendance"]["rate"] == round(2 / 7 * 100)
    assert "summary" in body


def test_build_stats_summary_high_achievement():
    text = build_stats_summary(active_days=6, total_days=7, achieve_rate=90)
    assert "최근 7일 출석률 86%" in text
    assert "목표 달성이 우수합니다" in text


def test_build_stats_summary_low_achievement():
    text = build_stats_summary(active_days=2, total_days=7, achieve_rate=30)
    assert "출석 독려가 필요합니다" in text


def test_unknown_route_returns_404():
    event = make_event("GET /api/unknown")
    resp = handler(event, None)
    assert resp["statusCode"] == 404
