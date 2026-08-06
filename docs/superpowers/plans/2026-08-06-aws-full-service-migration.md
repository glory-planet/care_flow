# Care Flow — AWS 매니지드 서비스 전면 전환 계획

> **상태: 계획 문서 (착수 전).** 사용자 요청("일단은 다 만들자")에 따라 9개 항목 전체를 목표로 하되, 실행은 이 문서의 Phase 순서를 따르고 각 Phase마다 데모가 여전히 동작하는지 확인한 뒤 다음으로 넘어간다. **시간 제약: 하루.** 전부 끝내지 못할 경우 이 문서의 Phase 순서가 곧 우선순위다 — 뒤쪽 Phase일수록 못 끝냈을 때 데모에 지장이 적다.

## 배경 / 요청 원문

1. 인증 — Cognito
2. 데이터 저장 — DynamoDB
3. 영상 저장 — S3
4. 프론트엔드 배포 — S3 + CloudFront
5. 백엔드 — API Gateway + Lambda
6. AI 챗봇 — Bedrock 연결 (**이미 완료, 아래 "사실 확인" 참고**)
7. RAG — Bedrock Knowledge Bases (문서는 사용자가 준비)
8. 환자 데이터 암호화 — KMS
9. 서비스 간 연동 확인 + IAM 권한 정리
10. 카카오톡 API 연동 확인 (**이미 완료, 아래 "사실 확인" 참고**)

## 사실 확인 (착수 전 확인된 현황)

| 항목 | 상태 | 근거 |
|---|---|---|
| 6. Bedrock 챗봇 | **완료** | `dashboard/llm_client.py`가 `boto3` `bedrock-runtime.converse()`로 `us.anthropic.claude-haiku-4-5-20251001-v1:0` 호출. `/api/chat`(환자), `/api/doctor/chat`(주치의), 카카오 일반대화가 전부 이 함수 하나(`generate_reply`)를 공유. Groq→Bedrock 마이그레이션은 2026-08-06에 이미 완료됨(`docs/superpowers/specs/2026-08-05-kakao-and-backend-finish-design.md` "결정 완료" 섹션). |
| 10. 카카오톡 연동 | **완료** | `dashboard/server.py`의 `POST /kakao/skill` 라우트가 웹훅 진입점, `dashboard/kakao_skill.py`(약 400줄)가 신원확인·문진·운동안내·영상접수(백그라운드 분석+콜백)·재촬영까지 상태머신으로 처리. `tests/test_kakao_skill.py` 20여 개로 검증됨. EC2 배포 서버에서 실제 신원확인 흐름(이름+5자리ID)도 smoke test로 재확인함(2026-08-06). |

이 두 항목은 코드 작성이 아니라 "확인"만 필요했던 항목이라 이 계획에서 제외한다.

## 현재 아키텍처 (as-is)

```
[카카오톡] --웹훅--> [nginx:443] --proxy--> [gunicorn --> Flask(dashboard/server.py)]
[웹 브라우저] --HTTPS--> [nginx:443] --proxy--> [gunicorn --> Flask]
                                                        |
                                                        +-- dashboard/data/store.json (단일 JSON 파일, 환자/배정/세션/문진/챗로그)
                                                        +-- dashboard/recordings/*.webm (EC2 로컬 디스크)
                                                        +-- boto3 -> Bedrock (converse, Titan Embed)
                                                        +-- boto3 -> S3 Vectors (병원 RAG, metadata 정확매칭)

인증: Flask 세션 쿠키 + data_store.authenticate_user() (평문 비교, JSON 파일 대조)
배포: EC2 t3.small 단일 인스턴스, IAM 인스턴스 프로파일(careflow-ec2-bedrock-role)에
      bedrock:Converse/InvokeModel, s3vectors:* 정책 부착
```

## 목표 아키텍처 (to-be)

