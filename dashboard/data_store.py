"""Care Flow의 데이터 저장 계층 (Phase 2, 2026-08-06: DynamoDB로 마이그레이션).

이전에는 이 모듈이 `path`로 받은 JSON 파일 하나(store.json)를 읽고 쓰는 방식이었다.
지금은 DynamoDB 테이블 7개(careflow-users/patients/assignments/sessions/chat-logs/
kakao-sessions/video-jobs)를 쓴다. 호출부(`server.py`, `kakao_skill.py`, `main.py`,
기존 테스트)를 최대한 건드리지 않기 위해, **공개 함수의 시그니처와 반환값은 그대로
유지**했다 — 여전히 `path` 인자를 첫 번째로 받지만, 이제는 실제로 사용하지 않는다
(과거 store.json 경로 호환용 자리만 유지, 값 자체는 무시됨). `DEFAULT_STORE_PATH`도
같은 이유로 남겨뒀다(`main.py`의 argparse 기본값 등에서 여전히 참조됨).

`load_store(path)`는 여전히 "전체 상태를 담은 dict"를 반환한다 — 내부적으로 테이블
7개를 각각 스캔해서 이전 store.json과 동일한 모양(`{"users": [...], "patients": [...],
...}`)으로 합쳐서 돌려준다. 데모 규모(환자 수십 명, 세션 수백 건)에서는 Scan 비용이
무시할 만하다. 다만 이 함수는 테스트/디버깅/일부 요약 라우트(`_build_doctor_chat_context`
등)에서만 쓰고, 성능이 중요한 경로는 각 `get_*`/`save_*` 함수가 Query/GetItem으로
필요한 것만 가져온다.

테스트 격리: JSON 파일 시절에는 `tmp_path`로 테스트마다 별도 파일을 써서 격리했지만,
DynamoDB는 전역 리소스라 그 전략이 통하지 않는다. 대신 `moto`의 `mock_aws()`로 각
테스트가 자체 in-memory DynamoDB를 갖게 한다(`tests/conftest.py`의 `dynamodb_tables`
픽스처 참고) — 실제 AWS 테이블에는 절대 접근하지 않는다.
"""

import os
import random
import time
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

DEFAULT_STORE_PATH = os.path.join(os.path.dirname(__file__), "data", "store.json")

REGION = "us-east-1"

TABLE_USERS = "careflow-users"
TABLE_PATIENTS = "careflow-patients"
TABLE_ASSIGNMENTS = "careflow-assignments"
TABLE_SESSIONS = "careflow-sessions"
TABLE_CHAT_LOGS = "careflow-chat-logs"
TABLE_KAKAO_SESSIONS = "careflow-kakao-sessions"
TABLE_VIDEO_JOBS = "careflow-video-jobs"

_resource = None


def _get_resource():
    global _resource
    if _resource is None:
        _resource = boto3.resource("dynamodb", region_name=REGION)
    return _resource


def _table(name):
    return _get_resource().Table(name)


def _from_dynamo(value):
    """DynamoDB가 숫자를 Decimal로 반환하는 것을 int/float로 되돌린다(재귀적으로 dict/list 처리).

    Flask의 JSON 인코더는 Decimal을 안전하게 다루려고 문자열로 바꿔버리는데, 그러면 API
    응답에서 숫자 필드(target_reps 등)가 문자열이 되어버려 프론트/테스트가 깨진다.
    """
    if isinstance(value, Decimal):
        as_int = int(value)
        return as_int if as_int == value else float(value)
    if isinstance(value, dict):
        return {k: _from_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamo(v) for v in value]
    return value


# --- 인증 ---

