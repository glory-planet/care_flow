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
| 7 | S3 + CloudFront 프론트엔드 | 5, 6이 끝나야 "서버 없는 정적 사이트 + API"가 실제로 성립 | 중간 — 실패해도 EC2가 그대로 있으면 폴백 가능(EC2를 남겨두는 경우) |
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

### Phase 5: Cognito 인증 전환

**대상 파일:** `dashboard/server.py`(로그인/세션 검증 전체), `dashboard/data_store.py`(`authenticate_user` 대체), 모든 HTML 파일의 로그인 흐름

- [ ] Cognito User Pool 생성, 그룹 2개(`doctor`, `patient`)
- [ ] 기존 데모 계정(`doctor1`, `patient1`, `patient2`, `patient3`)을 Cognito 사용자로 이관, 비밀번호 재설정 또는 임시 비밀번호 발급
- [ ] 로그인 흐름을 Cognito Hosted UI 또는 SDK 기반으로 교체 — 로그인 성공 시 ID 토큰을 받아 role(그룹 클레임)과 `patient_id`(커스텀 속성)를 클라이언트가 저장
- [ ] 서버(또는 API Gateway 오서라이저)는 매 요청마다 이 토큰을 검증
- [ ] **병행 운영 기간 필수**: Cognito 전환 중 기존 세션 로그인이 완전히 끊기지 않도록, 전환 완료 후 검증까지 마칠 때까지는 EC2+Flask 세션 로그인 경로를 즉시 삭제하지 않는다

### Phase 6: API Gateway + Lambda

**대상:** `dashboard/server.py`의 라우트 20개 전부

- [ ] 라우트를 기능 단위로 그룹화해서 Lambda 함수로 분리(예: `auth`, `patients`, `assignments`, `sessions`, `chat`, `kakao_skill`, `video_upload` 등) — 함수당 필요한 IAM 권한이 다르므로 그룹화가 Phase 4의 최소권한 원칙과 직결됨
- [ ] Flask 라우트 로직을 각 Lambda 핸들러로 이식(Flask의 `request`/`jsonify`를 API Gateway 이벤트/응답 형식으로 변환하는 어댑터 필요 — `aws-wsgi` 같은 라이브러리로 기존 Flask 앱을 통째로 Lambda에 얹는 방법도 검토 가능, 이 경우 개별 라우트 이식보다 리스크가 낮음)
- [ ] API Gateway에 Cognito 오서라이저 연결
- [ ] 카카오 웹훅(`/kakao/skill`)은 오서라이저 없이 공개 엔드포인트로 유지(카카오가 Cognito 토큰을 보낼 수 없음)
- [ ] 영상 업로드(`/api/upload-exercise-video`)는 Lambda의 payload 크기 제한(6MB 동기 호출 기준)에 걸릴 수 있음 — S3 presigned URL 방식으로 클라이언트가 S3에 직접 업로드하고 Lambda는 메타데이터만 받는 구조로 재설계 필요할 가능성 높음

**리스크 경고:** Flask 앱을 그대로 Lambda에 얹는 방식(`aws-wsgi`/`Zappa`/`Mangum` 등 어댑터)이 개별 라우트를 하나씩 새 Lambda 핸들러로 재작성하는 것보다 하루 안에 끝낼 확률이 훨씬 높다. 완전한 "서버리스 네이티브" 구조는 아니지만, 시간 제약상 이 방식을 권장한다.

### Phase 7: S3 + CloudFront 프론트엔드

**대상 파일:** `dashboard/*.html` 전체

- [ ] 정적 파일(`login.html`, `doctor.html`, `patient.html`, `patient-detail.html`, `assets/*`)을 S3 버킷에 업로드, 정적 웹사이트 호스팅 비활성화하고 CloudFront Origin Access Control로만 접근하도록 설정(버킷 자체는 비공개)
- [ ] CloudFront 배포 생성, 커스텀 도메인/HTTPS는 기존 EC2용 인증서 재사용 여부 확인
- [ ] 서버사이드 라우팅(`/dashboard`가 role에 따라 다른 HTML을 반환하던 것)을 클라이언트 JS로 전환 — 로그인 후 Cognito 토큰의 role 클레임을 읽어서 `location.href`로 분기
- [ ] API 호출 경로를 CloudFront 뒤의 API Gateway 도메인으로 갱신(CORS 설정 필요 — CloudFront 도메인과 API Gateway 도메인이 다르면 브라우저가 차단함)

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
