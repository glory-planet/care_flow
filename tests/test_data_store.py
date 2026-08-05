import json
import os

from dashboard.data_store import append_session, load_store, save_assignments


def test_load_store_missing_file_returns_defaults(tmp_path):
    path = str(tmp_path / "store.json")
    store = load_store(path)
    assert store == {"patients": [], "assignments": [], "sessions": []}


def test_load_store_corrupted_json_returns_defaults(tmp_path):
    path = str(tmp_path / "store.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{not valid json")
    store = load_store(path)
    assert store == {"patients": [], "assignments": [], "sessions": []}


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