```
[카카오톡] --웹훅--> [API Gateway] --> [Lambda: kakao_skill_handler]
[웹 브라우저] --HTTPS--> [CloudFront] --> [S3: 정적 HTML/JS/CSS (doctor.html, patient.html, ...)]
                              |
                              +--(API 호출)--> [API Gateway] --> [Lambda: 라우트별 핸들러들]
                                                                        |
                        [Cognito User Pool] <--(토큰 검증)-------------+
                                                                        |
                                                                        +--> [DynamoDB: patients, assignments, sessions, chat_logs, kakao_sessions 등 테이블]
                                                                        +--> [S3: 운동 영상 (recordings 대체)]
                                                                        +--> [Bedrock: converse (챗봇), Knowledge Bases (RAG)]

암호화: DynamoDB 테이블 + S3 버킷 모두 고객관리형 KMS 키로 암호화
IAM: Lambda 실행 역할별로 최소권한 분리(DynamoDB 핸들러는 DynamoDB만, 영상 핸들러는 S3+Bedrock만 등)
```

**중요한 구조 변화 — 인증이 프론트엔드 서빙 방식을 바꾼다:** 지금은 Flask가 세션 쿠키를 확인해서 `doctor.html`/`patient.html` 중 하나를 서버에서 골라 내려준다(`/dashboard` 라우트). S3+CloudFront 정적 호스팅으로 가면 이 서버사이드 분기가 불가능해지므로, **역할별 파일 분기를 클라이언트 JS로 옮기고(로그인 후 Cognito 토큰의 커스텀 속성/그룹으로 역할 판단), 라우팅도 클라이언트 사이드로 전환**해야 한다. 즉 4번(CloudFront)은 1번(Cognito)이 끝나야 실제로 동작하는 형태로 붙는다.

## Phase 순서 및 근거

시간이 부족해 중간에 멈추더라도 "지금 동작하는 데모"가 깨지지 않는 순서로 배치했다. 각 Phase는 이전 Phase가 완료되고 검증된 뒤에 시작한다.

| Phase | 항목 | 왜 이 순서인가 | 실패 시 영향 |
|---|---|---|---|
| 0 | (완료 확인만) Bedrock 챗봇, 카카오 연동 | 이미 되어 있음 | 없음 |
| 1 | S3 영상 저장 | 범위가 좁음(`server.py`의 저장/조회 부분만), 실패해도 로컬 저장으로 즉시 롤백 가능 | 낮음 — 영상 업로드만 영향 |
| 2 | DynamoDB 마이그레이션 | 다른 모든 기능이 이 데이터 계층을 거침 — 가장 손이 많이 가고 가장 중요. S3가 끝난 뒤에 하는 이유: 영상 경로(S3 key)를 세션 레코드에 저장하는 스키마를 한 번에 정하기 위함 | **높음** — 실패하면 앱 전체 정지. 단계별로 테이블 하나씩 옮기고 매번 검증 |
| 3 | KMS 암호화 | S3/DynamoDB가 만들어진 뒤에나 "암호화할 대상"이 존재함 | 낮음 — 키 정책 실수 시 접근 불가, 즉시 원복 가능 |
| 4 | IAM 권한 정리 | 1~3에서 생긴 리소스들에 맞춰 최소권한 재설계 | 낮음 — 권한 누락 시 에러로 즉시 드러남 |
| 5 | Cognito 인증 전환 | 로그인 로직 전체 교체 — 잘못되면 아무도 로그인 못 함 | **높음** — 데모 전체 접근 불가 위험. 기존 세션 로그인과 병행 운영 기간 필요 |
| 6 | API Gateway + Lambda | 20개+ Flask 라우트를 개별 Lambda로 전환하는 최대 작업량. Cognito 토큰 검증이 API Gateway 오서라이저로 붙어야 하므로 5번 이후 | **높음** — 시간 소모 최대, 부분 전환 시 라우트별 불일치 위험 |
| 7 | S3 + CloudFront 프론트엔드 | 5, 6이 끝나야 "서버 없는 정적 사이트 + API"가 실제로 성립 | 중간 — 실패해도 EC2가 그대로 있으면 폴백 가능(EC2를 남겨두는 경우) — ✅ 완료 |
| 8 | Bedrock Knowledge Bases RAG | **문서 대기 중, 착수 불가.** 문서 도착 시 별도로 진행. KB는 OpenSearch Serverless를 백엔드로 써서 시간당 최소요금이 발생함(현재 S3 Vectors 방식에서 이걸 피하려고 이미 한 번 결정한 사항) — 두 방식을 병행 유지할지, KB로 완전 대체할지는 문서 도착 후 재확인 | 없음(대기 상태) |

