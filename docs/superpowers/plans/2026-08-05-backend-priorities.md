# Care Flow 백엔드 정리 및 확장 — 우선순위 기획 문서

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement Phase 1 task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** FE(`dashboard/*.html`)가 실제로 호출하는 API를 기준으로 백엔드 갭을 메우고, FE에 하드코딩된 가짜 AI 요약/챗봇 응답을 실제 서버 로직으로 교체한다.

**Architecture:** 기존 Flask 단일 앱(`dashboard/server.py`) + JSON 파일 저장소(`dashboard/data/store.json`) 구조를 그대로 유지한다. 새 DB나 새 서버는 도입하지 않는다.

**Tech Stack:** Flask, `dashboard/data_store.py`의 JSON 저장소 함수, pytest (`tests/test_server.py` 패턴 재사용).

## Global Constraints

- 저장소는 `dashboard/data/store.json` 하나뿐이다 (별도 `patients.json`, DB 없음) — `dashboard/data_store.py:4`
- 인증은 세션 기반, 역할은 `doctor`/`patient` 두 가지뿐이다 — `dashboard/server.py:82-97`
- 모든 신규 API는 기존 테스트 픽스처 패턴(`tests/test_server.py:12-18`, `tmp_path` + `monkeypatch`로 `STORE_PATH` 격리)을 따른다.
- FE가 실제로 호출하지 않는 엔드포인트는 새로 만들지 않는다 — 아래 "FE 실사용 API 감사" 참고.

---

## FE 실사용 API 감사 (2026-08-05 기준 grep 결과)

FE 4개 파일(`login.html`, `doctor.html`, `patient.html`, `patient-detail.html`) 전체에서 `fetch(` 호출을 전수 조사한 결과:

**FE가 실제로 호출하는 것 (전부 백엔드에 이미 있음):**
`/api/login`, `/api/logout`, `/api/me`, `/api/doctor/patients-summary`, `/api/patients/<id>`, `/api/patients/<id>/sessions`, `/api/patients/<id>/assignments` (GET/POST), `/api/start-exercise`, `/api/video/<session_id>`

**백엔드엔 있는데 FE는 아무도 호출 안 함 (죽은 코드 후보):**
- `/api/verify-pin` — PIN 확인 로직 자체가 로그인 방식으로 대체된 것으로 보임 (`login.html`이 PIN이 아니라 아이디/비번 사용)
- `/api/assignments` (전역, patient_id 없는 버전) — `/api/patients/<id>/assignments`로 대체된 것으로 보임
- `/api/patients/<id>/stats` — 만들어져 있지만 아무도 안 부름. 대신 `patient-detail.html`이 세션/배정 원본 데이터를 받아 **JS에서 직접 재계산**하고 있음 (아래 Phase 1 참고)
- `/api/stretch-reminder/{status,start,stop}` — 대시보드 화면에 토글 UI가 없음. `stretch_reminder.py`는 실제로 존재하는 앱이라 완전히 죽은 기능은 아니고, "FE 연결이 안 된 상태"

**FE엔 UI가 있는데 백엔드가 아예 없음 (지금까지 전부 하드코딩):**
- 챗봇 (`patient.html:574-591`, `doctor.html`, `patient-detail.html`) — `sendMessage()`가 랜덤 응답 배열에서 고르거나(patient) 완전 미구현. 실제 LLM 호출 없음.
- AI 종합 요약 (`patient-detail.html:482-487`) — 클라이언트에서 출석률/달성률 직접 계산 후 문자열 템플릿으로 조립. 서버 왕복 없음.
- 챗봇 요약 (`patient-detail.html:490-497`) — **완전히 하드코딩된 고정 문자열.** 실제 대화 로그도 없고 요약 로직도 없음.
- 영상 요약 (`patient-detail.html:500-502`) — 세션 개수만 세고 나머지는 하드코딩 문장.
- 문진(설문) 요약/그래프 — 실제 문진 데이터를 받는 입력 경로가 어디에도 없음 (카톡이든 웹이든). `renderSurveyChart`가 무엇을 그리는지도 데이터 출처 확인 필요.

---

## 우선순위

