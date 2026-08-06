"""Cognito User Pool 기반 인증 (Phase 5, 2026-08-06: DynamoDB 평문 비교에서 마이그레이션).

이전에는 `data_store.authenticate_user()`가 DynamoDB `careflow-users` 테이블에서 평문
비밀번호를 그대로 비교했다. 이제는 Cognito User Pool이 실제 인증(비밀번호 해싱, 시도
제한 등)을 담당하고, 이 모듈은 `AdminInitiateAuth`로 로그인시킨 뒤 사용자 속성(이름,
역할 그룹, patient_id/patient_ids)을 가져와서 `server.py`의 세션 구조(`session["user"]`)에
맞는 dict로 변환하는 역할만 한다 — 호출부(`server.py`의 `/api/login`)가 받는 반환값의
모양은 예전 `authenticate_user()`와 최대한 비슷하게 유지해서 세션 구조·화면 분기 로직은
그대로 둔다.

관리자 API(`AdminInitiateAuth`, `AdminGetUser`, `AdminListGroupsForUser`)를 쓰는 이유:
이 앱은 서버(백엔드)가 사용자 이름/비밀번호를 직접 받아서 검증하는 구조라, 브라우저가
Cognito Hosted UI로 리다이렉트되는 표준 OAuth 플로우 대신 서버사이드 관리자 인증 API를
쓰는 것이 기존 로그인 폼(`login.html`)을 그대로 유지하면서 가장 적은 변경으로 Cognito를
도입하는 방법이다.
"""

import boto3

from dashboard.data_store import DEFAULT_STORE_PATH, get_user_patient_ids

USER_POOL_ID = "us-east-1_nEWekcoxa"
CLIENT_ID = "5fnfa5s6gckbdcp4mmla7bo0mg"
REGION = "us-east-1"

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = boto3.client("cognito-idp", region_name=REGION)
    return _client


def authenticate_user(username, password):
    """username/password로 Cognito에 로그인을 시도한다.

    성공 시 {"username", "role", "name", "patient_id", "patient_ids"} dict를 반환한다.
    실패(잘못된 자격증명, 존재하지 않는 사용자 등) 시 None을 반환한다 — 예전
    `data_store.authenticate_user()`와 동일한 실패 처리 방식.
    """
    client = _get_client()
    try:
        client.admin_initiate_auth(
            UserPoolId=USER_POOL_ID,
            ClientId=CLIENT_ID,
            AuthFlow="ADMIN_USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": username, "PASSWORD": password},
        )
    except (client.exceptions.NotAuthorizedException, client.exceptions.UserNotFoundException):
        return None

    user_resp = client.admin_get_user(UserPoolId=USER_POOL_ID, Username=username)
    attrs = {a["Name"]: a["Value"] for a in user_resp["UserAttributes"]}

    groups_resp = client.admin_list_groups_for_user(UserPoolId=USER_POOL_ID, Username=username)
    group_names = [g["GroupName"] for g in groups_resp["Groups"]]
    role = "doctor" if "doctor" in group_names else "patient" if "patient" in group_names else None

    # patient_ids는 Cognito 커스텀 속성이 아니라 DynamoDB에서 조회한다 — 환자 등록마다
    # 바뀌는 가변 데이터라 Cognito에 캐시해두면 재로그인 시 예전 값으로 되돌아가는 문제가
    # 있었다(2026-08-06 발견, 4번째로 등록한 환자가 재로그인 후 사라지는 버그).
    patient_ids = get_user_patient_ids(DEFAULT_STORE_PATH, username) if role == "doctor" else None

    return {
        "username": username,
        "role": role,
        "name": attrs.get("name", username),
        "patient_id": attrs.get("custom:patient_id") or None,
        "patient_ids": patient_ids,
    }
