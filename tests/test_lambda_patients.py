from dashboard.data_store import DEFAULT_STORE_PATH, _table, TABLE_PATIENTS, TABLE_USERS, get_patients
from dashboard.lambda_patients import handler
from dashboard.web_session import get_session
from tests.lambda_test_helpers import login_as, make_event, response_body


def _login_as_doctor(patient_ids=None):
    return login_as({
        "username": "doc1", "role": "doctor", "name": "의사",
        "patient_id": None, "patient_ids": patient_ids or [],
    })


def test_list_patients_returns_all():
    from dashboard.data_store import add_patient
    add_patient(DEFAULT_STORE_PATH, "김민수", 40, "무릎 통증", "무릎")

    event = make_event("GET /api/patients")
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    body = response_body(resp)
    assert len(body) == 1
    assert body[0]["name"] == "김민수"


def test_register_patient_creates_patient_with_matching_id_and_registration_number():
    session_id = _login_as_doctor()

    event = make_event(
        "POST /api/patients",
        body={"name": "김민수", "age": 40, "diagnosis": "좌측 어깨 회전근개 부분파열", "joint": "어깨"},
        session_id=session_id,
    )
    resp = handler(event, None)

    assert resp["statusCode"] == 201
    body = response_body(resp)
    assert body["name"] == "김민수"
    assert body["id"] == body["registration_number"]
    assert len(body["id"]) == 5

    patients = get_patients(DEFAULT_STORE_PATH)
    assert len(patients) == 1
    assert patients[0]["id"] == body["id"]


def test_register_patient_requires_name():
    session_id = _login_as_doctor()
    event = make_event("POST /api/patients", body={"age": 40}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 400


def test_register_patient_forbidden_for_non_doctor():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("POST /api/patients", body={"name": "김민수"}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_register_patient_forbidden_when_not_logged_in():
    event = make_event("POST /api/patients", body={"name": "김민수"})
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_register_patient_updates_session_patient_ids_immediately():
    session_id = _login_as_doctor()
    event = make_event("POST /api/patients", body={"name": "김민수", "age": 40}, session_id=session_id)
    resp = handler(event, None)
    new_id = response_body(resp)["id"]

    updated_user = get_session(session_id)
    assert new_id in updated_user["patient_ids"]


def test_get_patient_detail_returns_patient():
    from dashboard.data_store import add_patient
    patient = add_patient(DEFAULT_STORE_PATH, "김민수", 40, "무릎 통증")

    event = make_event("GET /api/patients/{patient_id}", path_params={"patient_id": patient["id"]})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp)["name"] == "김민수"


def test_get_patient_detail_returns_404_when_missing():
    event = make_event("GET /api/patients/{patient_id}", path_params={"patient_id": "99999"})
    resp = handler(event, None)
    assert resp["statusCode"] == 404


def test_hospital_lookup_returns_patient_info_when_found(monkeypatch):
    import dashboard.lambda_patients as lambda_patients_module
    monkeypatch.setattr(
        lambda_patients_module, "lookup_patient_by_unique_id",
        lambda uid: {"unique_id": uid, "name": "조하은", "age": 41, "diagnosis": "회전근개 파열", "joint": "어깨"},
    )
    session_id = _login_as_doctor()

    event = make_event(
        "GET /api/hospital-lookup/{unique_id}", path_params={"unique_id": "13905"}, session_id=session_id,
    )
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp)["name"] == "조하은"


def test_hospital_lookup_returns_404_when_not_found(monkeypatch):
    import dashboard.lambda_patients as lambda_patients_module
    monkeypatch.setattr(lambda_patients_module, "lookup_patient_by_unique_id", lambda uid: None)
    session_id = _login_as_doctor()

    event = make_event(
        "GET /api/hospital-lookup/{unique_id}", path_params={"unique_id": "99999"}, session_id=session_id,
    )
    resp = handler(event, None)
    assert resp["statusCode"] == 404


def test_hospital_lookup_returns_503_when_backend_fails(monkeypatch):
    import dashboard.lambda_patients as lambda_patients_module

    def _boom(uid):
        raise RuntimeError("s3vectors down")

    monkeypatch.setattr(lambda_patients_module, "lookup_patient_by_unique_id", _boom)
    session_id = _login_as_doctor()

    event = make_event(
        "GET /api/hospital-lookup/{unique_id}", path_params={"unique_id": "13905"}, session_id=session_id,
    )
    resp = handler(event, None)
    assert resp["statusCode"] == 503


