from dashboard.lambda_auth import handler
from dashboard.web_session import get_session
from tests.lambda_test_helpers import login_as, make_event, response_body


def test_login_success_sets_cookie_and_creates_session(monkeypatch):
    import dashboard.lambda_auth as lambda_auth_module

    monkeypatch.setattr(
        lambda_auth_module, "cognito_authenticate_user",
        lambda username, password: {
            "username": "doctor1", "role": "doctor", "name": "김정호",
            "patient_id": None, "patient_ids": ["52445"],
        },
    )

    event = make_event("POST /api/login", body={"username": "doctor1", "password": "demo1234"})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"ok": True, "role": "doctor", "name": "김정호"}
    assert "cookies" in resp
    session_id = resp["cookies"][0].split("=", 1)[1].split(";")[0]
    assert get_session(session_id) == {
        "username": "doctor1", "role": "doctor", "name": "김정호",
        "patient_id": None, "patient_ids": ["52445"],
    }


def test_login_failure_returns_ok_false_without_cookie(monkeypatch):
    import dashboard.lambda_auth as lambda_auth_module
    monkeypatch.setattr(lambda_auth_module, "cognito_authenticate_user", lambda username, password: None)

    event = make_event("POST /api/login", body={"username": "doctor1", "password": "wrong"})
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"ok": False, "error": "invalid credentials"}
    assert "cookies" not in resp


def test_logout_clears_cookie_and_deletes_session():
    session_id = login_as({"username": "doctor1", "role": "doctor"})
    assert get_session(session_id) is not None

    event = make_event("POST /api/logout", session_id=session_id)
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    assert response_body(resp) == {"ok": True}
    assert "Max-Age=0" in resp["cookies"][0]
    assert get_session(session_id) is None


def test_me_returns_user_when_logged_in():
    session_id = login_as({"username": "patient1", "role": "patient", "patient_id": "52445"})

    event = make_event("GET /api/me", session_id=session_id)
    resp = handler(event, None)

    assert resp["statusCode"] == 200
    body = response_body(resp)
    assert body["ok"] is True
    assert body["username"] == "patient1"
    assert body["patient_id"] == "52445"


def test_me_returns_401_when_not_logged_in():
    event = make_event("GET /api/me")
    resp = handler(event, None)

    assert resp["statusCode"] == 401
    assert response_body(resp) == {"ok": False}


def test_unknown_route_returns_404():
    event = make_event("GET /api/unknown")
    resp = handler(event, None)
    assert resp["statusCode"] == 404
