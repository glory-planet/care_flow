"""API Gateway HTTP API(v2 payload format) <-> Lambda 핸들러 사이의 공용 유틸 (Phase 6, 2026-08-06).

방식 A(경량 라우트만 순수 Lambda 네이티브 핸들러로 전환, 계획 문서 참고)의 핵심 인프라 코드다.
Flask의 `request`/`jsonify`/`session`을 쓰지 않고, API Gateway가 Lambda에 넘기는 이벤트
dict를 직접 파싱하고, Lambda가 API Gateway에 돌려줘야 하는 응답 dict를 직접 만든다.

API Gateway HTTP API(v2)는 쿠키를 이벤트의 `cookies` 리스트로 이미 파싱해서 넘겨준다
(`Cookie: a=1; b=2` 헤더를 자동으로 분리) — REST API(v1)와 다른 부분이라 v2 기준으로 작성.
"""

import json

from dashboard.web_session import COOKIE_NAME, create_session, delete_session, get_session

# 브라우저가 이 쿠키를 다른 사이트로 전송하지 않게 하고(CSRF 방어의 일부), JS에서 접근 못 하게
# 한다. Secure는 HTTPS 전용 배포이므로 항상 켠다.
_COOKIE_ATTRS = "Path=/; HttpOnly; Secure; SameSite=Lax"


def parse_event(event):
    """API Gateway 이벤트에서 body(dict), query params, path params, 로그인 세션(user)을 뽑아낸다."""
    raw_body = event.get("body") or "{}"
    try:
        body = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError:
        body = {}

    query = event.get("queryStringParameters") or {}
    path_params = event.get("pathParameters") or {}

    session_id = _extract_session_id(event)
    user = get_session(session_id) if session_id else None

    return {
        "body": body,
        "query": query,
        "path_params": path_params,
        "user": user,
        "session_id": session_id,
    }


def _extract_session_id(event):
    cookies = event.get("cookies") or []
    for cookie in cookies:
        if cookie.startswith(f"{COOKIE_NAME}="):
            return cookie[len(COOKIE_NAME) + 1:]
    return None


def json_response(status_code, body, session_id=None, clear_cookie=False):
    """API Gateway HTTP API가 기대하는 응답 dict를 만든다.

    session_id가 주어지면 Set-Cookie 헤더로 세션 쿠키를 내려준다. clear_cookie=True면
    쿠키를 즉시 만료시키는 Set-Cookie를 내려준다(로그아웃용).
    """
    headers = {"Content-Type": "application/json"}
    response = {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(body, ensure_ascii=False),
    }

    if clear_cookie:
        response["cookies"] = [f"{COOKIE_NAME}=; {_COOKIE_ATTRS}; Max-Age=0"]
    elif session_id:
        response["cookies"] = [f"{COOKIE_NAME}={session_id}; {_COOKIE_ATTRS}"]

    return response


def redirect_response(location, session_id=None):
    """302 리다이렉트 응답을 만든다(영상 재생 presigned URL 리다이렉트 등에 사용)."""
    response = {
        "statusCode": 302,
        "headers": {"Location": location},
        "body": "",
    }
    if session_id:
        response["cookies"] = [f"{COOKIE_NAME}={session_id}; {_COOKIE_ATTRS}"]
    return response


def require_login(parsed, role=None):
    """로그인(및 선택적으로 특정 role)이 필요한 핸들러에서 공통으로 쓰는 인증 체크.

    통과하면 None, 실패하면 바로 반환할 수 있는 403 응답 dict를 반환한다.
    """
    user = parsed["user"]
    if user is None:
        return json_response(403, {"error": "forbidden"})
    if role is not None and user.get("role") != role:
        return json_response(403, {"error": "forbidden"})
    return None


def login_and_create_session(user_data):
    """로그인 성공 시 세션을 만들고 session_id를 반환한다(라우트 핸들러가 json_response에 전달)."""
    return create_session(user_data)


def logout_session(session_id):
    delete_session(session_id)
