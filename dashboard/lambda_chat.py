"""AI 챗봇(Bedrock) Lambda 핸들러 (Phase 6, 2026-08-06).

라우트:
  POST /api/chat                        (환자용 컴패니언 챗봇)
  POST /api/doctor/chat                 (주치의용 어시스턴트)
  GET  /api/motivation                  (환자용 오늘의 한마디)
  POST /api/patients/{patient_id}/survey (환자용 운동 후 문진 — 카카오톡과 동일 저장 형태)
"""

from datetime import date, datetime, timedelta

from dashboard.data_store import DEFAULT_STORE_PATH, append_chat_log, get_patient_sessions, load_store
from dashboard.exercise_library import EXERCISE_NAMES
from dashboard.lambda_utils import json_response, parse_event, require_login
from dashboard.llm_client import generate_reply

STORE_PATH = DEFAULT_STORE_PATH

PATIENT_CHAT_SYSTEM_PROMPT = (
    "당신은 재활 운동 앱 'Care Flow'의 컴패니언 캐릭터 '새싹이'입니다. "
    "환자를 따뜻하고 다정하게 격려하는 말투로 짧게 대답하세요. "
    "의학적 진단이나 처방은 하지 말고, 통증을 호소하면 주치의에게 전달하겠다고 안내하세요."
)

DOCTOR_CHAT_SYSTEM_PROMPT = (
    "당신은 재활 운동 앱 'Care Flow'의 주치의용 AI 어시스턴트입니다. "
    "아래 제공된 환자 데이터만 근거로 간결하고 사실 기반으로 답변하세요. "
    "데이터에 없는 내용은 추측하지 말고 모른다고 답하세요."
)

MOTIVATION_SYSTEM_PROMPT = (
    "당신은 재활 운동 앱 'Care Flow'의 컴패니언 캐릭터 '새싹이'입니다. "
    "환자가 오늘 운동을 시작하기 전에 볼, 짧고 따뜻한 응원 메시지를 한국어로 "
    "딱 한 문장만 만들어 주세요. 이모지는 넣지 마세요(화면에서 별도 아이콘으로 표시됩니다). "
    "30자 내외, 설명이나 따옴표 없이 메시지 문장만 출력하세요."
)


def _require_message(data):
    return data.get("message", "").strip()


def _build_patient_chat_context(patient_id):
    sessions = get_patient_sessions(STORE_PATH, patient_id)
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    recent = [s for s in sessions if s.get("ended_at", "") >= cutoff]
    if not recent:
        return "최근 30일 운동 기록: 없음"
    lines = [
        f"- {s.get('ended_at', '')[:10]} "
        f"{EXERCISE_NAMES.get(s.get('exercise_key', ''), s.get('exercise_key', ''))} "
        f"{'목표 달성' if s.get('target_reached') else '목표 미달성'}"
        for s in recent
    ]
    return "최근 30일 운동 기록:\n" + "\n".join(lines)


def _patient_chat(parsed):
    forbidden = require_login(parsed, role="patient")
    if forbidden:
        return forbidden
    user = parsed["user"]
    if not user.get("patient_id"):
        return json_response(403, {"error": "forbidden"})

    message = _require_message(parsed["body"])
    if not message:
        return json_response(400, {"error": "message is required"})

    patient_id = user["patient_id"]
    context = _build_patient_chat_context(patient_id)
    try:
        reply = generate_reply(f"{PATIENT_CHAT_SYSTEM_PROMPT}\n\n{context}", message)
    except Exception:
        return json_response(503, {"error": "llm_unavailable"})

    append_chat_log(STORE_PATH, {
        "patient_id": patient_id, "channel": "web", "role": "user",
        "message": message, "timestamp": datetime.now().isoformat(),
    })
    append_chat_log(STORE_PATH, {
        "patient_id": patient_id, "channel": "web", "role": "bot",
        "message": reply, "timestamp": datetime.now().isoformat(),
    })

    return json_response(200, {"reply": reply})


def _summarize_patient_for_doctor_chat(store, patient_id, week_start, today):
    patient = next((p for p in store["patients"] if p["id"] == patient_id), None)
    if patient is None:
        return None
    sessions_all = [s for s in store["sessions"] if s.get("patient_id") == patient_id]
    recent = [s for s in sessions_all if s.get("ended_at", "")[:10] >= week_start.isoformat()]
    reached = sum(1 for s in recent if s.get("target_reached"))
    return (
        f"- {patient['name']} (id={patient_id}, {patient.get('diagnosis', '')}): "
        f"최근 7일 세션 {len(recent)}건, 목표 달성 {reached}건"
    )


def _build_doctor_chat_context(patient_ids, target_patient_id):
    store = load_store(STORE_PATH)
    today = date.today()
    week_start = today - timedelta(days=6)

    if target_patient_id:
        line = _summarize_patient_for_doctor_chat(store, target_patient_id, week_start, today)
        if line is None:
            return None
        return f"환자 정보:\n{line}"

    lines = [
        _summarize_patient_for_doctor_chat(store, pid, week_start, today)
        for pid in patient_ids
    ]
    lines = [l for l in lines if l is not None]
    return "담당 환자 전체 요약:\n" + ("\n".join(lines) if lines else "담당 환자 없음")


def _doctor_chat(parsed):
    forbidden = require_login(parsed, role="doctor")
    if forbidden:
        return forbidden
    user = parsed["user"]

    body = parsed["body"]
    message = _require_message(body)
    target_patient_id = body.get("patient_id")
    if not message:
        return json_response(400, {"error": "message is required"})

    patient_ids = user.get("patient_ids") or []
    if target_patient_id and target_patient_id not in patient_ids:
        return json_response(403, {"error": "forbidden"})

    context = _build_doctor_chat_context(patient_ids, target_patient_id)
    if context is None:
        return json_response(404, {"error": "patient not found"})

    try:
        reply = generate_reply(f"{DOCTOR_CHAT_SYSTEM_PROMPT}\n\n{context}", message)
    except Exception:
        return json_response(503, {"error": "llm_unavailable"})

    return json_response(200, {"reply": reply})


def _motivation(parsed):
    forbidden = require_login(parsed, role="patient")
    if forbidden:
        return forbidden

    try:
        reply = generate_reply(MOTIVATION_SYSTEM_PROMPT, "오늘의 응원 메시지를 만들어줘")
    except Exception:
        return json_response(503, {"error": "llm_unavailable"})

    return json_response(200, {"message": reply.strip()})


def _post_survey(parsed):
    forbidden = require_login(parsed, role="patient")
    if forbidden:
        return forbidden

    patient_id = parsed["path_params"].get("patient_id")
    user = parsed["user"]
    if user.get("patient_id") != patient_id:
        return json_response(403, {"error": "forbidden"})

    body = parsed["body"]
    phase = body.get("phase") or "post"
    answers = body.get("answers") or {}

    append_chat_log(STORE_PATH, {
        "patient_id": patient_id, "channel": "web", "role": "user",
        "type": "survey", "phase": phase, "answers": answers,
        "timestamp": datetime.now().isoformat(),
    })

    return json_response(200, {"ok": True})


def handler(event, context):
    parsed = parse_event(event)
    route_key = event.get("routeKey", "")

    if route_key == "POST /api/chat":
        return _patient_chat(parsed)
    if route_key == "POST /api/doctor/chat":
        return _doctor_chat(parsed)
    if route_key == "GET /api/motivation":
        return _motivation(parsed)
    if route_key == "POST /api/patients/{patient_id}/survey":
        return _post_survey(parsed)

    return json_response(404, {"error": "not found"})