## Phase별 작업 개요

### Phase 1: S3 영상 저장 — ✅ 완료 (2026-08-06)

**대상 파일:** `dashboard/video_storage.py`(신규), `dashboard/server.py`(`upload_exercise_video`, `get_video`), `tests/test_server.py`

- [x] S3 버킷 생성(`careflow-exercise-videos-769456250598`), 퍼블릭 액세스 완전 차단 + SSE-S3 기본 암호화
- [x] `dashboard/video_storage.py` 신규: `upload_video`, `download_to_temp`, `get_playback_url`(presigned GET, 1시간), `object_exists`
- [x] `upload_exercise_video`가 EC2 로컬 임시 디스크(`tempfile.gettempdir()`)에 잠깐 저장 후 분석 → S3 업로드 → 로컬 파일 삭제. `video_path` 필드는 S3 key(`sessions/web/{session_id}/{filename}`)로 저장
- [x] `get_video` 라우트를 302 리다이렉트(presigned URL)로 교체 — 서버가 영상을 직접 스트리밍하지 않음
- [x] EC2 IAM 역할(`careflow-ec2-bedrock-role`)에 `careflow-s3-video-access` 정책 추가(해당 버킷 `PutObject`/`GetObject`/`HeadObject`/`ListBucket`)
- [x] pytest 8개 신규(업로드 성공/실패/S3장애, get_video 리다이렉트/404/장애) + 전체 151개 통과
- [x] EC2 배포 후 실제 업로드(500KB) → S3 저장 확인 → `/api/video/<id>` 302 리다이렉트(presigned URL) 확인 — 실 서버에서 end-to-end 검증 완료
- [~] 카카오 영상은 원래 설계상 저장하지 않고 분석 결과만 기록하는 방식(기존 결정 유지) — 이 Phase에서 변경 대상 아님
- [ ] 기존 데모 세션의 영상(만약 `dashboard/recordings/`에 남아있다면)은 마이그레이션 대상에서 제외 — 데모 데이터라 재생성 가능하므로 스킵

### Phase 2: DynamoDB 마이그레이션 — ✅ 완료 (2026-08-06)

**대상 파일:** `dashboard/data_store.py` 전체, `tests/conftest.py`(신규), `tests/test_data_store.py`, `tests/test_kakao_skill.py`, `tests/test_server.py`

- [x] 테이블 7개 생성 완료: `careflow-users`(PK username), `careflow-patients`(PK id, GSI kakao_user_id-index), `careflow-assignments`(PK patient_id, SK exercise_key), `careflow-sessions`(PK patient_id, SK session_id, GSI session_id-index), `careflow-chat-logs`(PK patient_id, SK sort_key), `careflow-kakao-sessions`(PK kakao_user_id), `careflow-video-jobs`(PK kakao_user_id, SK job_id) — 전부 PAY_PER_REQUEST
- [x] `data_store.py`의 공개 함수 시그니처를 그대로 유지하고 내부를 DynamoDB 호출로 전면 교체(`path` 인자는 호환용으로 남기되 미사용). `load_store()`는 여전히 전체 dict를 반환하되 내부적으로 7개 테이블 Scan 후 합침(데모 규모라 문제 없음)
- [x] 겪은 이슈 3가지 해결: (1) DynamoDB의 Decimal 타입을 API 응답 전 int/float로 되돌리는 `_from_dynamo`/저장 전 float→Decimal 변환하는 `_to_dynamo` 헬퍼 추가 (2) GSI 파티션 키(`kakao_user_id`)에 NULL을 넣을 수 없어서 "연결 안 됨" 상태는 속성 자체를 생략하는 방식으로 표현, 조회 시 `.setdefault("kakao_user_id", None)`으로 호환 유지 (3) `status`가 DynamoDB 예약어라 `update_item`에 `ExpressionAttributeNames` 적용
- [x] 테스트 인프라 전환: `tests/conftest.py` 신규 — `moto`의 `mock_aws()`로 매 테스트마다 가상 DynamoDB 테이블 7개를 자동 생성(`autouse=True` 픽스처)해서 JSON 파일 시절 `tmp_path` 격리와 동등한 효과. 기존 테스트의 `_seed_patient(s)` 헬퍼가 JSON 파일을 직접 읽고 쓰던 부분을 `_table(...).put_item(...)` 호출로 교체
- [x] pytest 전체 151개 통과
- [x] 기존 `store.json` 데모 데이터(사용자 4명, 환자 5명, 배정 14건, 세션 16건) 이관 스크립트로 실제 DynamoDB에 적재 완료, 조회로 검증
- [x] EC2 IAM 역할에 `careflow-dynamodb-access` 정책 추가(`careflow-*` 테이블 및 GSI에 GetItem/PutItem/UpdateItem/DeleteItem/Query/Scan/BatchWriteItem)
- [x] EC2 배포 후 실제 서버에 대해 8단계 smoke test(로그인, 환자등록, 배정, 조회, 카카오 신원확인 등) 전부 통과 — DynamoDB 기반으로 정상 동작 확인, 테스트 오염 데이터 정리 완료
- [x] `get_video` 라우트가 `load_store` 전체 스캔 대신 `get_session_by_id`(GSI Query)를 쓰도록 개선

