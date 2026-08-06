# Care Flow — AWS 마이그레이션 완료 보고서

> 이 문서는 `2026-08-06-aws-full-service-migration.md`(Phase별 상세 작업 로그)를 바탕으로,
> 전체 작업을 한눈에 볼 수 있게 정리한 요약 문서다. 세부 구현 내역이나 겪은 이슈의 원문은
> 원본 계획 문서를 참고할 것.

## 배경

사용자 요청 10개 항목("일단은 다 만들자", 시간 제약 하루):

1. 인증 — Cognito
2. 데이터 저장 — DynamoDB
3. 영상 저장 — S3
4. 프론트엔드 배포 — S3 + CloudFront
5. 백엔드 — API Gateway + Lambda
6. AI 챗봇 — Bedrock 연결
7. RAG — Bedrock Knowledge Bases (문서 준비되면 착수)
8. 환자 데이터 암호화 — KMS
9. 서비스 간 연동 확인 + IAM 권한 정리
10. 카카오톡 API 연동 확인

착수 전 확인 결과 6번(Bedrock 챗봇)과 10번(카카오 연동)은 이미 구현되어 있었음 — 코드 작성이
아니라 확인만 필요했던 항목. 나머지 7개(1~5, 8~9)를 Phase 1~7로 나눠 순서대로 진행했고,
7번(Knowledge Bases RAG)은 사용자가 문서를 준비하는 대로 착수하기로 하고 대기 중.

## 최종 아키텍처

```
                         카카오톡 사용자                    웹 사용자(의사/환자)
                              │                                  │
                              │ 웹훅                    HTTPS     │
                              ▼                                  ▼
                                                        CloudFront (d2kp7na67cllm8.cloudfront.net)
                              │                                  │
                              │                         ┌────────┴────────┐
                              │                         │                 │
                              ▼                         ▼                 ▼
                    ┌──────────────────────────────────────────┐   S3(정적 프론트엔드)
                    │     API Gateway (i1ic80bfke, HTTP API)     │   careflow-frontend-*
                    └──────────────────────────────────────────┘   (OAC로만 접근)
                         │                              │
              경량 라우트 16개                  카카오웹훅 + 영상업로드
                         ▼                              ▼
              ┌────────────────────┐          ┌──────────────────────┐
              │  Lambda x5 (네이티브) │          │   EC2 (nginx+gunicorn) │
              │ auth/patients/       │          │   Flask + mediapipe    │
              │ assignments/sessions/│          │  (카카오 상태머신,      │
              │ chat                 │          │   영상 분석)            │
              └────────┬─────────────┘          └───────────┬───────────┘
                       │                                     │
        ┌──────────────┼─────────────────┐                   │
        ▼              ▼                 ▼                   │
   Cognito         DynamoDB           Bedrock  ◀──────────────┘
 (User Pool,      (8개 테이블,       (Claude Haiku
  인증)            SSE-KMS)           챗봇)
                       │
                       ▼
                  S3(운동 영상, SSE-KMS)

         KMS(고객관리형 키) ── DynamoDB 8개 테이블 + 영상 S3 버킷 암호화
         IAM ── EC2 역할 / Lambda 역할, 리소스별 최소권한
```

## Phase별 작업 요약

| Phase | 내용 | 상태 |
|---|---|---|
| 1 | S3 영상 저장 | 완료 |
| 2 | DynamoDB 마이그레이션 | 완료 |
| 3 | KMS 암호화 | 완료 |
| 4 | IAM 권한 정리 | 완료 |
| 5 | Cognito 인증 전환 | 완료 |
| 6 | API Gateway + Lambda | 완료 |
| 7 | S3 + CloudFront 프론트엔드 | 완료 |
| 8 | Bedrock Knowledge Bases(RAG) | 대기 (문서 준비 중) |

### Phase 1 — S3 영상 저장

- 운동 영상을 EC2 로컬 디스크(`dashboard/recordings/`) 대신 S3 버킷(`careflow-exercise-videos-769456250598`)에 저장
- `dashboard/video_storage.py` 신규: 업로드, presigned URL 발급(재생용, 1시간 유효)
- 영상 조회 API(`/api/video/<id>`)는 서버가 직접 스트리밍하지 않고 302 리다이렉트로 처리

### Phase 2 — DynamoDB 마이그레이션

- 단일 JSON 파일(`store.json`) 구조를 DynamoDB 테이블 7개로 전환: `careflow-users`, `patients`, `assignments`, `sessions`, `chat-logs`, `kakao-sessions`, `video-jobs`
- `dashboard/data_store.py` 전체 재작성. 기존 함수 시그니처는 유지해서 호출부(`server.py`, `kakao_skill.py`) 변경 최소화
- 테스트는 `moto`로 가상 DynamoDB를 띄워 격리(`tests/conftest.py`)
- 기존 데모 데이터(사용자 4명, 환자 5명, 배정 14건, 세션 16건) 그대로 이관

