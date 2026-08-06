import time

from dashboard.web_session import create_session, get_session, update_session, delete_session


def test_create_and_get_session_roundtrip():
    session_id = create_session({"username": "doctor1", "role": "doctor"})
    assert session_id

    user = get_session(session_id)
    assert user == {"username": "doctor1", "role": "doctor"}


def test_get_session_returns_none_for_unknown_id():
    assert get_session("does-not-exist") is None


def test_get_session_returns_none_for_empty_id():
    assert get_session(None) is None
    assert get_session("") is None


def test_get_session_returns_none_when_expired(monkeypatch):
    session_id = create_session({"username": "patient1"})

    # 만료 시각을 지난 것처럼 보이게 시간을 앞당긴다.
    import dashboard.web_session as web_session_module
    real_time = time.time
    monkeypatch.setattr(web_session_module.time, "time", lambda: real_time() + 999999)

    assert get_session(session_id) is None


def test_update_session_replaces_user_data():
    session_id = create_session({"username": "doctor1", "patient_ids": []})
    update_session(session_id, {"username": "doctor1", "patient_ids": ["52445"]})

    user = get_session(session_id)
    assert user["patient_ids"] == ["52445"]


def test_delete_session_removes_it():
    session_id = create_session({"username": "doctor1"})
    delete_session(session_id)

    assert get_session(session_id) is None


def test_delete_session_ignores_none():
    delete_session(None)  # should not raise
