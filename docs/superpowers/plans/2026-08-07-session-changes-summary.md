# 세션 변경 사항 정리 (2026-08-07 push 기준)

데모 영상 촬영 준비 과정에서 이뤄진 변경 사항 정리. `git diff --stat` 기준 15개 파일, +1859/-296줄.

## 1. 프론트엔드 병합 (CareFlow_final → AWS 버전)

- `dashboard/doctor.html`, `dashboard/mypage.html`(신규) — 협업자의 새 디자인을 가져오되, 데모용 setTimeout 응답 대신 실제 `/api/doctor/chat`(Bedrock) 연결 로직은 그대로 유지.

## 2. 운동 라이브러리 전면 교체 (8종 → 18종)

- `dashboard/exercise_library.py`, `dashboard/patient.html`, `dashboard/patient-detail.html` — 무릎/어깨 × 급성기/아급성기/만성기 × 3개씩, 총 18개 임상 운동 프로토콜로 교체 (강도/진행시간/횟수/세트/영상 링크 포함).
- `dashboard/patient-detail.html` — 운동 배정 탭에 부위(무릎/어깨)·단계(급성기/아급성기/만성기) 필터 토글 추가.
- `main.py` — `build_trackers()`가 여전히 옛 8종 트래커 매핑만 갖고 있어서 새 운동 9~18번 제출 시 500 에러가 나던 버그 수정. 18개 전부 최선 매칭 트래커로 연결하고, 어떤 게 실제로 정확한 매칭인지(미니 스쿼트, 중량 스쿼트, 하지 직거상, 벽 타기, 오버헤드 프레스)와 근사치인지 주석으로 명시.

## 3. 임상 정보(Clinical Baseline) 스키마 재설계

- `dashboard/data_store.py` — `generate_clinical_baseline()` 신규: 진단명/부위로 카테고리 판단 후 발병일·수술일자·주치의 절대 금기사항·안정시/활동시 통증 척도(VAS)·굴곡·신전 목표(ROM)·나이·성별·키·체중·골격근량(BMI 역산)을 자동 생성. `update_patient_clinical()` 신규.
- `dashboard/server.py`, `dashboard/lambda_patients.py` — `GET/POST /api/patients/{id}/clinical` 라우트 추가.
- `dashboard/patient-detail.html` — 임상정보 탭 필드 전면 재구성(병원 연동 데이터는 잠금, "다음 내원일"과 "심리 상태 및 회복 의지"만 주치의가 직접 입력).

## 4. 챗봇 로그 / 문진 실연동

- `dashboard/server.py`, `dashboard/lambda_patients.py` — `GET /api/patients/{id}/chat-logs` 추가.
- `dashboard/server.py`, `dashboard/lambda_chat.py` — `GET /api/motivation`(오늘의 응원 메시지), `POST /api/patients/{id}/survey`(운동 후 문진 — 카카오톡과 동일한 discomfort/fatigue/memo 문항, 같은 `chat_logs` 저장 형태) 추가.
- `dashboard/patient.html` — 오늘 배정 운동을 모두 완료하면 챗봇 아이콘에 펄스 애니메이션 + **빨간 알림 점**이 뜨고, 클릭하면 축하 메시지 후 카카오톡과 동일한 운동 후 문진이 이어짐. 문진 제출 시 실제 API로 저장.
- `dashboard/patient-detail.html` — "챗봇 로그"/"챗봇 요약" 탭을 가짜 데이터 생성기에서 실제 `chat_logs` API 기반으로 전면 교체. "문진 추이" 꺾은선 그래프도 하드코딩된 가짜 수치 대신 실제 문진 응답(컨디션/통증/수면/불편감/피로도)을 집계하도록 재작성 — 데이터가 없으면 "제출된 문진 데이터가 없습니다"로 정직하게 표시.

## 5. 캐릭터 성장 단계 계산 방식 변경

- `dashboard/patient.html` — 기존 "최근 7일 이동평균" 방식은 등록 첫날 100% 완료 시 바로 최고 단계로 점프하는 문제가 있어, **등록일 ~ 다음 내원일까지의 고정 기간** 대비 누적 달성률로 변경 (25%/50%/75% 구간마다 씨앗 → 성장). `data_store.py`에 `next_visit_date` 필드 추가.

## 6. 히스토리 캘린더 개선

- `dashboard/patient.html` — "나의 히스토리"에서 세션 기록이 아예 없는 날(오늘 포함)도 배정된 운동이 있으면 무조건 "미완료"로 표시하도록 수정(기존엔 세션이 하나도 없으면 아무 표시도 안 됐음).
- `dashboard/patient-detail.html` — 주치의용 히스토리 캘린더에 발병일/수술일/치료 시작일 마커(색상 태그 + 범례) 추가.

## 7. 영상 분석 — 쉬는 시간 제거 편집본 (원본과 비교 재생)

- `video_analyzer.py` — `trim_video()`, `keep_ranges_from_sets()` 신규. 반복 이벤트 간 간격이 4초(`DEFAULT_REST_GAP_SECONDS`) 이상이면 세트 경계로 판단하던 기존 로직(`_split_into_sets`)의 `sets` 구간(앞뒤 1초 패딩)만 남기고 나머지 프레임은 잘라낸 webm(VP8)을 생성.
- `dashboard/server.py` — 영상 업로드 분석 후 세트가 있으면 편집본을 만들어 S3에 함께 업로드, 세션에 `trimmed_video_path` 저장. `GET /api/video/{id}?variant=trimmed`로 편집본 재생 지원.
- `dashboard/lambda_sessions.py` — 동일하게 `variant=trimmed` 쿼리 파라미터 지원.
- `dashboard/patient-detail.html` — 영상 탭에서 원본과 AI 편집본을 나란히 재생하고, 제거된 쉬는 시간 총합을 텍스트로 표시.

## 8. 테스트

- `tests/test_server.py`, `test_lambda_patients.py`, `test_lambda_chat.py`, `test_kakao_skill.py` — 위 기능들에 대한 테스트 추가/수정. 특히 영상 편집본 관련: 성공/편집 스킵(세트 없음)/편집 실패 시에도 세션 저장은 유지되는지 3가지 케이스, `?variant=trimmed` 재생 라우트 테스트 추가.

## 데이터 정리 (DynamoDB 직접 수정, 코드 변경 아님)

- 홍은결(52445): 미래 날짜(2026-08-31)로 잘못 들어간 세션 삭제("마지막 활동 -25일 전" 버그 원인), 새로 배정한 운동에 남아있던 오늘 날짜 가짜 완료 세션 2건 삭제.
- 장소율(83862): 발병일/수술일자를 최근 날짜로, 치료 시작일(2026-08-07)을 새 필드로 추가.