### Phase 3: KMS 암호화 — ✅ 완료 (2026-08-06)

- [x] 고객관리형 KMS 키 생성(`alias/careflow-patient-data`, key id `64bec6dd-6683-4517-b818-5ae4fa7dc10a`), 키 정책에 root 전체 권한 + `careflow-ec2-bedrock-role`의 Decrypt/Encrypt/GenerateDataKey/DescribeKey 허용
- [x] Phase 2의 DynamoDB 테이블 7개 전체에 SSE-KMS 적용(`SSEType=KMS`, 고객관리형 키 지정) — `UpdateTable`로 전환 후 전부 `Status=ENABLED` 확인
- [x] Phase 1의 S3 버킷을 기존 SSE-S3(AES256)에서 SSE-KMS(`alias/careflow-patient-data`, BucketKeyEnabled)로 교체
- [x] EC2 역할의 IAM 정책(`careflow-kms-usage`)에도 동일 키 사용 권한 명시적으로 추가(키 정책과 이중 문서화)
- [x] 암호화 전환 후 실 서버에 대해 smoke test 8단계 재실행, 전부 통과 확인(전환 중 서비스 중단 없었음)

### Phase 4: IAM 권한 정리 — ✅ 완료 (2026-08-06, 점검 결과 대부분 이미 양호)

- [x] `careflow-ec2-bedrock-role`에 붙은 정책 5개 전체 점검:
  - `careflow-dynamodb-access` — `careflow-*` 테이블+GSI로 한정 (양호)
  - `careflow-kms-usage` — 특정 키 ARN 하나로 한정 (양호)
  - `careflow-s3-video-access` — 특정 버킷 하나로 한정 (양호)
  - `careflow-s3vectors-access` — 특정 버킷 하나로 한정 (양호)
  - `careflow-bedrock-invoke` — `Resource: "*"` **의도적으로 유지** — Bedrock 크로스리전 inference profile(`us.anthropic.claude-haiku-4-5-...`)은 요청이 여러 리전의 실제 파운데이션 모델로 라우팅되므로, 특정 모델 ARN으로 좁히면 라우팅 대상 리전 호출이 막힐 수 있다(AWS 공식 제약). 데모 직전에 실제 동작하는 챗봇 호출을 건드릴 리스크가 있어 현재 상태 유지로 결정
  - Trust Policy — `ec2.amazonaws.com`만 허용 (양호)
- [x] 결론: Bedrock 정책 하나를 제외하면 전부 이미 리소스 ARN으로 스코프된 최소권한 상태 — 추가 조치 불필요

### Phase 5: Cognito 인증 전환 — ✅ 완료 (2026-08-06)

**대상 파일:** `dashboard/cognito_auth.py`(신규), `dashboard/server.py`(로그인 라우트), `tests/test_server.py`

