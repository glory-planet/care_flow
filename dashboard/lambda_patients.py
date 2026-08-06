"""환자 CRUD/조회 Lambda 핸들러 (Phase 6, 2026-08-06).

라우트:
  GET  /api/patients
  POST /api/patients
  GET  /api/patients/{patient_id}
  GET  /api/patients/{patient_id}/clinical
  POST /api/patients/{patient_id}/clinical
  GET  /api/patients/{patient_id}/chat-logs
  GET  /api/hospital-lookup/{unique_id}
  GET  /api/doctor/patients-summary
"""

from datetime import date, timedelta

from dashboard.data_store import (
    DEFAULT_STORE_PATH,
    add_patient,
    assign_patient_to_doctor,
    get_patient,
    get_patient_chat_logs,
    get_patients,
    load_store,
    update_patient_clinical,
)
from dashboard.hospital_rag import lookup_patient_by_unique_id
from dashboard.lambda_utils import json_response, parse_event, require_login
from dashboard.web_session import update_session

STORE_PATH = DEFAULT_STORE_PATH


def _list_patients(parsed):
    return json_response(200, get_patients(STORE_PATH))


def _register_patient(parsed):
    forbidden = require_login(parsed, role="doctor")
    if forbidden:
        return forbidden
    user = parsed["user"]

    body = parsed["body"]
    name = (body.get("name") or "").strip()
    if not name:
        return json_response(400, {"error": "name is required"})

    age = body.get("age")
    diagnosis = (body.get("diagnosis") or "").strip()
    joint = body.get("joint")

    patient = add_patient(STORE_PATH, name, age, diagnosis, joint)
    assign_patient_to_doctor(STORE_PATH, user["username"], patient["id"])

    # 세션에 캐시된 patient_ids도 갱신해서 이번 요청부터 바로 목록에 보이게 한다.
    patient_ids = list(user.get("patient_ids") or [])
    if patient["id"] not in patient_ids:
        patient_ids.append(patient["id"])
    updated_user = {**user, "patient_ids": patient_ids}
    update_session(parsed["session_id"], updated_user)

    return json_response(201, patient)


def _get_patient_detail(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    patient = get_patient(STORE_PATH, patient_id)
    if patient is None:
        return json_response(404, {"error": "patient not found"})
    return json_response(200, patient)


def _get_patient_chat_logs(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    return json_response(200, get_patient_chat_logs(STORE_PATH, patient_id))


def _get_patient_clinical(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    patient = get_patient(STORE_PATH, patient_id)
    if patient is None:
        return json_response(404, {"error": "patient not found"})
    return json_response(200, patient.get("clinical") or {})


def _update_patient_clinical(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    update_patient_clinical(STORE_PATH, patient_id, parsed["body"])
    return json_response(200, {"ok": True})


def _hospital_lookup(parsed):
    forbidden = require_login(parsed, role="doctor")
    if forbidden:
        return forbidden

    unique_id = parsed["path_params"].get("unique_id")
    try:
        result = lookup_patient_by_unique_id(unique_id)
    except Exception:
        return json_response(503, {"error": "lookup_unavailable"})

    if result is None:
        return json_response(404, {"error": "not found"})
    return json_response(200, result)


def _doctor_patients_summary(parsed):
    forbidden = require_login(parsed, role="doctor")
    if forbidden:
        return forbidden
    user = parsed["user"]

    patient_ids = user.get("patient_ids", [])
    store = load_store(STORE_PATH)
    today = date.today()
    week_start = today - timedelta(days=6)

    results = []
    for pid in patient_ids:
        patient = next((p for p in store["patients"] if p["id"] == pid), None)
        if patient is None:
            continue

        assignments = [a for a in store["assignments"] if a.get("patient_id") == pid]
        sessions_all = [s for s in store["sessions"] if s.get("patient_id") == pid]

        total = 0
        achieved = 0
        d = week_start
        while d <= today:
            day_str = d.isoformat()
            day_sessions = [s for s in sessions_all if s.get("ended_at", "").startswith(day_str)]
            reached_keys = {s["exercise_key"] for s in day_sessions if s.get("target_reached")}
            total += len(assignments)
            achieved += len(reached_keys & {a["exercise_key"] for a in assignments})
            d += timedelta(days=1)

        weekly_rate = round(achieved / total * 100) if total > 0 else 0

        patient_sessions_sorted = sorted(sessions_all, key=lambda s: s.get("ended_at", ""), reverse=True)
        last_activity = patient_sessions_sorted[0].get("ended_at") if patient_sessions_sorted else None

        results.append({
            "id": pid,
            "name": patient["name"],
            "age": patient.get("age"),
            "diagnosis": patient.get("diagnosis", ""),
            "registered_at": patient.get("registered_at", ""),
            "weekly_rate": weekly_rate,
            "last_activity": last_activity,
        })

    return json_response(200, results)


def handler(event, context):
    parsed = parse_event(event)
    route_key = event.get("routeKey", "")

    if route_key == "GET /api/patients":
        return _list_patients(parsed)
    if route_key == "POST /api/patients":
        return _register_patient(parsed)
    if route_key == "GET /api/patients/{patient_id}":
        return _get_patient_detail(parsed)
    if route_key == "GET /api/patients/{patient_id}/clinical":
        return _get_patient_clinical(parsed)
    if route_key == "POST /api/patients/{patient_id}/clinical":
        return _update_patient_clinical(parsed)
    if route_key == "GET /api/patients/{patient_id}/chat-logs":
        return _get_patient_chat_logs(parsed)
    if route_key == "GET /api/hospital-lookup/{unique_id}":
        return _hospital_lookup(parsed)
    if route_key == "GET /api/doctor/patients-summary":
        return _doctor_patients_summary(parsed)

    return json_response(404, {"error": "not found"})
