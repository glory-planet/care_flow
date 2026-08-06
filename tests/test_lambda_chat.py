from dashboard.data_store import DEFAULT_STORE_PATH, _table, TABLE_PATIENTS, load_store, save_assignments
from dashboard.lambda_chat import handler
from tests.lambda_test_helpers import login_as, make_event, response_body


def _seed_patients(patients):
    for p in patients:
        item = dict(p)
        if item.get("kakao_user_id") is None:
            item.pop("kakao_user_id", None)
        _table(TABLE_PATIENTS).put_item(Item=item)


def test_patient_chat_returns_llm_reply_and_logs_conversation(monkeypatch):
    import dashboard.lambda_chat as lambda_chat_module
    monkeypatch.setattr(
        lambda_chat_module, "generate_reply",
        lambda system_prompt, message: "화이팅입니다! 오늘도 잘 하셨어요.",
    )

    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("POST /api/chat", body={"message": "오늘 스쿼트 힘들어요"}, session_id=session_id)
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"reply": "화이팅입니다! 오늘도 잘 하셨어요."}

    store = load_store(DEFAULT_STORE_PATH)
    assert len(store["chat_logs"]) == 2
    assert store["chat_logs"][0]["message"] == "오늘 스쿼트 힘들어요"
    assert store["chat_logs"][1]["message"] == "화이팅입니다! 오늘도 잘 하셨어요."


def test_patient_chat_forbidden_for_non_patient():
    session_id = login_as({"username": "doc1", "role": "doctor", "patient_ids": ["p1"]})
    event = make_event("POST /api/chat", body={"message": "hi"}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_patient_chat_forbidden_when_not_logged_in():
    event = make_event("POST /api/chat", body={"message": "hi"})
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_patient_chat_returns_400_when_message_missing():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("POST /api/chat", body={}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 400


def test_patient_chat_forbidden_when_patient_id_missing():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": None})
    event = make_event("POST /api/chat", body={"message": "hi"}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_patient_chat_returns_503_when_llm_fails(monkeypatch):
    import dashboard.lambda_chat as lambda_chat_module

    def _boom(*a, **kw):
        raise RuntimeError("bedrock down")

    monkeypatch.setattr(lambda_chat_module, "generate_reply", _boom)
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("POST /api/chat", body={"message": "hi"}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 503


def test_doctor_chat_with_patient_id_scopes_context(monkeypatch):
    save_assignments(DEFAULT_STORE_PATH, [])
    _seed_patients([{"id": "p1", "name": "홍은결", "diagnosis": "무릎 재활"}])

    captured = {}
    import dashboard.lambda_chat as lambda_chat_module

    def fake_generate_reply(system_prompt, message):
        captured["system_prompt"] = system_prompt
        return "이 환자는 최근 잘 하고 있습니다."

    monkeypatch.setattr(lambda_chat_module, "generate_reply", fake_generate_reply)

    session_id = login_as({"username": "doc1", "role": "doctor", "patient_ids": ["p1"]})
    event = make_event(
        "POST /api/doctor/chat", body={"message": "이 환자 어때요?", "patient_id": "p1"}, session_id=session_id,
    )
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"reply": "이 환자는 최근 잘 하고 있습니다."}
    assert "홍은결" in captured["system_prompt"]


def test_doctor_chat_rejects_patient_not_assigned_to_doctor():
    save_assignments(DEFAULT_STORE_PATH, [])
    _seed_patients([{"id": "p1", "name": "홍은결"}])

    session_id = login_as({"username": "doc1", "role": "doctor", "patient_ids": ["p1"]})
    event = make_event(
        "POST /api/doctor/chat", body={"message": "hi", "patient_id": "p999"}, session_id=session_id,
    )
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_doctor_chat_forbidden_for_non_doctor():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("POST /api/doctor/chat", body={"message": "hi"}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_doctor_chat_returns_400_when_message_missing():
    session_id = login_as({"username": "doc1", "role": "doctor", "patient_ids": ["p1"]})
    event = make_event("POST /api/doctor/chat", body={}, session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 400


def test_motivation_returns_llm_reply_for_patient(monkeypatch):
    import dashboard.lambda_chat as lambda_chat_module
    monkeypatch.setattr(
        lambda_chat_module, "generate_reply",
        lambda system_prompt, message: "오늘도 새싹이가 응원할게요!",
    )

    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("GET /api/motivation", session_id=session_id)
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"message": "오늘도 새싹이가 응원할게요!"}


def test_motivation_forbidden_for_non_patient():
    session_id = login_as({"username": "doc1", "role": "doctor", "patient_ids": ["p1"]})
    event = make_event("GET /api/motivation", session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_motivation_returns_503_when_llm_fails(monkeypatch):
    import dashboard.lambda_chat as lambda_chat_module

    def _boom(system_prompt, message):
        raise RuntimeError("bedrock down")

    monkeypatch.setattr(lambda_chat_module, "generate_reply", _boom)

    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event("GET /api/motivation", session_id=session_id)
    resp = handler(event, None)
    assert resp["statusCode"] == 503


def test_post_survey_saves_to_chat_logs():
    from dashboard.data_store import get_patient_chat_logs, DEFAULT_STORE_PATH

    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event(
        "POST /api/patients/{patient_id}/survey",
        path_params={"patient_id": "p1"},
        body={"phase": "post", "answers": {"discomfort": "3", "fatigue": "4", "memo": "없음"}},
        session_id=session_id,
    )
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"ok": True}

    logs = get_patient_chat_logs(DEFAULT_STORE_PATH, "p1")
    assert len(logs) == 1
    assert logs[0]["type"] == "survey"
    assert logs[0]["phase"] == "post"
    assert logs[0]["answers"] == {"discomfort": "3", "fatigue": "4", "memo": "없음"}


def test_post_survey_forbidden_for_other_patient():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "p1"})
    event = make_event(
        "POST /api/patients/{patient_id}/survey",
        path_params={"patient_id": "p2"},
        body={"phase": "post", "answers": {}},
        session_id=session_id,
    )
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_post_survey_forbidden_for_doctor():
    session_id = login_as({"username": "doc1", "role": "doctor", "patient_ids": ["p1"]})
    event = make_event(
        "POST /api/patients/{patient_id}/survey",
        path_params={"patient_id": "p1"},
        body={"phase": "post", "answers": {}},
        session_id=session_id,
    )
    resp = handler(event, None)
    assert resp["statusCode"] == 403


def test_unknown_route_returns_404():
    event = make_event("GET /api/unknown")
    resp = handler(event, None)
    assert resp["statusCode"] == 404
