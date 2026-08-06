"""운동 배정 Lambda 핸들러 (Phase 6, 2026-08-06).

라우트:
  GET  /api/patients/{patient_id}/assignments
  POST /api/patients/{patient_id}/assignments
"""

from datetime import date

from dashboard.data_store import (
    DEFAULT_STORE_PATH,
    get_patient_assignments,
    get_patient_sessions,
    save_patient_assignments,
)
from dashboard.lambda_utils import json_response, parse_event

STORE_PATH = DEFAULT_STORE_PATH


def _get_assignments(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    today = date.today().isoformat()
    assignments = get_patient_assignments(STORE_PATH, patient_id)
    sessions = get_patient_sessions(STORE_PATH, patient_id)
    completed_keys = {
        s["exercise_key"]
        for s in sessions
        if s.get("ended_at", "").startswith(today) and s.get("target_reached")
    }
    result = [
        {**a, "completed": a["exercise_key"] in completed_keys}
        for a in assignments
    ]
    return json_response(200, result)


def _post_assignments(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    assignments = parsed["body"]["assignments"]
    save_patient_assignments(STORE_PATH, patient_id, assignments)
    return json_response(200, {"ok": True})


def handler(event, context):
    parsed = parse_event(event)
    route_key = event.get("routeKey", "")

    if route_key == "GET /api/patients/{patient_id}/assignments":
        return _get_assignments(parsed)
    if route_key == "POST /api/patients/{patient_id}/assignments":
        return _post_assignments(parsed)

    return json_response(404, {"error": "not found"})