| 순위 | 항목 | 이유 | 블로커 |
|---|---|---|---|
| **P0** | `patient-detail.html`의 출석률/달성률 중복 계산 제거 → 기존 `/api/patients/<id>/stats` 연결 | 이미 만들어진 엔드포인트가 있는데 FE가 안 씀. 로직도 미묘하게 다름(주간 정의가 서버는 "이번 주 월~오늘", FE는 "최근 롤링 7일") → 지금 둘이 다른 숫자를 낼 수 있는 버그 상태 | 없음 — 바로 착수 가능 |
| **P1** | `ai-summary` 하드코딩 제거 → 서버가 실제 통계 기반 요약 문장 생성 | P0와 같은 데이터 사용, LLM 없이 템플릿으로도 가치 있음 | 없음 |
| **P2** | 챗봇 실제 연동 (`/api/chat`) | 가장 눈에 띄는 가짜 기능, FE 3곳에 UI 이미 있음 | **LLM 제공자/API 키 미정** — 문서엔 Groq(Llama 3.3 70B)라고 되어 있었는데 실제 프로젝트엔 관련 코드/키가 전혀 없었음. 어떤 LLM을 쓸지, 키는 어떻게 관리할지 결정 필요 |
| **P3** | 챗봇 요약 / 영상 요약 실제 데이터화 | P2(챗봇이 실제로 로그를 쌓아야 요약할 거리가 생김)에 의존 | P2 완료 후 |
| **P4** | 죽은 엔드포인트 정리 (`/api/verify-pin`, 전역 `/api/assignments`) | 코드 정리, 혼란 방지 | 삭제 전 실제로 아무도 안 쓰는지 최종 확인 필요 (사용자 확인) |

**지금 바로 시작 가능한 건 P0 + P1.** 아래에 bite-size 태스크로 정리했다. P2~P4는 결정(LLM 선택, 삭제 확정)이 나오면 별도 계획 문서로 이어서 작성한다.

---

## Phase 1 (P0 + P1): 진짜 통계 API로 통일하고 요약 문장 서버에서 생성

### File 구조

- Modify: `dashboard/server.py` — `/api/patients/<patient_id>/stats` 응답에 `attendance` 필드(활동일수 기반, FE와 동일 정의로 통일)와 `summary` 필드(템플릿 문장) 추가
- Modify: `dashboard/patient-detail.html` — 클라이언트 재계산 로직 제거, `/api/patients/<id>/stats` 호출로 교체
- Test: `tests/test_server.py` — 새 필드 검증 테스트 추가

### Task 1: `/api/patients/<patient_id>/stats`에 `attendance`(활동일 기준 출석률) 추가

현재 서버의 `weekly.rate`는 "배정 운동 목표 달성률"이고, FE가 원하는 "출석률"(activeDays/7, 세션이 하루라도 있으면 출석)은 서버에 없는 별개 지표다. 두 지표를 각각 명확히 분리해서 추가한다.

**Files:**
- Modify: `dashboard/server.py:246-297` (`get_patient_stats`)
- Test: `tests/test_server.py`

**Interfaces:**
- Produces: `GET /api/patients/<patient_id>/stats` 응답에 최상위 키 `attendance: {"active_days": int, "total_days": int, "rate": int}` 추가 (주간 기준, 최근 7일 rolling — `patient-detail.html`이 쓰던 정의와 동일하게 맞춤)

- [ ] **Step 1: 실패하는 테스트 작성**

`tests/test_server.py` 끝에 추가:

```python
def test_patient_stats_includes_attendance_rate(client):
    c, store_path = client
    from dashboard.data_store import save_patient_assignments

    save_patient_assignments(store_path, "p1", [{"exercise_key": "1", "target_reps": 12}])
    append_session(store_path, {
        "session_id": "a", "exercise_key": "1", "patient_id": "p1",
        "ended_at": "2026-08-04T09:00:00", "target_reached": True,
    })
    append_session(store_path, {
        "session_id": "b", "exercise_key": "1", "patient_id": "p1",
        "ended_at": "2026-08-03T09:00:00", "target_reached": False,
    })

    with patch("dashboard.server.date") as mock_date:
        mock_date.today.return_value = __import__("datetime").date(2026, 8, 5)
        mock_date.side_effect = lambda *a, **kw: __import__("datetime").date(*a, **kw)
        resp = c.get("/api/patients/p1/stats")

    body = resp.get_json()
    assert body["attendance"]["active_days"] == 2
    assert body["attendance"]["total_days"] == 7
    assert body["attendance"]["rate"] == round(2 / 7 * 100)
```

- [ ] **Step 2: 테스트 실행해서 실패 확인**

Run: `python -m pytest tests/test_server.py::test_patient_stats_includes_attendance_rate -v`
Expected: FAIL — `KeyError: 'attendance'`

- [ ] **Step 3: 서버에 `attendance` 계산 추가**