**설계 결정:** 표준 OAuth Hosted UI 리다이렉트 방식이 아니라 **서버사이드 관리자 인증 API**(`AdminInitiateAuth`)를 택함 — 기존 `login.html`의 아이디/비번 폼과 `/api/login` 요청/응답 형식, `session["user"]` 구조, 역할별 화면 분기(`/dashboard` 라우트)를 전혀 건드리지 않고 "인증 검증 방식만 Cognito로 교체"하는 게 목표였기 때문. 리스크가 가장 큰 Phase였는데 이 방식으로 변경 범위를 최소화함.

- [x] User Pool 생성(`us-east-1_nEWekcoxa`), custom 속성 `patient_id`/`patient_ids` 추가, 비밀번호 정책을 기존 데모 비밀번호(`demo1234`, 8자)와 호환되게 설정(대소문자/숫자/특수문자 강제 없음)
- [x] App Client 생성(`5fnfa5s6gckbdcp4mmla7bo0mg`), `ALLOW_ADMIN_USER_PASSWORD_AUTH` 플로우 허용
- [x] 그룹 2개 생성(`doctor`, `patient`)
- [x] 기존 데모 계정 4개(`doctor1`, `patient1`, `patient2`, `patient3`)를 Cognito 사용자로 생성, 영구 비밀번호(`demo1234`) 설정, 그룹 배정, `custom:patient_id`/`custom:patient_ids` 속성 설정 (`.aws-careflow/create_cognito_users.py`, 재실행 가능)
- [x] `dashboard/cognito_auth.py` 신규: `authenticate_user(username, password)` — `AdminInitiateAuth`로 인증 후 `AdminGetUser`(속성)+`AdminListGroupsForUser`(역할) 조회해서 예전 `data_store.authenticate_user()`와 동일한 모양의 dict 반환
- [x] `server.py`의 `/api/login`이 `data_store.authenticate_user` 대신 `cognito_auth.authenticate_user` 호출하도록 교체, 세션 구조는 완전히 동일하게 유지
- [x] 신규 테스트 2개 추가(`test_login_success_sets_session_from_cognito`, `test_login_failure_returns_ok_false`, boto3 Cognito 호출은 `cognito_authenticate_user` 함수 자체를 monkeypatch해서 목업)
- [x] 마이그레이션 중 부수적으로 발견한 회귀 수정: `append_chat_log`의 정렬키 타이브레이커를 `uuid4`(무작위)에서 `time.monotonic_ns()`(단조증가)로 변경 — 같은 timestamp로 연속 저장되는 경우(카카오 일반대화의 사용자발화+봇응답) 순서가 무작위로 뒤바뀌는 문제였음
- [x] pytest 전체 153개 통과(신규 2개 포함)
- [x] EC2 IAM 역할에 `careflow-cognito-access` 정책 추가(해당 User Pool ARN으로 한정, AdminInitiateAuth/AdminGetUser/AdminListGroupsForUser)
- [x] EC2 배포 후 실 서버에서 doctor1/patient1 양쪽 역할로 실제 로그인 테스트 — 세션, `/api/me`, 배정 조회까지 정상 동작 확인. 8단계 smoke test 전체 통과, 오염 데이터 정리 완료

### Phase 6: API Gateway + Lambda — ✅ 완료 (2026-08-06, "방식 A": 경량 라우트만 순수 네이티브 Lambda 전환)

**결정 경위:** 처음엔 Mangum(서드파티 WSGI 어댑터)으로 Flask 앱을 통째로 Lambda에 얹는 방식을 시작했으나, 사용자가 "그냥 AWS 서비스만으로 해"라고 명시적으로 요청 → 순수 Lambda 네이티브 핸들러(프레임워크 어댑터 없음)로 전면 재작업. 이어서 "mediapipe/opencv를 포함한 컨테이너 이미지로 전체 전환(방식 B)" vs "경량 라우트만 Lambda 네이티브 전환, 무거운 2개 라우트는 EC2 유지+API Gateway가 HTTP 프록시(방식 A)"를 비교 제시했고, 사용자가 방식 A를 선택함 — mediapipe가 Lambda 컨테이너에서 실제 동작할지 검증되지 않은 리스크를 피하기 위함.

