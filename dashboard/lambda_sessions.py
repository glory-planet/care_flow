"""세션 기록/영상 재생/통계 Lambda 핸들러 (Phase 6, 2026-08-06).

라우트:
  GET /api/sessions
  GET /api/video/{session_id}
  GET /api/patients/{patient_id}/sessions
  GET /api/patients/{patient_id}/stats
"""

from datetime import date, timedelta

from dashboard.data_store import (
    DEFAULT_STORE_PATH,
    get_patient_assignments,
    get_patient_sessions,
    get_session_by_id,
    load_store,
)
from dashboard.lambda_utils import json_response, parse_event, redirect_response
from dashboard.video_storage import get_playback_url

STORE_PATH = DEFAULT_STORE_PATH


def build_stats_summary(active_days, total_days, achieve_rate):
    """주간 통계 요약 문장을 생성한다."""
    attend_rate = round(active_days / total_days * 100) if total_days > 0 else 0
    tail = (
        "목표 달성이 우수합니다." if achieve_rate >= 80 else
        "꾸준히 참여하고 있으나 목표 미달성이 확인됩니다." if achieve_rate >= 50 else
        "출석 독려가 필요합니다."
    )
    return (
        f"최근 7일 출석률 {attend_rate}%({active_days}/{total_days}일). "
        f"최근 7일 배정 운동 달성률은 {achieve_rate}%입니다. {tail}"
    )


def _get_sessions(parsed):
    store = load_store(STORE_PATH)
    sessions = sorted(store["sessions"], key=lambda s: s.get("ended_at", ""), reverse=True)
    return json_response(200, sessions)


def _get_video(parsed):
    session_id = parsed["path_params"].get("session_id")
    session = get_session_by_id(session_id)
    if session is None:
        return json_response(404, {"error": "video not found"})

    # ?variant=trimmed 이면 쉬는 시간을 잘라낸 AI 편집본을 준다(원본과 비교 재생용).
    variant = (parsed.get("query") or {}).get("variant")
    video_key = session.get("trimmed_video_path") if variant == "trimmed" else session.get("video_path")
    if not video_key:
        return json_response(404, {"error": "video not found"})
    try:
        url = get_playback_url(video_key)
    except Exception:
        return json_response(404, {"error": "video not found"})
    return redirect_response(url)


def _get_patient_sessions(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    sessions = get_patient_sessions(STORE_PATH, patient_id)
    assignments = get_patient_assignments(STORE_PATH, patient_id)
    target_map = {a["exercise_key"]: a["target_reps"] for a in assignments}

    filter_date = parsed["query"].get("date")
    if filter_date:
        sessions = [s for s in sessions if s.get("ended_at", "").startswith(filter_date)]
    sessions = sorted(sessions, key=lambda s: s.get("ended_at", ""), reverse=True)

    result = [
        {**s, "target_reps": target_map.get(s["exercise_key"])}
        for s in sessions
    ]
    return json_response(200, result)


def _get_patient_stats(parsed):
    patient_id = parsed["path_params"].get("patient_id")
    sessions = get_patient_sessions(STORE_PATH, patient_id)
    assignments = get_patient_assignments(STORE_PATH, patient_id)
    today = date.today()

    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    def count_for_range(start_date, end_date):
        total = 0
        achieved = 0
        d = start_date
        while d <= end_date:
            day_str = d.isoformat()
            day_sessions = [s for s in sessions if s.get("ended_at", "").startswith(day_str)]
            reached_keys = {s["exercise_key"] for s in day_sessions if s.get("target_reached")}
            total += len(assignments)
            achieved += len(reached_keys & {a["exercise_key"] for a in assignments})
            d += timedelta(days=1)
        return total, achieved

    week_total, week_achieved = count_for_range(week_start, today)
    month_total, month_achieved = count_for_range(month_start, today)

    rolling_start = today - timedelta(days=6)
    active_days = len({
        s.get("ended_at", "")[:10] for s in sessions
        if rolling_start.isoformat() <= s.get("ended_at", "")[:10] <= today.isoformat()
    })
    rolling_total, rolling_achieved = count_for_range(rolling_start, today)
    rolling_rate = round(rolling_achieved / rolling_total * 100) if rolling_total > 0 else 0

    session_dates = {}
    for s in sessions:
        d = s.get("ended_at", "")[:10]
        if d not in session_dates:
            session_dates[d] = {"total": 0, "reached": 0}
        session_dates[d]["total"] += 1
        if s.get("target_reached"):
            session_dates[d]["reached"] += 1

    week_rate = round(week_achieved / week_total * 100) if week_total > 0 else 0

    return json_response(200, {
        "weekly": {"total": week_total, "achieved": week_achieved, "rate": week_rate},
        "monthly": {
            "total": month_total,
            "achieved": month_achieved,
            "rate": round(month_achieved / month_total * 100) if month_total > 0 else 0,
        },
        "session_dates": session_dates,
        "attendance": {
            "active_days": active_days,
            "total_days": 7,
            "rate": round(active_days / 7 * 100),
            "achieve_rate": rolling_rate,
        },
        "summary": build_stats_summary(active_days, 7, rolling_rate),
    })


def handler(event, context):
    parsed = parse_event(event)
    route_key = event.get("routeKey", "")

    if route_key == "GET /api/sessions":
        return _get_sessions(parsed)
    if route_key == "GET /api/video/{session_id}":
        return _get_video(parsed)
    if route_key == "GET /api/patients/{patient_id}/sessions":
        return _get_patient_sessions(parsed)
    if route_key == "GET /api/patients/{patient_id}/stats":
        return _get_patient_stats(parsed)

    return json_response(404, {"error": "not found"})
