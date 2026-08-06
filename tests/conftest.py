"""테스트 전역 설정 (Phase 2, 2026-08-06: DynamoDB 마이그레이션).

`dashboard/data_store.py`가 이제 실제 DynamoDB를 쓰므로, 테스트가 실 AWS 계정에 접근하지
않도록 `moto`로 가상 AWS 환경을 세션 전체에 씌운다. 매 테스트 함수마다 테이블을 새로
만들어서 완전히 격리한다(이전 store.json 시절 `tmp_path` 격리와 동등한 효과).
"""

import boto3
import pytest
from moto import mock_aws

from dashboard.data_store import (
    TABLE_ASSIGNMENTS,
    TABLE_CHAT_LOGS,
    TABLE_KAKAO_SESSIONS,
    TABLE_PATIENTS,
    TABLE_SESSIONS,
    TABLE_USERS,
    TABLE_VIDEO_JOBS,
)
from dashboard.web_session import TABLE_SESSIONS as TABLE_WEB_SESSIONS

REGION = "us-east-1"


def _create_tables(dynamodb):
    dynamodb.create_table(
        TableName=TABLE_USERS,
        KeySchema=[{"AttributeName": "username", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "username", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_PATIENTS,
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[
            {"AttributeName": "id", "AttributeType": "S"},
            {"AttributeName": "kakao_user_id", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "kakao_user_id-index",
                "KeySchema": [{"AttributeName": "kakao_user_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_ASSIGNMENTS,
        KeySchema=[
            {"AttributeName": "patient_id", "KeyType": "HASH"},
            {"AttributeName": "exercise_key", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "patient_id", "AttributeType": "S"},
            {"AttributeName": "exercise_key", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_SESSIONS,
        KeySchema=[
            {"AttributeName": "patient_id", "KeyType": "HASH"},
            {"AttributeName": "session_id", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "patient_id", "AttributeType": "S"},
            {"AttributeName": "session_id", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "session_id-index",
                "KeySchema": [{"AttributeName": "session_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_CHAT_LOGS,
        KeySchema=[
            {"AttributeName": "patient_id", "KeyType": "HASH"},
            {"AttributeName": "sort_key", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "patient_id", "AttributeType": "S"},
            {"AttributeName": "sort_key", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_KAKAO_SESSIONS,
        KeySchema=[{"AttributeName": "kakao_user_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "kakao_user_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_VIDEO_JOBS,
        KeySchema=[
            {"AttributeName": "kakao_user_id", "KeyType": "HASH"},
            {"AttributeName": "job_id", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "kakao_user_id", "AttributeType": "S"},
            {"AttributeName": "job_id", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    dynamodb.create_table(
        TableName=TABLE_WEB_SESSIONS,
        KeySchema=[{"AttributeName": "session_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "session_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )


@pytest.fixture(autouse=True)
def dynamodb_tables():
    """모든 테스트에 자동 적용: moto로 가상 DynamoDB를 만들고 테이블 8개를 생성한다."""
    with mock_aws():
        client = boto3.client("dynamodb", region_name=REGION)
        _create_tables(client)
        # dashboard.data_store/web_session이 boto3.resource를 캐시하므로(_resource 전역),
        # 매 테스트마다 moto 컨텍스트가 바뀌니 캐시를 리셋해서 새 mock_aws 컨텍스트의
        # 리소스를 쓰게 한다.
        import dashboard.data_store as data_store_module
        import dashboard.web_session as web_session_module
        data_store_module._resource = None
        web_session_module._resource = None
        yield
        data_store_module._resource = None
        web_session_module._resource = None