**대상 파일:** `dashboard/web_session.py`(신규), `dashboard/lambda_utils.py`(신규), `dashboard/lambda_auth.py`/`lambda_patients.py`/`lambda_assignments.py`/`lambda_sessions.py`/`lambda_chat.py`(신규, 5개), `tests/lambda_test_helpers.py`(신규), `tests/test_web_session.py`/`test_lambda_utils.py`/`test_lambda_*.py`(신규, 5개)

- [x] **세션 재설계**: Flask 쿠키 세션은 Lambda의 무상태 실행 모델과 안 맞아서, DynamoDB(`careflow-web-sessions`, PK `session_id`, TTL `expires_at` 8시간)에 서버사이드 세션을 저장하고 쿠키엔 세션ID(`secrets.token_urlsafe(32)`)만 담는 전통적 패턴으로 전환. `dashboard/web_session.py`: `create_session`/`get_session`/`update_session`/`delete_session`
- [x] `dashboard/lambda_utils.py`: API Gateway HTTP API(v2 payload format) 이벤트에서 body/query/path_params/쿠키 파싱, `json_response`(Set-Cookie 헤더 포함)/`redirect_response`/`require_login`(role 체크) 공용 유틸
- [x] 16개 경량 라우트를 5개 Lambda 함수로 그룹화(각각 `event["routeKey"]`로 내부 분기하는 단일 핸들러):
  - `careflow-auth` ← `lambda_auth.py`: `POST /api/login`, `POST /api/logout`, `GET /api/me`
  - `careflow-patients` ← `lambda_patients.py`: `GET/POST /api/patients`, `GET /api/patients/{id}`, `GET /api/hospital-lookup/{unique_id}`, `GET /api/doctor/patients-summary`
  - `careflow-assignments` ← `lambda_assignments.py`: `GET/POST /api/patients/{id}/assignments`
  - `careflow-sessions` ← `lambda_sessions.py`: `GET /api/sessions`, `GET /api/video/{id}`, `GET /api/patients/{id}/sessions`, `GET /api/patients/{id}/stats`
  - `careflow-chat` ← `lambda_chat.py`: `POST /api/chat`, `POST /api/doctor/chat`
  - 정적 파일 서빙 4개(`/`, `/dashboard`, `/doctor/patient/<id>`, `/assets/*`)와 `stretch-reminder` 3개(로컬 subprocess 상태 의존이라 무상태 Lambda와 근본적으로 안 맞음)는 EC2 전용으로 유지, Phase 7(CloudFront)에서 재검토