def _to_dynamo(value):
    """저장 전에 float를 Decimal로 바꾼다 — DynamoDB는 float 타입을 지원하지 않는다."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_dynamo(v) for v in value]
    return value


def authenticate_user(path, username, password):
    """username/password로 사용자를 인증한다. 성공 시 user dict, 실패 시 None."""
    resp = _table(TABLE_USERS).get_item(Key={"username": username})
    user = resp.get("Item")
    if user and user.get("password") == password:
        return _from_dynamo(dict(user))
    return None


def get_user_patient_ids(path, username):
    """사용자(주치의)의 담당 환자 id 목록을 DynamoDB에서 가져온다.

    Cognito 로그인(Phase 5) 이후에도 `patient_ids`는 여기(DynamoDB careflow-users)가
    진실의 소스다 — 환자 등록마다 바뀌는 가변 데이터라 Cognito 커스텀 속성에 캐시해두면
    등록 API가 DynamoDB만 갱신하고 Cognito는 그대로 남아 재로그인 시 예전 값으로
    되돌아가는 문제가 있었다(2026-08-06 발견). 인증 자체는 Cognito가 담당하고, 이렇게
    자주 바뀌는 비즈니스 데이터는 DynamoDB를 그대로 조회해서 항상 최신값을 쓴다.
    """
    resp = _table(TABLE_USERS).get_item(Key={"username": username})
    user = resp.get("Item")
    if user is None:
        return None
    return _from_dynamo(dict(user)).get("patient_ids")


# --- 전체 상태 조회 (호환용, Scan 기반) ---

def _scan_all(table_name):
    table = _table(table_name)
    items = []
    resp = table.scan()
    items.extend(resp.get("Items", []))
    while "LastEvaluatedKey" in resp:
        resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
        items.extend(resp.get("Items", []))
    return items


def load_store(path=None):
    """이전 store.json과 같은 모양의 dict를 반환한다(테스트/요약 라우트 호환용).

    kakao_sessions/video_jobs는 과거 store.json에서 "kakao_user_id를 key로 하는 dict"
    형태였다 — 그 모양을 그대로 재구성한다(video_jobs는 사용자당 job 리스트).
    """
    kakao_sessions = {}
    for item in _scan_all(TABLE_KAKAO_SESSIONS):
        item = _from_dynamo(dict(item))
        kakao_user_id = item.pop("kakao_user_id")
        kakao_sessions[kakao_user_id] = item

    video_jobs = {}
    for item in _scan_all(TABLE_VIDEO_JOBS):
        item = _from_dynamo(dict(item))
        kakao_user_id = item["kakao_user_id"]
        video_jobs.setdefault(kakao_user_id, []).append(item)

    chat_logs = []
    for item in _scan_all(TABLE_CHAT_LOGS):
        entry = _from_dynamo(dict(item))
        entry.pop("sort_key", None)
        chat_logs.append(entry)
    chat_logs.sort(key=lambda c: c.get("timestamp", ""))

    patients = []
    for p in _scan_all(TABLE_PATIENTS):
        p = _from_dynamo(dict(p))
        p.setdefault("kakao_user_id", None)
        patients.append(p)

    return {
        "users": [_from_dynamo(dict(u)) for u in _scan_all(TABLE_USERS)],
        "patients": patients,
        "assignments": [_from_dynamo(dict(a)) for a in _scan_all(TABLE_ASSIGNMENTS)],
        "sessions": [_from_dynamo(dict(s)) for s in _scan_all(TABLE_SESSIONS)],
        "chat_logs": chat_logs,
        "kakao_sessions": kakao_sessions,
        "video_jobs": video_jobs,
    }


# --- 환자 ---

def _patient_with_defaults(item):
    """kakao_user_id는 GSI 파티션 키라 속성이 생략될 수 있다 — 호출부가 항상 키를 볼 수
    있도록 None 기본값을 채워서 반환한다(과거 store.json 시절의 명시적 null과 동등)."""
    patient = _from_dynamo(dict(item))
    patient.setdefault("kakao_user_id", None)
    return patient


def get_patients(path):
    return [_patient_with_defaults(p) for p in _scan_all(TABLE_PATIENTS)]


def get_patient(path, patient_id):
    resp = _table(TABLE_PATIENTS).get_item(Key={"id": patient_id})
    item = resp.get("Item")
    return _patient_with_defaults(item) if item else None


def find_patient_by_registration(path, name, registration_number):
    """이름 + 등록번호로 환자를 찾는다. 이미 다른 카카오 계정에 연결됐어도 찾아준다."""
    for p in _scan_all(TABLE_PATIENTS):
        if p.get("name") == name and p.get("registration_number") == registration_number:
            return _patient_with_defaults(p)
    return None


def get_patient_by_kakao_id(path, kakao_user_id):
    table = _table(TABLE_PATIENTS)
    try:
        resp = table.query(
            IndexName="kakao_user_id-index",
            KeyConditionExpression=Key("kakao_user_id").eq(kakao_user_id),
        )
        items = resp.get("Items", [])
        return _patient_with_defaults(items[0]) if items else None
    except Exception:
        # GSI가 없는 환경(moto 구버전 등) 대비 폴백: 스캔
        for p in _scan_all(TABLE_PATIENTS):
            if p.get("kakao_user_id") == kakao_user_id:
                return _patient_with_defaults(p)
        return None


def link_kakao_user(path, patient_id, kakao_user_id):
    """환자를 카카오 사용자 ID에 연결한다. 이미 그 patient_id를 쓰던 다른 kakao_user_id는 해제한다.

    kakao_user_id는 GSI 파티션 키라 NULL을 넣을 수 없다 — 연결 해제는 SET이 아니라 REMOVE로
    속성 자체를 지운다(add_patient의 설계와 동일한 이유).
    """
    table = _table(TABLE_PATIENTS)
    for p in _scan_all(TABLE_PATIENTS):
        if p.get("kakao_user_id") == kakao_user_id and p["id"] != patient_id:
            table.update_item(
                Key={"id": p["id"]},
                UpdateExpression="REMOVE kakao_user_id",
            )
    table.update_item(
        Key={"id": patient_id},
        UpdateExpression="SET kakao_user_id = :kid",
        ExpressionAttributeValues={":kid": kakao_user_id},
    )


def generate_unique_patient_id(path):
    """기존 환자 id/registration_number와 겹치지 않는 5자리 숫자 문자열을 생성한다.

    모든 환자는 id와 registration_number를 동일한 5자리 고유번호로 통일한다(설계 확정,
    2026-08-06) — 카톡 신원확인과 내부 식별자를 같은 값으로 써서 관리 부하를 줄인다.
    """
    existing_patients = _scan_all(TABLE_PATIENTS)
    existing = {p["id"] for p in existing_patients} | {
        p.get("registration_number") for p in existing_patients if p.get("registration_number")
    }
    while True:
        candidate = f"{random.randint(10000, 99999)}"
        if candidate not in existing:
            return candidate


CLINICAL_BASELINE_TEMPLATES = {
    "shoulder": {
        "exercisePrecaution": "수술 후 4주차까지 어깨 90도 이상 외전 금지, 무리한 당김 동작 금지",
        "rest": 2, "activity": 5,
        "normal_flexion": 150, "normal_extension": 40,
        "fitness": "특별한 근력 운동 경험 없음, 평소 활동량 보통",
    },
    "knee": {
        "exercisePrecaution": "체중 부하 시 통증 발생하면 즉시 중단, 무릎 완전 신전 시 무리한 힘 금지",
        "rest": 2, "activity": 5,
        "normal_flexion": 120, "normal_extension": 0,
        "fitness": "주 2~3회 가벼운 걷기, 특별한 근력 운동 경험 없음",
    },
    "lumbar": {
        "exercisePrecaution": "허리 굴곡 동작 및 무거운 물건 들기 금지, 하지 방사통 발생 시 즉시 운동 중단",
        "rest": 3, "activity": 6,
        "normal_flexion": 60, "normal_extension": 25,
        "fitness": "장시간 앉아있는 사무직, 평소 운동량 적음",
    },
    "hip": {
        "exercisePrecaution": "고관절 90도 이상 굴곡 금지, 다리 꼬기 및 내회전 동작 금지",
        "rest": 2, "activity": 5,
        "normal_flexion": 110, "normal_extension": 20,
        "fitness": "수술 전 보행 시 통증으로 활동량 적었음",
    },
    "default": {
        "exercisePrecaution": "통증 악화 시 즉시 운동 중단 및 주치의 상담",
        "rest": 2, "activity": 4,
        "normal_flexion": 120, "normal_extension": 0,
        "fitness": "평소 활동량 보통",
    },
}


def generate_clinical_baseline(diagnosis, age, joint):
    """신규 환자 등록 시 병원 EMR에서 넘어온 것으로 가정하는 임상 baseline 데모 데이터를 만든다.

    실제 병원 시스템 연동은 없으므로(hospital_rag.py 참고 — S3 Vectors 데모 데이터), 진단명/부위
    텍스트로 카테고리를 추정해 부상 정도에 맞는 그럴듯한 값을 채운다. 주치의가 직접 입력하는 값이
    아니라 참고용 baseline이라 '심리 상태 및 회복 의지'를 제외한 나머지는 화면에서 읽기 전용으로
    표시된다.
    """
    text = f"{diagnosis or ''}{joint or ''}"
    if "어깨" in text:
        category = "shoulder"
    elif "무릎" in text or "슬관절" in text:
        category = "knee"
    elif "요추" in text or "허리" in text or "척추" in text:
        category = "lumbar"
    elif "고관절" in text:
        category = "hip"
    else:
        category = "default"
    t = CLINICAL_BASELINE_TEMPLATES[category]

    # 나이 짝/홀수로 성별을 결정해 환자마다 다른 값이 나오게 한다(실제 성별 데이터가
    # 없으므로 데모용 그럴듯한 값일 뿐 — 등록 시 실제 성별을 받게 되면 이 부분은 대체 대상).
    age_val = age or 40
    gender = "male" if age_val % 2 == 0 else "female"
    height, weight = (172, 72) if gender == "male" else (160, 56)

    # "골격근량(kg)" 필드(키 이름은 bmi지만 화면 라벨은 골격근량)는 실측값이 없으므로,
    # 키/체중으로 BMI를 먼저 계산한 뒤 그 BMI를 근거로 역산한다 — BMI가 표준(22)보다
    # 높을수록 체중 대비 근육 비율이 낮아진다고 가정한 대략적인 추정치일 뿐, 실제 체성분
    # 측정값이 들어오면 이 값은 대체 대상이다.
    bmi_value = weight / ((height / 100) ** 2)
    base_muscle_ratio = 0.45 if gender == "male" else 0.36
    muscle_ratio = max(0.28, base_muscle_ratio - 0.01 * (bmi_value - 22))
    bmi = round(weight * muscle_ratio, 1)

    onset = date.today() - timedelta(days=35)
    has_surgery = any(k in (diagnosis or "") for k in ["수술", "재건", "봉합", "치환"])
    surgery = (onset + timedelta(days=10)).isoformat() if has_surgery else ""

    # 다음 내원일: 주치의가 직접 설정하는 값이라 baseline 시점엔 등록일(오늘) + 4주를
    # 기본값으로만 채워두고, 화면에서는 다른 baseline 필드와 달리 편집 가능하게 둔다.
    next_visit_date = (date.today() + timedelta(days=28)).isoformat()

    return {
        "name": diagnosis or "",
        "onset_date": onset.isoformat(),
        "surgery": surgery,
        "next_visit_date": next_visit_date,
        "exercisePrecaution": t["exercisePrecaution"],
        "rest": t["rest"],
        "activity": t["activity"],
        "normal_flexion": t["normal_flexion"],
        "normal_extension": t["normal_extension"],
        "age": age,
        "gender": gender,
        "height": height,
        "weight": weight,
        "bmi": bmi,
        "fitness": t["fitness"],
        "nutrition": "균형 잡힌 식사, 특이사항 없음",
        "environment": "자택 거주, 재활 공간 확보 가능",
        "motivation": "",
    }


def add_patient(path, name, age, diagnosis, joint=None):
    """신규 환자를 등록한다. id와 registration_number는 동일한 5자리 고유번호로 발급된다.

    kakao_user_id는 `kakao_user_id-index` GSI의 파티션 키라 DynamoDB에서 값 자체를 NULL로
    넣을 수 없다 — 아직 연결 전인 신규 환자는 이 속성을 아예 생략한다(있음/없음으로 연결
    여부를 표현). 호출부(`get_patient`, `find_patient_by_registration` 등)는 `.get(...)`으로
    읽으므로 속성이 없어도 `None`으로 자연스럽게 취급된다.

    등록과 동시에 임상 정보 baseline(데모 데이터)을 `clinical` 필드에 채워둔다 — 주치의가
    임상 정보 탭을 열었을 때 병원 데이터가 이미 채워져 있고, 심리 상태만 직접 선택하게 하기 위함.
    """
    unique_id = generate_unique_patient_id(path)
    patient = {
        "id": unique_id,
        "name": name,
        "age": age,
        "diagnosis": diagnosis,
        "joint": joint,
        "registered_at": datetime.now().date().isoformat(),
        "registration_number": unique_id,
        "clinical": generate_clinical_baseline(diagnosis, age, joint),
    }
    _table(TABLE_PATIENTS).put_item(Item=_to_dynamo(patient))
    return {**patient, "kakao_user_id": None}


def update_patient_clinical(path, patient_id, clinical):
    """환자의 임상 정보(진단명, red flag, VAS, 체성분 등)를 patients 테이블의 clinical 필드에 저장한다."""
    _table(TABLE_PATIENTS).update_item(
        Key={"id": patient_id},
        UpdateExpression="SET clinical = :c",
        ExpressionAttributeValues={":c": _to_dynamo(clinical)},
    )


def assign_patient_to_doctor(path, doctor_username, patient_id):
    """신규 등록한 환자를 주치의의 담당 환자 목록(users.patient_ids)에 추가한다."""
    table = _table(TABLE_USERS)
    resp = table.get_item(Key={"username": doctor_username})
    user = resp.get("Item")
    if user is None or user.get("role") != "doctor":
        return
    patient_ids = list(user.get("patient_ids") or [])
    if patient_id not in patient_ids:
        patient_ids.append(patient_id)
    table.update_item(
        Key={"username": doctor_username},
        UpdateExpression="SET patient_ids = :pids",
        ExpressionAttributeValues={":pids": patient_ids},
    )


# --- 배정 ---

def get_patient_assignments(path, patient_id):
    resp = _table(TABLE_ASSIGNMENTS).query(KeyConditionExpression=Key("patient_id").eq(patient_id))
    return [_from_dynamo(dict(a)) for a in resp.get("Items", [])]


def save_assignments(path, assignments):
    """전체 배정 목록을 그대로 교체한다(테스트 편의용 — 기존 store.json 시절과 동일한 시그니처).

    기존 배정을 전부 지우고 새로 넣는다. 데모 규모라 배치 삭제/삽입으로 처리한다.
    """
    table = _table(TABLE_ASSIGNMENTS)
    for item in _scan_all(TABLE_ASSIGNMENTS):
        table.delete_item(Key={"patient_id": item["patient_id"], "exercise_key": item["exercise_key"]})
    with table.batch_writer() as batch:
        for a in assignments:
            batch.put_item(Item=_to_dynamo(a))


def save_patient_assignments(path, patient_id, assignments):
    """특정 환자의 배정만 교체한다(다른 환자 배정은 그대로 둔다)."""
    table = _table(TABLE_ASSIGNMENTS)
    resp = table.query(KeyConditionExpression=Key("patient_id").eq(patient_id))
    for item in resp.get("Items", []):
        table.delete_item(Key={"patient_id": patient_id, "exercise_key": item["exercise_key"]})
    with table.batch_writer() as batch:
        for a in assignments:
            a["patient_id"] = patient_id
            batch.put_item(Item=_to_dynamo(a))


# --- 세션 ---

def get_patient_sessions(path, patient_id):
    resp = _table(TABLE_SESSIONS).query(KeyConditionExpression=Key("patient_id").eq(patient_id))
    return [_from_dynamo(dict(s)) for s in resp.get("Items", [])]


def append_session(path, session):
    """세션 레코드를 추가한다. patient_id가 없으면(과거 일부 웹캠 세션) 임시 파티션에 넣는다."""
    item = dict(session)
    if not item.get("patient_id"):
        item["patient_id"] = "_unassigned"
    if not item.get("session_id"):
        item["session_id"] = uuid.uuid4().hex[:8]
    _table(TABLE_SESSIONS).put_item(Item=_to_dynamo(item))


def get_session_by_id(session_id):
    """session_id 하나로 세션을 조회한다(GSI 사용, /api/video/<id> 등에서 필요)."""
    table = _table(TABLE_SESSIONS)
    try:
        resp = table.query(
            IndexName="session_id-index",
            KeyConditionExpression=Key("session_id").eq(session_id),
        )
        items = resp.get("Items", [])
        return _from_dynamo(dict(items[0])) if items else None
    except Exception:
        for s in _scan_all(TABLE_SESSIONS):
            if s.get("session_id") == session_id:
                return _from_dynamo(dict(s))
        return None


# --- 채팅 로그 ---

def append_chat_log(path, entry):
    """채팅 로그를 추가한다.

    sort_key의 타이브레이커는 uuid가 아니라 나노초 단위 단조증가 카운터(time.monotonic_ns)를
    쓴다 — 같은 timestamp 값으로 연속 저장되는 경우(예: 카카오 일반대화에서 사용자 발화와
    봇 응답을 같은 `now`로 기록하는 경우)에도 실제 호출 순서가 그대로 유지되게 하기 위함.
    uuid였다면 무작위라 순서가 뒤바뀔 수 있었다(2026-08-06, DynamoDB 마이그레이션 중 발견).
    """
    item = dict(entry)
    patient_id = item.get("patient_id") or "_unknown"
    item["patient_id"] = patient_id
    item["sort_key"] = f"{item.get('timestamp', '')}#{time.monotonic_ns()}"
    _table(TABLE_CHAT_LOGS).put_item(Item=_to_dynamo(item))


def get_patient_chat_logs(path, patient_id, limit=None):
    resp = _table(TABLE_CHAT_LOGS).query(KeyConditionExpression=Key("patient_id").eq(patient_id))
    logs = [_from_dynamo(dict(c)) for c in resp.get("Items", [])]
    for log in logs:
        log.pop("sort_key", None)
    logs.sort(key=lambda c: c.get("timestamp", ""))
    if limit is not None:
        logs = logs[-limit:] if limit else []
    return logs


# --- 카카오 세션(대화 상태머신) ---

def get_kakao_session(path, kakao_user_id):
    """카카오 사용자별 대화 상태(state machine)를 반환한다. 없으면 기본값."""
    resp = _table(TABLE_KAKAO_SESSIONS).get_item(Key={"kakao_user_id": kakao_user_id})
    item = resp.get("Item")
    if item is None:
        return {"state": "idle"}
    item = _from_dynamo(dict(item))
    item.pop("kakao_user_id", None)
    return item


def save_kakao_session(path, kakao_user_id, session_state):
    item = dict(session_state)
    item["kakao_user_id"] = kakao_user_id
    _table(TABLE_KAKAO_SESSIONS).put_item(Item=_to_dynamo(item))


# --- 영상 분석 백그라운드 작업 ---

def create_video_job(path, kakao_user_id, exercise_key, target_reps):
    """영상 백그라운드 분석 작업을 등록한다. 처음엔 status='pending'. 반환값은 job_id."""
    job_id = uuid.uuid4().hex[:8]
    item = {
        "kakao_user_id": kakao_user_id,
        "job_id": job_id,
        "exercise_key": exercise_key,
        "target_reps": target_reps,
        "status": "pending",
        "pose_detected": None,
        "final_value": None,
    }
    _table(TABLE_VIDEO_JOBS).put_item(Item=_to_dynamo(item))
    return job_id


def update_video_job(path, kakao_user_id, job_id, **fields):
    if not fields:
        return
    expr_parts = []
    values = {}
    names = {}
    for i, (k, v) in enumerate(fields.items()):
        value_placeholder = f":v{i}"
        name_placeholder = f"#n{i}"
        expr_parts.append(f"{name_placeholder} = {value_placeholder}")
        values[value_placeholder] = _to_dynamo(v)
        names[name_placeholder] = k
    _table(TABLE_VIDEO_JOBS).update_item(
        Key={"kakao_user_id": kakao_user_id, "job_id": job_id},
        UpdateExpression="SET " + ", ".join(expr_parts),
        ExpressionAttributeValues=values,
        ExpressionAttributeNames=names,
    )


def get_video_jobs(path, kakao_user_id):
    resp = _table(TABLE_VIDEO_JOBS).query(KeyConditionExpression=Key("kakao_user_id").eq(kakao_user_id))
    return [_from_dynamo(dict(j)) for j in resp.get("Items", [])]


def clear_video_jobs(path, kakao_user_id):
    table = _table(TABLE_VIDEO_JOBS)
    resp = table.query(KeyConditionExpression=Key("kakao_user_id").eq(kakao_user_id))
    for item in resp.get("Items", []):
        table.delete_item(Key={"kakao_user_id": kakao_user_id, "job_id": item["job_id"]})