### Phase 3 — KMS 암호화

- 고객관리형 키(`alias/careflow-patient-data`) 생성
- DynamoDB 7개 테이블 + S3 영상 버킷에 SSE-KMS 적용(기존 SSE-S3에서 전환)

### Phase 4 — IAM 권한 정리

- 기존 EC2 역할(`careflow-ec2-bedrock-role`)의 정책 5개 점검. 대부분 이미 리소스 ARN으로 스코프된 최소권한 상태
- Bedrock 정책만 `Resource: "*"` 유지 — 크로스리전 inference profile 특성상 특정 모델 ARN으로 좁히면 라우팅이 막힐 수 있어 의도적으로 유지

### Phase 5 — Cognito 인증 전환

- User Pool(`us-east-1_nEWekcoxa`) 생성, 그룹 `doctor`/`patient`
- 기존 DynamoDB 평문 비밀번호 비교를 Cognito `AdminInitiateAuth`로 교체(`dashboard/cognito_auth.py`)
- OAuth Hosted UI 리다이렉트가 아니라 서버사이드 관리자 인증 API를 써서 기존 로그인 폼/세션 구조를 그대로 유지
- 기존 데모 계정 4개(`doctor1`, `patient1~3`) Cognito로 이관

### Phase 6 — API Gateway + Lambda ("방식 A")

- 처음에 Mangum(WSGI 어댑터)으로 Flask 전체를 얹으려 했으나, "AWS 서비스만으로 하자"는 요청에 따라 순수 Lambda 네이티브 핸들러로 전환
- mediapipe/opencv가 포함된 무거운 라우트(카카오 웹훅, 영상 업로드)는 Lambda 컨테이너 이전 리스크가 커서 EC2에 유지하고, API Gateway가 HTTP 프록시로 그대로 전달(**방식 A**, 컨테이너 이미지 전체 이전 방식인 방식 B는 검토 후 기각)
- 세션은 Flask 쿠키 세션 대신 DynamoDB 서버사이드 세션(`careflow-web-sessions`)으로 전환 — 쿠키엔 세션ID만 저장(Lambda 무상태 모델과 호환)
- 경량 라우트 16개를 5개 Lambda 함수로 그룹화: `careflow-auth`, `patients`, `assignments`, `sessions`, `chat`
- API Gateway HTTP API(`i1ic80bfke`) 생성, 5개 Lambda 통합 + EC2행 프록시 통합(카카오/영상업로드) 구성
- 협업자가 별도로 만들어둔 리소스(대문자 `CareFlow-*` 테이블, 별도 IAM 역할, 별도 Cognito 풀)를 발견 — 건드리지 않고 소문자 리소스 세트로 병행 진행

### Phase 7 — S3 + CloudFront 프론트엔드

- 정적 파일(`login.html`→`index.html`, `doctor.html`, `patient.html`, `patient-detail.html`, `assets/*`)을 S3 버킷(`careflow-frontend-769456250598`, 비공개)에 업로드
- CloudFront 배포(`d2kp7na67cllm8.cloudfront.net`) 생성 — 오리진 2개(S3 + API Gateway)를 하나의 배포에 두고 경로 기반으로 라우팅(`/api/*`, `/kakao/*`는 API Gateway로, 나머지는 S3로) — CORS 설정 없이 완전히 동일 출처로 동작
- 서버사이드 역할 분기(`/dashboard`가 세션 보고 다른 HTML을 골라주던 방식)를 클라이언트 JS 라우팅으로 전환: 로그인 응답의 role로 `/doctor.html` 또는 `/patient.html`로 직접 이동, 환자 상세 페이지는 경로 파라미터 대신 쿼리스트링(`?id=`)으로 전달
- 기존 EC2 경로(`/dashboard`, `/doctor/patient/<id>`)는 302 리다이렉트로 하위호환 유지

### Phase 8 — Bedrock Knowledge Bases (RAG) — 대기 중

- 사용자가 참고 문서를 준비하는 대로 착수
- 별도로 논의된 내용: "환자 개인의 문진/세션 데이터로 답변"은 Knowledge Base(정적 문서 벡터검색) 대상이 아니라, DynamoDB 직접 조회 + 프롬프트 컨텍스트 확장으로 처리해야 하는 부분 — 향후 별도 작업으로 분리

## 종합 기능 테스트

Phase 1~7 완료 후 전체 시스템을 3가지 접근 경로로 병행 검증:

- **EC2 직접 접속**: 로그인, 환자 등록/배정, 카카오 신원확인 등 8단계 — 통과
- **API Gateway 엔드포인트**: 로그인, 세션 유지, 환자 CRUD, 챗봇, 카카오 프록시 등 11단계 — 통과
- **CloudFront 도메인**: 정적 파일 서빙 + API 전체 흐름 13단계 — 통과

