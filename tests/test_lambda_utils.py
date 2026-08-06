import json

from dashboard.lambda_utils import (
    json_response,
    login_and_create_session,
    logout_session,
    parse_event,
    redirect_response,
    require_login,
)
from dashboard.web_session import COOKIE_NAME, get_session


def _api_gateway_event(body=None, query=None, path_params=None, cookies=None):
    event = {}
    if body is not None:
        event["body"] = json.dumps(body)
    if query is not None:
        event["queryStringParameters"] = query
    if path_params is not None:
        event["pathParameters"] = path_params
    if cookies is not None:
        event["cookies"] = cookies
    return event


def test_parse_event_extracts_json_body():
    event = _api_gateway_event(body={"username": "doctor1", "password": "demo1234"})
    parsed = parse_event(event)
    assert parsed["body"] == {"username": "doctor1", "password": "demo1234"}


def test_parse_event_handles_missing_body():
    parsed = parse_event({})
    assert parsed["body"] == {}


def test_parse_event_handles_malformed_json_body():
    parsed = parse_event({"body": "{not valid"})
    assert parsed["body"] == {}


def test_parse_event_extracts_query_and_path_params():
    event = _api_gateway_event(query={"date": "2026-08-06"}, path_params={"patient_id": "52445"})
    parsed = parse_event(event)
    assert parsed["query"] == {"date": "2026-08-06"}
    assert parsed["path_params"] == {"patient_id": "52445"}


def test_parse_event_returns_no_user_when_no_cookie():
    parsed = parse_event({})
    assert parsed["user"] is None
    assert parsed["session_id"] is None


def test_parse_event_resolves_user_from_session_cookie():
    session_id = login_and_create_session({"username": "doctor1", "role": "doctor"})
    event = _api_gateway_event(cookies=[f"{COOKIE_NAME}={session_id}"])

    parsed = parse_event(event)

    assert parsed["session_id"] == session_id
    assert parsed["user"] == {"username": "doctor1", "role": "doctor"}


def test_parse_event_ignores_unrelated_cookies():
    event = _api_gateway_event(cookies=["other_cookie=xyz"])
    parsed = parse_event(event)
    assert parsed["session_id"] is None
    assert parsed["user"] is None


def test_json_response_shape():
    resp = json_response(200, {"ok": True})
    assert resp["statusCode"] == 200
    assert json.loads(resp["body"]) == {"ok": True}
    assert resp["headers"]["Content-Type"] == "application/json"
    assert "cookies" not in resp


def test_json_response_sets_cookie_when_session_id_given():
    resp = json_response(200, {"ok": True}, session_id="abc123")
    assert resp["cookies"] == [f"{COOKIE_NAME}=abc123; Path=/; HttpOnly; Secure; SameSite=Lax"]


def test_json_response_clears_cookie_on_logout():
    resp = json_response(200, {"ok": True}, clear_cookie=True)
    assert "Max-Age=0" in resp["cookies"][0]


def test_redirect_response_shape():
    resp = redirect_response("https://example.com/video.webm")
    assert resp["statusCode"] == 302
    assert resp["headers"]["Location"] == "https://example.com/video.webm"


def test_require_login_blocks_when_no_user():
    parsed = {"user": None}
    result = require_login(parsed)
    assert result["statusCode"] == 403


def test_require_login_blocks_when_wrong_role():
    parsed = {"user": {"role": "patient"}}
    result = require_login(parsed, role="doctor")
    assert result["statusCode"] == 403


def test_require_login_passes_when_role_matches():
    parsed = {"user": {"role": "doctor"}}
    assert require_login(parsed, role="doctor") is None


def test_require_login_passes_with_any_role_when_role_not_specified():
    parsed = {"user": {"role": "patient"}}
    assert require_login(parsed) is None


def test_login_and_create_session_then_logout_removes_it():
    session_id = login_and_create_session({"username": "patient1"})
    assert get_session(session_id) == {"username": "patient1"}

    logout_session(session_id)
    assert get_session(session_id) is None
