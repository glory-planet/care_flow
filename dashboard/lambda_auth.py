"""로그인/로그아웃/세션 확인 Lambda 핸들러 (Phase 6, 2026-08-06).

API Gateway HTTP API가 아래 3개 라우트를 이 함수 하나로 통합해서 보낸다(`routeKey`로 분기):
  POST /api/login
  POST /api/logout
  GET  /api/me
"""

from dashboard.cognito_auth import authenticate_user as cognito_authenticate_user
from dashboard.lambda_utils import json_response, login_and_create_session, logout_session, parse_event


def _login(parsed):
    body = parsed["body"]
    username = body.get("username", "")
    password = body.get("password", "")

    user = cognito_authenticate_user(username, password)
    if user is None:
        return json_response(200, {"ok": False, "error": "invalid credentials"})

    session_user = {
        "username": user["username"],
        "role": user["role"],
        "name": user["name"],
        "patient_id": user.get("patient_id"),
        "patient_ids": user.get("patient_ids"),
    }
    session_id = login_and_create_session(session_user)
    return json_response(
        200, {"ok": True, "role": user["role"], "name": user["name"]}, session_id=session_id,
    )


def _logout(parsed):
    logout_session(parsed["session_id"])
    return json_response(200, {"ok": True}, clear_cookie=True)


def _me(parsed):
    user = parsed["user"]
    if user is None:
        return json_response(401, {"ok": False})
    return json_response(200, {"ok": True, **user})


def handler(event, context):
    parsed = parse_event(event)
    route_key = event.get("routeKey", "")

    if route_key == "POST /api/login":
        return _login(parsed)
    if route_key == "POST /api/logout":
        return _logout(parsed)
    if route_key == "GET /api/me":
        return _me(parsed)

    return json_response(404, {"error": "not found"})
