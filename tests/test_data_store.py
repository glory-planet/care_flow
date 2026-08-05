import json
import os

from dashboard.data_store import (
    append_chat_log,
    append_session,
    get_patient_chat_logs,
    load_store,
    save_assignments,
)


def test_load_store_missing_file_returns_defaults(tmp_path):
    path = str(tmp_path / "store.json")
    store = load_store(path)
    assert store == {"patients": [], "assignments": [], "sessions": [], "chat_logs": []}


def test_load_store_corrupted_json_returns_defaults(tmp_path):
    path = str(tmp_path / "store.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{not valid json")
    store = load_store(path)
    assert store == {"patients": [], "assignments": [], "sessions": [], "chat_logs": []}


def test_save_and_reload_assignments(tmp_path):
    path = str(tmp_path / "nested" / "store.json")
    assignments = [{"exercise_key": "1", "target_reps": 12}]
    save_assignments(path, assignments)

    store = load_store(path)
    assert store["assignments"] == assignments
    assert store["sessions"] == []


def test_append_session_preserves_existing_sessions(tmp_path):
    path = str(tmp_path / "store.json")
    append_session(path, {"session_id": "a", "exercise_key": "1"})
    append_session(path, {"session_id": "b", "exercise_key": "5"})

    store = load_store(path)
    assert [s["session_id"] for s in store["sessions"]] == ["a", "b"]


def test_saved_file_is_valid_json_on_disk(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [{"exercise_key": "1", "target_reps": 12}])

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    assert raw["assignments"][0]["exercise_key"] == "1"


def test_append_chat_log_and_filter_by_patient(tmp_path):
    path = str(tmp_path / "store.json")
    append_chat_log(path, {
        "patient_id": "p1", "channel": "web", "role": "user",
        "message": "안녕", "timestamp": "2026-08-05T09:00:00",
    })
    append_chat_log(path, {
        "patient_id": "p1", "channel": "web", "role": "bot",
        "message": "안녕하세요!", "timestamp": "2026-08-05T09:00:05",
    })
    append_chat_log(path, {
        "patient_id": "p2", "channel": "web", "role": "user",
        "message": "다른 환자", "timestamp": "2026-08-05T09:01:00",
    })

    logs = get_patient_chat_logs(path, "p1")
    assert [l["message"] for l in logs] == ["안녕", "안녕하세요!"]


def test_get_patient_chat_logs_respects_limit(tmp_path):
    path = str(tmp_path / "store.json")
    for i in range(5):
        append_chat_log(path, {
            "patient_id": "p1", "channel": "web", "role": "user",
            "message": f"msg{i}", "timestamp": f"2026-08-05T09:0{i}:00",
        })

    logs = get_patient_chat_logs(path, "p1", limit=2)
    assert [l["message"] for l in logs] == ["msg3", "msg4"]


def test_get_patient_chat_logs_limit_zero_returns_empty_list(tmp_path):
    path = str(tmp_path / "store.json")
    append_chat_log(path, {
        "patient_id": "p1", "channel": "web", "role": "user",
        "message": "hello", "timestamp": "2026-08-05T09:00:00",
    })

    logs = get_patient_chat_logs(path, "p1", limit=0)
    assert logs == []