def test_hospital_lookup_forbidden_for_non_doctor():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event(
        "GET /api/hospital-lookup/{unique_id}", path_params={"unique_id": "13905"}, session_id=session_id,
    )
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_get_patient_clinical_returns_empty_dict_when_not_set():
    # add_patient()로 등록하지 않은(=clinical 필드 자체가 없는) 환자는 빈 dict를 반환한다.
    _table(TABLE_PATIENTS).put_item(Item={"id": "77777", "name": "김민수"})

    event = make_event("GET /api/patients/{patient_id}/clinical", path_params={"patient_id": "77777"})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {}


def test_register_patient_auto_fills_clinical_baseline():
    from dashboard.data_store import add_patient
    patient = add_patient(DEFAULT_STORE_PATH, "김민수", 40, "좌측 퇴행성 무릎 관절염", "무릎")

    event = make_event("GET /api/patients/{patient_id}/clinical", path_params={"patient_id": patient["id"]})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    body = response_body(resp)
    assert body["name"] == "좌측 퇴행성 무릎 관절염"
    assert body["age"] == 40
    assert body["motivation"] == ""
    assert body["exercisePrecaution"]  # 무릎 카테고리 baseline 텍스트가 채워져 있어야 함
    assert body["normal_flexion"] == 120
    assert body["normal_extension"] == 0
    assert body["next_visit_date"]  # 등록일+4주 기본값이 채워져 있어야 함 (주치의가 이후 수정 가능)
    assert body["bmi"] > 0  # 골격근량(kg) — 키/체중 기반 BMI로 역산된 값


def test_get_patient_clinical_returns_404_when_missing():
    event = make_event("GET /api/patients/{patient_id}/clinical", path_params={"patient_id": "99999"})
    resp = handler(event, None)
    assert resp["statusCode"] == 404


def test_post_patient_clinical_then_get_returns_saved_data():
    from dashboard.data_store import add_patient
    patient = add_patient(DEFAULT_STORE_PATH, "김민수", 40, "무릎 통증")

    payload = {"diagnosis": "좌측 어깨 회전근개 부분파열", "vas": 4}
    post_event = make_event(
        "POST /api/patients/{patient_id}/clinical",
        path_params={"patient_id": patient["id"]},
        body=payload,
    )
    post_resp = handler(post_event, None)
    assert post_resp["statusCode"] == 200
    assert response_body(post_resp) == {"ok": True}

    get_event = make_event("GET /api/patients/{patient_id}/clinical", path_params={"patient_id": patient["id"]})
    get_resp = handler(get_event, None)
    assert response_body(get_resp) == payload


def test_doctor_patients_summary_returns_assigned_patients():
    from dashboard.data_store import add_patient, assign_patient_to_doctor
    _table(TABLE_USERS).put_item(Item={"username": "doc1", "role": "doctor", "name": "의사", "patient_ids": []})
    patient = add_patient(DEFAULT_STORE_PATH, "김민수", 40, "무릎 통증")
    assign_patient_to_doctor(DEFAULT_STORE_PATH, "doc1", patient["id"])

    session_id = login_as({
        "username": "doc1", "role": "doctor", "name": "의사",
        "patient_id": None, "patient_ids": [patient["id"]],
    })
    event = make_event("GET /api/doctor/patients-summary", session_id=session_id)
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    body = response_body(resp)
    assert len(body) == 1
    assert body[0]["name"] == "김민수"


def test_doctor_patients_summary_forbidden_for_non_doctor():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("GET /api/doctor/patients-summary", session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_get_patient_chat_logs_returns_logs_in_chronological_order():
    from dashboard.data_store import append_chat_log

    append_chat_log(DEFAULT_STORE_PATH, {
        "patient_id": "p1", "channel": "web", "role": "bot",
        "message": "안녕하세요", "timestamp": "2026-08-05T09:00:00+00:00",
    })
    append_chat_log(DEFAULT_STORE_PATH, {
        "patient_id": "p1", "channel": "web", "role": "user",
        "message": "무릎이 아파요", "timestamp": "2026-08-06T09:00:00+00:00",
    })

    event = make_event("GET /api/patients/{patient_id}/chat-logs", path_params={"patient_id": "p1"})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    body = response_body(resp)
    assert len(body) == 2
    assert body[0]["message"] == "안녕하세요"
    assert body[1]["message"] == "무릎이 아파요"


def test_get_patient_chat_logs_returns_empty_list_when_none():
    event = make_event("GET /api/patients/{patient_id}/chat-logs", path_params={"patient_id": "p1"})
    resp = handler(event, None)
    assert resp["statusCode"] == 200
    assert response_body(resp) == []


def test_unknown_route_returns_404():
    event = make_event("GET /api/unknown")
    resp = handler(event, None)
    assert resp["statusCode"] == 404