`dashboard/server.py`의 `get_patient_stats` 함수(라인 246 부근) 안, `week_total, week_achieved = count_for_range(week_start, today)` 다음 줄에 추가:

```python
    rolling_start = today - timedelta(days=6)
    active_days = len({
        s.get("ended_at", "")[:10] for s in sessions
        if rolling_start.isoformat() <= s.get("ended_at", "")[:10] <= today.isoformat()
    })
```

그리고 함수 마지막 `return jsonify({...})` 블록에 키 추가:

```python
        "attendance": {
            "active_days": active_days,
            "total_days": 7,
            "rate": round(active_days / 7 * 100),
        },
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `python -m pytest tests/test_server.py::test_patient_stats_includes_attendance_rate -v`
Expected: PASS

- [ ] **Step 5: 커밋**

```bash
git add dashboard/server.py tests/test_server.py
git commit -m "feat: add rolling-week attendance rate to patient stats endpoint"
```

(주: 이 프로젝트는 아직 git 저장소가 아님 — 커밋 전에 `git init` 필요 여부를 사용자에게 먼저 확인할 것.)

### Task 2: `/api/patients/<patient_id>/stats`에 `summary` 문장 필드 추가 (템플릿 기반, LLM 없음)

`patient-detail.html:482-487`에 있던 하드코딩 문장 생성 로직을 서버로 옮긴다. LLM 없이 지금 있는 규칙(달성률 구간별 메시지)만 그대로 서버 함수로 이식 — Phase 2에서 LLM으로 교체 가능하게 함수를 분리해둔다.

**Files:**
- Modify: `dashboard/server.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: Task 1이 계산한 `active_days`, `total_days`, `week_achieved`, `week_total`
- Produces: `build_stats_summary(active_days, total_days, achieve_rate) -> str` 함수 (다음 Phase에서 LLM 버전으로 교체될 지점), `/api/patients/<patient_id>/stats` 응답에 최상위 키 `summary: str` 추가

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_build_stats_summary_high_achievement():
    from dashboard.server import build_stats_summary
    text = build_stats_summary(active_days=6, total_days=7, achieve_rate=90)
    assert "출석률 86%" in text
    assert "목표 달성이 우수합니다" in text


def test_build_stats_summary_low_achievement():
    from dashboard.server import build_stats_summary
    text = build_stats_summary(active_days=2, total_days=7, achieve_rate=30)
    assert "출석 독려가 필요합니다" in text
```

- [ ] **Step 2: 테스트 실행해서 실패 확인**

Run: `python -m pytest tests/test_server.py -k build_stats_summary -v`
Expected: FAIL — `ImportError: cannot import name 'build_stats_summary'`

- [ ] **Step 3: 함수 구현**

`dashboard/server.py`에 `get_patient_stats` 함수 앞에 추가:

```python
def build_stats_summary(active_days, total_days, achieve_rate):
    attend_rate = round(active_days / total_days * 100) if total_days > 0 else 0
    tail = (
        "목표 달성이 우수합니다." if achieve_rate >= 80 else
        "꾸준히 참여하고 있으나 목표 미달성이 확인됩니다." if achieve_rate >= 50 else
        "출석 독려가 필요합니다."
    )
    return (
        f"이번 주 출석률 {attend_rate}%({active_days}/{total_days}일). "
        f"배정 운동 달성률은 {achieve_rate}%입니다. {tail}"
    )
```

`get_patient_stats`의 반환 `jsonify({...})`에 추가:

```python
        "summary": build_stats_summary(active_days, 7, week_achieved and round(week_achieved / week_total * 100) or 0),
```

(주: `week_total`이 0일 때 0으로 나눠지지 않도록 기존 `week_total > 0` 가드를 그대로 재사용할 것 — 위 식은 예시이니 실제 구현 시 기존 `round(week_achieved / week_total * 100) if week_total > 0 else 0` 패턴을 그대로 쓴다.)

- [ ] **Step 4: 테스트 통과 확인**

Run: `python -m pytest tests/test_server.py -k build_stats_summary -v`
Expected: PASS

- [ ] **Step 5: 커밋**

```bash
git add dashboard/server.py tests/test_server.py
git commit -m "feat: generate rule-based weekly summary text server-side"
```

### Task 3: `patient-detail.html`이 클라이언트 재계산 대신 `/api/patients/<id>/stats` 사용하도록 교체

**Files:**
- Modify: `dashboard/patient-detail.html:425-506` (`renderSummaryTab`)

**Interfaces:**
- Consumes: Task 1/2가 만든 `GET /api/patients/<id>/stats` 응답의 `attendance.rate`, `attendance.active_days`, `attendance.total_days`, `summary`

- [ ] **Step 1: `init()`에서 stats도 함께 fetch**

`patient-detail.html:399-405`의 `Promise.all` 호출에 세 번째 fetch 추가:

```javascript
  const [sessRes, assignRes, statsRes] = await Promise.all([
    fetch(`/api/patients/${patientId}/sessions`),
    fetch(`/api/patients/${patientId}/assignments`),
    fetch(`/api/patients/${patientId}/stats`),
  ]);
  allSessions = await sessRes.json();
  assignments = await assignRes.json();
  patientStats = await statsRes.json();