- [x] 카카오 웹훅(`POST /kakao/skill`)과 영상 업로드(`POST /api/upload-exercise-video`)는 mediapipe/opencv 의존성 때문에 Lambda로 옮기지 않고, API Gateway `HTTP_PROXY` 통합으로 EC2(`https://52-206-206-111.sslip.io`)에 그대로 전달
- [x] 5개 핸들러에 대해 pytest 61개 신규 작성(`test_web_session.py` 7, `test_lambda_utils.py` 16, `test_lambda_auth.py` 6, `test_lambda_patients.py` 15, `test_lambda_assignments.py` 4, `test_lambda_sessions.py` 9, `test_lambda_chat.py` 11 — 합계는 문서 갱신 시점 기준 근사치), 전체 스위트 222개 통과
- [x] **협업자와의 리소스 충돌 발견 및 회피**: 협업자가 이미 별도로 `CareFlow-Lambda-Role`(대문자)과 `CareFlow-*` DynamoDB 테이블, 별도 Cognito User Pool(`us-east-1_5NS1dVpbR`)을 만들어둔 것을 발견. 협업자 리소스는 건드리지 않고, 이번에 만든 소문자 `careflow-*` 리소스 세트를 가리키는 새 IAM 역할(`careflow-lambda-exec-role`)을 별도로 생성해서 충돌 회피
- [x] IAM 역할(`careflow-lambda-exec-role`)에 DynamoDB(`careflow-*`), S3(영상 버킷), Bedrock, Cognito(`us-east-1_nEWekcoxa` 한정), S3 Vectors, KMS 권한 부여
- [x] 5개 Lambda 함수 zip 배포(Python 3.12, `boto3`는 런타임 기본 포함이라 의존성 추가 불필요). 각 zip은 공통 파일(`lambda_utils.py`/`web_session.py`/`data_store.py`/`exercise_library.py`) + 함수별 전용 파일만 포함해서 용량 최소화(10~13KB/함수)
- [x] API Gateway HTTP API 생성(`i1ic80bfke`, `https://i1ic80bfke.execute-api.us-east-1.amazonaws.com`), 5개 Lambda 통합 + EC2행 HTTP_PROXY 통합 2개, 18개 라우트 전부 연결, `$default` 스테이지 auto-deploy
- [x] 겪은 이슈: `add-permission`(API Gateway가 Lambda를 호출할 권한)이 최초 스크립트에서 조용히 실패해서 전체가 500 에러 — CloudWatch 로그에 실행 흔적이 없는 것으로 진단, 5개 함수에 수동으로 재부여해서 해결
- [x] `smoke_test_apigw.py`로 API Gateway 엔드포인트 전체 흐름(로그인 전 401 → Cognito 로그인 → `/api/me` → 환자목록 → 환자등록 → 배정 → 배정조회 → 세션조회 → 통계 → 환자챗봇(Bedrock) → 카카오웹훅(EC2 프록시)) 11단계 전부 통과
- [x] 기존 EC2 직접 접속용 `smoke_test.py`도 8단계 병행 재실행해서 통과 — API Gateway와 EC2 직접 접속 두 경로가 동시에 정상 작동함을 확인(방식 A의 하이브리드 구조가 실제로 성립)
- [x] 테스트로 생성된 오염 데이터(환자 2명, 카카오 연동) 정리, 환자 5명 원상복구 확인

### Phase 7: S3 + CloudFront 프론트엔드 — ✅ 완료 (2026-08-06)

**대상 파일:** `dashboard/login.html`/`doctor.html`/`patient.html`/`patient-detail.html`(라우팅 로직), `dashboard/server.py`(새 정적 라우트 + 하위호환 리다이렉트)

**설계 결정:** CloudFront 도메인과 API Gateway 도메인을 분리하고 CORS로 연결하는 대신, **CloudFront 하나의 배포 안에 오리진 2개(S3+API Gateway)를 두고 경로 기반으로 라우팅**하는 방식을 택함 — `/api/*`, `/kakao/*`는 API Gateway 오리진으로, 나머지는 S3 오리진으로 보내서 브라우저 입장에서는 완전히 동일 출처(같은 CloudFront 도메인)로 보이게 함. CORS 설정 자체가 필요 없어지고, 쿠키 기반 세션(Phase 6에서 만든 DynamoDB 세션)도 그대로 동작함.

- [x] **서버사이드 라우팅을 클라이언트 JS로 전환**: 기존엔 Flask가 세션을 보고 `/dashboard` 요청에 `doctor.html`/`patient.html` 중 하나를 골라 내려줬음(S3 정적 호스팅에서는 요청마다 파일을 골라줄 서버가 없어 불가능). `login.html`이 로그인 응답의 `role` 값으로 `/doctor.html` 또는 `/patient.html`로 직접 리다이렉트하도록 변경. `doctor.html`의 환자 카드 클릭도 경로 파라미터(`/doctor/patient/<id>`) 대신 쿼리스트링(`/patient-detail.html?id=<id>`)으로 변경 — S3는 동적 경로를 못 받으므로 고정 파일명 + 쿼리스트링으로 데이터를 전달. `patient-detail.html`은 `URLSearchParams`로 `id`를 읽도록 수정. 모든 페이지의 브랜드 링크(`Care Flow` 로고 클릭)도 절대경로로 갱신
- [x] `dashboard/server.py`에 `/doctor.html`, `/patient.html`, `/patient-detail.html` 신규 라우트 추가(정적 파일 서빙, EC2 직접 접속 시 하위호환용) — 인증 체크는 각 HTML의 클라이언트 스크립트가 `/api/me` 호출로 담당하고 서버는 파일만 서빙
- [x] 기존 `/dashboard`, `/doctor/patient/<id>` 라우트는 삭제하지 않고 302 리다이렉트로 유지(북마크 등 하위호환)
- [x] S3 버킷 생성(`careflow-frontend-769456250598`), 퍼블릭 액세스 완전 차단, SSE-S3 기본 암호화(정적 파일이라 KMS 대상인 환자데이터와 무관 — Phase 3의 고객관리형 키는 DynamoDB/영상 버킷에 한정 유지)
- [x] 정적 파일 업로드: `login.html`→`index.html`(및 `login.html`로도 동일 업로드), `doctor.html`, `patient.html`, `patient-detail.html`, `assets/*`(로고+아바타 이미지 4개)
- [x] CloudFront Origin Access Control(`E2V55F7U5IQ0CB`) 생성, S3 버킷 정책에서 해당 CloudFront 배포의 서비스 프린시펄만 `GetObject` 허용(버킷 자체는 완전 비공개)
- [x] CloudFront 배포 생성(`E166HQTQZXCACD`, `d2kp7na67cllm8.cloudfront.net`):
  - 기본 동작: S3 오리진, `Managed-CachingOptimized` 정책
  - `/api/*`, `/kakao/*` 동작: API Gateway(`i1ic80bfke`) 오리진, `Managed-CachingDisabled`(세션/로그인 등 캐싱되면 안 되는 요청이라 필수) + `Managed-AllViewerExceptHostHeader`(Host 헤더는 API Gateway 도메인으로 자동 설정되게 함)
