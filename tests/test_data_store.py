import json
import os

from dashboard.data_store import (
    append_chat_log,
    append_session,
    clear_video_jobs,
    create_video_job,
    find_patient_by_registration,
    get_kakao_session,
    get_patient_assignments,
    get_patient_by_kakao_id,
    get_patient_chat_logs,
    get_video_jobs,
    link_kakao_user,
    load_store,
    save_assignments,
    save_kakao_session,
    update_video_job,
)


def test_load_store_missing_file_returns_defaults(tmp_path):
    path = str(tmp_path / "store.json")
    store = load_store(path)
    assert store == {
        "users": [], "patients": [], "assignments": [], "sessions": [], "chat_logs": [],
        "kakao_sessions": {}, "video_jobs": {},
    }


def test_load_store_corrupted_json_returns_defaults(tmp_path):
    path = str(tmp_path / "store.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{not valid json")
    store = load_store(path)
    assert store == {
        "users": [], "patients": [], "assignments": [], "sessions": [], "chat_logs": [],
        "kakao_sessions": {}, "video_jobs": {},
    }


def test_save_and_reload_assignments(tmp_path):
    path = str(tmp_path / "nested" / "store.json")
    # DynamoDB 마이그레이션(Phase 2) 이후 assignments 테이블의 파티션 키는 patient_id다 —
    # JSON 파일 시절엔 스키마가 없어 patient_id 없이도 저장 가능했지만, 실제 운영 코드
    # (save_patient_assignments)는 항상 patient_id를 채워서 쓰므로 테스트도 이에 맞춘다.
    assignments = [{"patient_id": "p1", "exercise_key": "1", "target_reps": 12}]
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


def test_save_assignments_persists_and_is_queryable(tmp_path):
    """DynamoDB 마이그레이션 이후 store.json 파일 자체는 더 이상 존재하지 않으므로,
    "파일이 유효한 JSON인지" 대신 "저장한 값을 다시 조회할 수 있는지"를 확인한다."""
    path = str(tmp_path / "store.json")
    save_assignments(path, [{"patient_id": "p1", "exercise_key": "1", "target_reps": 12}])

    assignments = get_patient_assignments(path, "p1")
    assert assignments[0]["exercise_key"] == "1"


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


def _seed_patient(store_path, **overrides):
    from dashboard.data_store import _table, TABLE_PATIENTS
    # kakao_user_id는 GSI 파티션 키라 DynamoDB에 NULL로 넣을 수 없다 — 기본값(연결 안 됨)은
    # 속성 자체를 생략하고, override로 실제 값이 주어질 때만 채운다.
    patient = {"id": "p1", "name": "홍은결", "registration_number": "4821"}
    patient.update(overrides)
    if patient.get("kakao_user_id") is None:
        patient.pop("kakao_user_id", None)
    _table(TABLE_PATIENTS).put_item(Item=patient)


def test_find_patient_by_registration_matches_name_and_number(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])
    _seed_patient(path)

    found = find_patient_by_registration(path, "홍은결", "4821")
    assert found["id"] == "p1"


def test_find_patient_by_registration_returns_none_when_number_wrong(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])
    _seed_patient(path)

    assert find_patient_by_registration(path, "홍은결", "9999") is None


def test_link_kakao_user_sets_id_and_is_findable(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])
    _seed_patient(path)

    link_kakao_user(path, "p1", "kakao-abc")

    found = get_patient_by_kakao_id(path, "kakao-abc")
    assert found["id"] == "p1"


def test_link_kakao_user_unlinks_previous_owner_of_same_kakao_id(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])
    from dashboard.data_store import _table, TABLE_PATIENTS
    _table(TABLE_PATIENTS).put_item(
        Item={"id": "p1", "name": "홍은결", "registration_number": "4821", "kakao_user_id": "kakao-abc"}
    )
    _table(TABLE_PATIENTS).put_item(
        Item={"id": "p2", "name": "박서준", "registration_number": "1936"}
    )

    link_kakao_user(path, "p2", "kakao-abc")

    found = get_patient_by_kakao_id(path, "kakao-abc")
    assert found["id"] == "p2"


def test_get_kakao_session_defaults_to_idle_state(tmp_path):
    path = str(tmp_path / "store.json")
    assert get_kakao_session(path, "kakao-abc") == {"state": "idle"}


def test_save_and_reload_kakao_session(tmp_path):
    path = str(tmp_path / "store.json")
    save_kakao_session(path, "kakao-abc", {"state": "survey_pre", "step": 1})

    assert get_kakao_session(path, "kakao-abc") == {"state": "survey_pre", "step": 1}


def test_create_video_job_returns_job_id_and_stores_pending_status(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])

    job_id = create_video_job(path, "kakao-abc", "1", 12)

    jobs = get_video_jobs(path, "kakao-abc")
    assert len(jobs) == 1
    assert jobs[0]["job_id"] == job_id
    assert jobs[0]["exercise_key"] == "1"
    assert jobs[0]["target_reps"] == 12
    assert jobs[0]["status"] == "pending"
    assert jobs[0]["pose_detected"] is None
    assert jobs[0]["final_value"] is None


def test_create_video_job_appends_multiple_jobs_for_same_user(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])

    create_video_job(path, "kakao-abc", "1", 12)
    create_video_job(path, "kakao-abc", "2", 10)

    jobs = get_video_jobs(path, "kakao-abc")
    assert len(jobs) == 2


def test_update_video_job_sets_fields_by_job_id(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])
    job_id = create_video_job(path, "kakao-abc", "1", 12)

    update_video_job(path, "kakao-abc", job_id, status="done", pose_detected=True, final_value=14)

    jobs = get_video_jobs(path, "kakao-abc")
    assert jobs[0]["status"] == "done"
    assert jobs[0]["pose_detected"] is True
    assert jobs[0]["final_value"] == 14


def test_get_video_jobs_returns_empty_list_for_unknown_user(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])

    assert get_video_jobs(path, "kakao-nobody") == []


def test_clear_video_jobs_removes_all_jobs_for_user(tmp_path):
    path = str(tmp_path / "store.json")
    save_assignments(path, [])
    create_video_job(path, "kakao-abc", "1", 12)

    clear_video_jobs(path, "kakao-abc")

    assert get_video_jobs(path, "kakao-abc") == []