```

파일 상단 `let allSessions = []; let assignments = [];` 다음 줄에 `let patientStats = {};` 선언 추가.

- [ ] **Step 2: `renderSummaryTab`의 468-487 라인(재계산 블록)을 서버 값 사용으로 교체**

```javascript
  document.getElementById('ai-summary').textContent = patientStats.summary || '';
```

이 한 줄이 기존 `totalDays`/`activeDays`/`totalReached`/`attendRate`/`achieveRate` 계산 블록과 `document.getElementById('ai-summary').textContent = ...` 템플릿 문자열 전체를 대체한다. 출석 테이블(434-466라인, `att-header`/`att-body`)은 일별 상세 뱃지라 서버 stats에 없는 정보이므로 그대로 둔다.

- [ ] **Step 3: 브라우저에서 수동 확인**

서버 재시작 후 `http://127.0.0.1:5000/doctor/patient/p1` 접속 → "AI 종합 요약" 텍스트가 서버에서 온 문장으로 뜨는지, 기존과 동일한 톤인지 확인.

- [ ] **Step 4: 커밋**

```bash
git add dashboard/patient-detail.html
git commit -m "refactor: consume server-computed stats instead of client-side recalculation"
```

---

## Phase 2 (P2, 보류 — 결정 필요): 챗봇 실제 연동

착수 전에 사용자 결정 필요:
1. **LLM 제공자** — 문서엔 Groq(Llama 3.3 70B)라 적혀있었지만 실제 코드/키가 프로젝트에 전혀 없었다. Groq를 그대로 쓸지, 다른 걸 쓸지 확인 필요.
2. **API 키 관리 방식** — `.env` 파일 + `python-dotenv`, 아니면 환경변수 직접 설정 등.
3. **채널 분리** — 환자용 챗봇("새싹이", 컴패니언 톤)과 주치의용 챗봇("환자 정보 문의", 데이터 조회 톤)이 같은 `/api/chat`을 쓸지 역할별로 프롬프트만 다르게 할지, 아니면 라우트를 분리할지.

결정되면 이 문서에 Phase 2 섹션을 Task 단위로 채워서 이어간다.

## Phase 3 (P3, Phase 2 이후): 챗봇 요약 / 영상 요약 실데이터화

`chat_logs` 저장(Phase 2에서 구현)이 선행되어야 요약할 대화 데이터가 생긴다. 영상 요약은 세션의 `video_path`를 분석하는 별도 로직(현재 프로젝트엔 영상 분석 코드 없음 — mediapipe 기반 pose landmark 재분석 정도만 가능, "자세 정확도" 같은 평가지표는 새로 설계해야 함)이 필요해서 범위가 큼. 별도 계획 문서로 분리 권장.

## Phase 4 (P4, 사용자 확인 후): 죽은 엔드포인트 정리

`/api/verify-pin`, 전역 `/api/assignments` 삭제 여부 확인 — 삭제 시 `tests/test_server.py`의 `test_verify_pin_correct`, `test_verify_pin_incorrect`, `test_post_then_get_assignments`, `test_get_assignments_empty_by_default`도 함께 제거.

---

## Self-Review

- **스펙 커버리지:** FE 감사에서 나온 5개 갭(챗봇 3곳, AI 요약, 챗봇 요약, 영상 요약, 문진) 중 AI 요약은 Phase 1에서 완전히 다룸. 나머지는 LLM 결정이 선행돼야 해서 Phase 2/3로 분리 — 의도된 범위 축소.
- **Placeholder 스캔:** Phase 1 Task 1~3은 전부 실제 코드 포함. Phase 2/3/4는 의도적으로 미상세화(결정 대기) — Phase 1만 지금 실행 가능.
- **타입/시그니처 일관성:** `build_stats_summary(active_days, total_days, achieve_rate)` 시그니처가 Task 2 전체에서 동일하게 사용됨. `patientStats` 변수명이 Task 3 Step 1/2에서 일관됨.
