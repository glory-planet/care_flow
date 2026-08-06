"""Lambda 핸들러 테스트 공용 헬퍼 (API Gateway HTTP API v2 이벤트 구성)."""

import json

from dashboard.lambda_utils import login_and_create_session
from dashboard.web_session import COOKIE_NAME


def make_event(route_key, body=None, query=None, path_params=None, session_id=None):
    event = {"routeKey": route_key}
    if body is not None:
        event["body"] = json.dumps(body)
    if query is not None:
        event["queryStringParameters"] = query
    if path_params is not None:
        event["pathParameters"] = path_params
    if session_id is not None:
        event["cookies"] = [f"{COOKIE_NAME}={session_id}"]
    return event


def login_as(user_data):
    """세션을 만들고 session_id를 반환한다(테스트에서 make_event(..., session_id=...)에 전달)."""
    return login_and_create_session(user_data)


def response_body(resp):
    return json.loads(resp["body"]) if resp.get("body") else None