추가로 스모크 테스트가 다루지 못한 부분을 실제 데이터로 심화 검증:

- 영상 업로드 파이프라인 end-to-end(분석 → S3 저장 → DynamoDB 세션 기록)
- 카카오 문진 상태머신 전체 사이클(신원확인 → 운동 전 문진 → 운동 진행 → 운동 후 문진 → 요약), 실제 DynamoDB 저장 확인
- 주치의 챗봇의 특정 환자 질의 + 권한 체크(담당 아닌 환자 질의 시 403)
- 통계 API 세부 필드(주간/월간/출석률) 정확성

pytest 전체 스위트 222개는 각 Phase 완료 시마다, 그리고 최종적으로 회귀 없이 통과.

## 테스트로 발견되어 수정한 버그

**환자 등록 후 재로그인하면 목록에서 사라지는 문제**

- 원인: 로그인 시 주치의의 담당 환자 목록(`patient_ids`)을 Cognito 커스텀 속성에서 읽어오는데, 환자 등록 API는 DynamoDB만 갱신하고 Cognito는 갱신하지 않아 두 저장소가 어긋남. 등록 직후엔 세션 캐시로 보이다가 재로그인하면 Cognito의 예전 값으로 되돌아감
- 수정: `patient_ids`는 항상 DynamoDB에서 조회하도록 변경(Cognito는 인증만 담당, 가변 비즈니스 데이터는 DynamoDB가 진실의 소스) — `dashboard/data_store.py`의 `get_user_patient_ids()` 신규, `dashboard/cognito_auth.py`가 이를 사용
- EC2 + Lambda 5개 재배포 후 실제 시나리오(등록→로그아웃→재로그인)로 재현 검증

**카메라 실시간 인식 피드백 부재 (기능 추가, 버그는 아니었음)**

- 기존엔 촬영 화면이 카메라 프리뷰만 보여주고, 실제 관절 인식은 촬영 종료 후 서버가 영상을 통째로 분석하는 사후 처리 방식이라 사용자가 촬영 중에 "인식되고 있는지" 알 방법이 없었음
- MediaPipe Tasks Vision(JS, WASM)을 브라우저에 추가해서 프리뷰 위에 실시간 스켈레톤 오버레이 + 인식 상태 표시(`🟢 인식되고 있어요` / `🔴 인식이 안 돼요`) 추가
- 서버의 최종 반복수/목표달성 판정 로직과는 완전히 분리된 별도 경로 — 브라우저 쪽은 시각 피드백 전용, 모델/CDN 로딩 실패해도 촬영 흐름을 막지 않음

## 보류/미착수 사항

- **Phase 8(Knowledge Bases RAG)**: 문서 준비 대기 중
- **Git push**: 로컬 커밋은 계속 쌓아왔으나, GitHub `origin/master`에 협업자가 웹 UI로 올린 커밋(구버전 `data_store.py`/`server.py` 포함)과 충돌 상태라 push는 보류 중. AWS 서비스 전환이 다 끝난 뒤 협업자와 병합 방법 재논의 필요(새 파일은 보존, 옛 버전 백엔드 파일은 폐기 방향)
- **협업자 리소스와의 통합**: 현재 소문자(`careflow-*`)와 협업자의 대문자(`CareFlow-*`) 리소스 두 세트가 별개로 존재. 아직 조율/병합 안 됨

## 주요 리소스 목록

| 구분 | 값 |
|---|---|
| AWS 계정 | `769456250598`, 리전 `us-east-1` |
| EC2 | `52.206.206.111` (`https://52-206-206-111.sslip.io`) |
| API Gateway | `i1ic80bfke` (`https://i1ic80bfke.execute-api.us-east-1.amazonaws.com`) |
| CloudFront | `E166HQTQZXCACD` (`https://d2kp7na67cllm8.cloudfront.net`) |
| Cognito User Pool | `us-east-1_nEWekcoxa` |
| S3 (영상) | `careflow-exercise-videos-769456250598` |
| S3 (프론트엔드) | `careflow-frontend-769456250598` |
| KMS | `alias/careflow-patient-data` |
| DynamoDB | `careflow-users/patients/assignments/sessions/chat-logs/kakao-sessions/video-jobs/web-sessions` (8개) |
| Lambda | `careflow-auth/patients/assignments/sessions/chat` (5개) |

## 관련 문서

- 상세 작업 로그: `docs/superpowers/plans/2026-08-06-aws-full-service-migration.md`
- 아키텍처 다이어그램(완성본): `docs/superpowers/architecture-diagram.md`(Mermaid), `docs/superpowers/architecture-diagram.drawio`(draw.io)
- 카카오/백엔드 브레인스토밍 원본: `docs/superpowers/specs/2026-08-05-kakao-and-backend-finish-design.md`
