"""API Gateway + Lambda 환경을 위한 서버사이드 세션 (Phase 6, 2026-08-06).

Flask 세션은 서버 프로세스 메모리(또는 서명된 쿠키)에 의존하는데, Lambda는 요청마다
별도 컨테이너에서 실행될 수 있어 프로세스 메모리를 신뢰할 수 없다. 그래서 세션 데이터
자체는 DynamoDB(`careflow-web-sessions`)에 저장하고, 클라이언트 쿠키에는 세션 ID
(추측 불가능한 랜덤 토큰)만 담는다 — 전통적인 "서버사이드 세션 + 쿠키는 세션ID만" 패턴.

TTL: DynamoDB 테이블에 `expires_at`(epoch seconds) TTL이 걸려 있어, 만료된 세션은
AWS가 자동으로 삭제한다(수동 정리 불필요). 매 요청마다 `touch_session()`으로 만료 시각을
갱신해서 "마지막 활동 후 N시간" 방식의 세션 유지가 되게 한다.
"""

import secrets
import time

import boto3

TABLE_SESSIONS = "careflow-web-sessions"
REGION = "us-east-1"
SESSION_TTL_SECONDS = 8 * 60 * 60  # 8시간 — 진료 시간 내 사용을 감안한 데모용 기본값
COOKIE_NAME = "careflow_session"

_resource = None


def _get_resource():
    global _resource
    if _resource is None:
        _resource = boto3.resource("dynamodb", region_name=REGION)
    return _resource


def _table():
    return _get_resource().Table(TABLE_SESSIONS)


def create_session(user_data):
    """새 세션을 만들어 DynamoDB에 저장하고 session_id를 반환한다."""
    session_id = secrets.token_urlsafe(32)
    _table().put_item(Item={
        "session_id": session_id,
        "user": user_data,
        "expires_at": int(time.time()) + SESSION_TTL_SECONDS,
    })
    return session_id


def get_session(session_id):
    """session_id로 저장된 user 데이터를 조회한다. 없거나 만료됐으면 None."""
    if not session_id:
        return None
    resp = _table().get_item(Key={"session_id": session_id})
    item = resp.get("Item")
    if item is None:
        return None
    if item.get("expires_at", 0) < time.time():
        return None
    return dict(item.get("user", {}))


def update_session(session_id, user_data):
    """세션의 user 데이터를 갱신한다(예: 신규 환자 등록 후 patient_ids 갱신)."""
    _table().update_item(
        Key={"session_id": session_id},
        UpdateExpression="SET #u = :user, expires_at = :exp",
        ExpressionAttributeNames={"#u": "user"},
        ExpressionAttributeValues={
            ":user": user_data,
            ":exp": int(time.time()) + SESSION_TTL_SECONDS,
        },
    )


def delete_session(session_id):
    """로그아웃 시 세션을 삭제한다."""
    if session_id:
        _table().delete_item(Key={"session_id": session_id})