- [x] pytest 전체 222개 재실행, 회귀 없음 확인
- [x] EC2에 갱신된 `server.py`+HTML 파일 배포(tar+scp+ssh 방식, `rsync` 미설치 확인 후 `cp -r`로 대체)
- [x] EC2 직접 접속 8단계 smoke test 통과 + 신규 라우트 5개(`/doctor.html`, `/patient.html`, `/patient-detail.html` 200, `/dashboard`/`/doctor/patient/<id>` 302 리다이렉트) 개별 확인
- [x] CloudFront 도메인 하나로 전체 흐름 13단계 smoke test(`smoke_test_cloudfront.py`) 전부 통과: 정적 파일 4개(S3 오리진), 정적 자산(로고), 로그인 전 401, Cognito 로그인, 세션 유지(쿠키가 CloudFront를 통과해도 유효), 환자 목록/등록/배정(API Gateway 오리진, 쓰기 요청도 캐싱 없이 정상 통과), 환자 챗봇(Bedrock), 카카오 웹훅(EC2 프록시)
- [x] 테스트로 생성된 오염 데이터 정리, 환자 5명 원상복구 확인

### Phase 8: Bedrock Knowledge Bases (RAG) — 대기 중

- [ ] 사용자가 문서 전달하면 착수
- [ ] S3에 문서 버킷 생성 → Knowledge Base 데이터 소스로 연결 → 임베딩 모델(Titan Embed v2) 지정 → 벡터 스토어(OpenSearch Serverless 자동 생성 또는 기존 S3 Vectors 연동 가능 여부 확인)
- [ ] 기존 병원 정보 RAG(S3 Vectors, `dashboard/hospital_rag.py`)와의 관계 결정 필요: 완전 대체 / 병행(용도 분리 — 병원 EMR 조회는 지금처럼 정확매칭 유지, 새 문서 기반 RAG는 KB로) 중 어느 쪽인지 사용자 확인 필요
- [ ] 주치의 챗봇(`/api/doctor/chat`)이 KB를 `RetrieveAndGenerate` API로 호출하도록 컨텍스트 빌드 로직 교체

## 진행 방식

이 문서는 계획만 정리한 것이고, 아직 어떤 Phase도 착수하지 않았다. 다음 지시를 주시면 Phase 1부터 순서대로 시작한다. 각 Phase 완료 시:
1. 관련 pytest 통과 확인
2. 실 배포 환경(EC2, 추후 API Gateway)에서 smoke test로 검증
3. 이 문서의 체크박스 갱신
4. 다음 Phase 착수 전 간단히 보고

시간이 부족해 중간에 멈추면, 그 시점까지 완료된 Phase는 안전하게 동작하는 상태로 남고 이후 Phase는 다음 기회로 미룬다.
