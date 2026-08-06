"""저장된 영상 파일을 프레임 단위로 분석해서 반복 횟수(또는 유지 시간)를 계산한다.

main.py의 실시간 웹캠 캡처 경로와 완전히 분리되어 있다 — `pose_detector.PoseDetector.detect()`가
BGR 프레임 + 내부 타임스탬프만 받는 구조라, 저장된 영상 파일에서 추출한 프레임을 그대로 넣어도
동작한다. 운동별 트래커(예: `SquatTracker`)도 `.update(landmarks)` 호출 하나로 상태를 누적하는
stateless-per-frame 구조라 웹캠/파일 구분 없이 재사용 가능하다 (`main.py`의 `build_trackers()`,
`get_tracker_value()`를 그대로 가져다 쓴다).

재촬영 판단 기준(확정, 설계 문서 참고): 영상 전체에서 사람이 한 번도 인식되지 않은 경우에만
`pose_detected=False`를 반환한다. 목표 횟수에 못 미치는 것은 재촬영 사유가 아니고, 그냥
`target_reached: false`로 기록만 하고 넘어간다 — 이 판단은 이 모듈이 아니라 호출부(카카오 스킬
핸들러)가 `target_reps`와 비교해서 내린다.

세트/휴식 구간 분리 (2026-08-06, "방식 B" 확정): 영상은 처음부터 끝까지(휴식 시간 포함) 하나로
받는다 — 촬영 자체를 세트 단위로 끊지 않는다(웹/카톡 경로 모두 동일). 대신 분석 시점에 반복 동작이
발생한 시각(rep event timestamp)을 프레임 인덱스/FPS로 계산해서 기록해두고, 연속된 두 rep 사이의
간격이 `REST_GAP_SECONDS` 이상 벌어지면 그 지점을 세트 경계로 판단한다. 이렇게 하면 브라우저에서
실시간으로 recording을 start/stop 하는 방식(별도 pose 추적 포팅이 필요해 기각됨) 없이도, 저장되는
결과(세션 레코드)에는 세트별 반복수와 휴식 시간이 분리되어 들어간다 — 주치의 화면에 "몇 세트, 세트당
몇 회, 세트 사이 몇 초 쉬었는지"를 보여줄 수 있다.

시간 유지형 트래커(예: 한 발 서기 균형처럼 `count`가 아니라 `elapsed`를 노출하는 트래커)는 반복
이벤트 개념이 없어 세트 분리 대상이 아니다 — `sets`/`rests`는 빈 리스트로 반환한다.
"""

import os
import urllib.request

import cv2

from main import build_trackers, get_tracker_value
from pose_detector import PoseDetector

# 연속된 두 반복(rep) 사이의 간격이 이 값(초) 이상이면 세트가 끝나고 쉬는 시간이 시작된 것으로
# 판단한다. 너무 짧으면 정상적인 rep 간 텀도 쉬는 시간으로 오판하고, 너무 길면 실제 휴식을 놓친다 —
# 4초는 "한 번의 반복 동작 완료 후 다음 반복을 준비하는 정상적인 텀"보다는 충분히 길다.
DEFAULT_REST_GAP_SECONDS = 4.0

# 프레임의 재생 시각(FPS 기반)을 계산할 수 없는 영상(메타데이터 손상 등)에 대한 대체값.
FALLBACK_FPS = 20.0

# 세트 구간을 남길 때 앞뒤로 더해주는 여유 시간(초). rep 이벤트는 반복이 "완료된" 순간에 찍히므로,
# 패딩 없이 [start_time, end_time]만 남기면 세트 준비 동작이나 마지막 반복의 마무리 동작이 잘릴 수 있다.
TRIM_PADDING_SECONDS = 1.0


def download_video(url, dest_path):
    """카카오 CDN 등에서 제공하는 서명된 URL로부터 영상을 다운로드해서 dest_path에 저장한다."""
    directory = os.path.dirname(dest_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    urllib.request.urlretrieve(url, dest_path)
    return dest_path


def _resolve_fps(cap):
    """cv2.VideoCapture에서 FPS를 읽어온다. 값이 없거나 비정상이면 대체값을 쓴다."""
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS))
    except (TypeError, ValueError):
        return FALLBACK_FPS
    if fps <= 0:
        return FALLBACK_FPS
    return fps


def _split_into_sets(rep_events, rest_gap_seconds):
    """rep 이벤트 목록((시각, 누적횟수) 튜플들)을 세트/휴식 구간으로 나눈다.

    반환값: (sets, rests)
    - sets: [{"reps": int, "start_time": float, "end_time": float, "duration": float}, ...]
      (start_time/end_time/duration은 영상 시작 기준 초 단위)
    - rests: [{"after_set": int, "duration": float}, ...] (after_set은 1-based 세트 번호)
    """
    if not rep_events:
        return [], []

    sets = []
    rests = []
    group_start_idx = 0
    reps_before_group = 0

    for i in range(1, len(rep_events) + 1):
        is_last = i == len(rep_events)
        gap_exceeded = (not is_last) and (rep_events[i][0] - rep_events[i - 1][0] >= rest_gap_seconds)
        if not (is_last or gap_exceeded):
            continue

        group = rep_events[group_start_idx:i]
        start_time = group[0][0]
        end_time = group[-1][0]
        sets.append({
            "reps": group[-1][1] - reps_before_group,
            "start_time": round(start_time, 2),
            "end_time": round(end_time, 2),
            "duration": round(end_time - start_time, 2),
        })
        reps_before_group = group[-1][1]

        if not is_last:
            rests.append({
                "after_set": len(sets),
                "duration": round(rep_events[i][0] - end_time, 2),
            })

        group_start_idx = i

    return sets, rests


def analyze_video(video_path, exercise_key, rest_gap_seconds=DEFAULT_REST_GAP_SECONDS):
    """영상 파일을 프레임 단위로 분석해서 반복 횟수, 세트/휴식 구간, 포즈 인식 여부를 반환한다.

    반환값: {
        "pose_detected": bool,
        "final_value": int | float,       # 총 반복 횟수(또는 유지 시간, 트래커에 따라 다름)
        "sets": [{"reps", "start_time", "end_time", "duration"}, ...],
        "rests": [{"after_set", "duration"}, ...],
    }
    반복(count) 기반이 아닌 유지 시간(elapsed) 기반 트래커는 세트 개념이 없어 sets/rests가 빈
    리스트로 반환된다.
    """
    tracker = build_trackers()[exercise_key]
    detector = PoseDetector()
    pose_detected = False
    is_rep_based = hasattr(tracker, "count")

    rep_events = []
    last_count = 0

    cap = cv2.VideoCapture(video_path)
    fps = _resolve_fps(cap)
    frame_index = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            timestamp = frame_index / fps
            frame_index += 1

            landmarks = detector.detect(frame)
            if landmarks is not None:
                pose_detected = True
                new_value = tracker.update(landmarks)
                if is_rep_based and new_value > last_count:
                    rep_events.append((timestamp, new_value))
                    last_count = new_value
    finally:
        cap.release()
        detector.close()

    sets, rests = _split_into_sets(rep_events, rest_gap_seconds) if is_rep_based else ([], [])

    return {
        "pose_detected": pose_detected,
        "final_value": get_tracker_value(tracker),
        "sets": sets,
        "rests": rests,
    }


def keep_ranges_from_sets(sets, padding_seconds=TRIM_PADDING_SECONDS):
    """`sets`(analyze_video 반환값)로부터 쉬는 시간을 제외하고 남길 (start, end) 구간 목록을 만든다."""
    return [
        (max(0.0, s["start_time"] - padding_seconds), s["end_time"] + padding_seconds)
        for s in sets
    ]


def trim_video(input_path, output_path, keep_ranges):
    """`keep_ranges`(초 단위 (start, end) 목록)에 포함된 프레임만 남긴 새 영상을 만든다.

    세트 사이 쉬는 시간(rest)을 잘라내고 실제 운동 구간만 이어붙인 "AI 편집본"을 만드는 데 쓴다.
    원본과 컨테이너를 맞추기 위해 webm(VP8) 코덱으로 쓴다 — 오디오 트랙은 없다(cv2.VideoWriter
    한계, 이 용도로는 자세 확인만 하면 되므로 문제 없음).

    반환값: 실제로 프레임을 하나라도 썼으면 True, 아니면(keep_ranges가 비었거나 영상을 못 열었으면)
    False — 호출부는 False일 때 만들어진 출력 파일을 버려야 한다.
    """
    if not keep_ranges:
        return False

    cap = cv2.VideoCapture(input_path)
    if not cap.isOpened():
        return False

    fps = _resolve_fps(cap)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 640
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 480
    fourcc = cv2.VideoWriter_fourcc(*"VP80")
    writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))

    wrote_any = False
    frame_index = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            timestamp = frame_index / fps
            frame_index += 1
            if any(start <= timestamp <= end for start, end in keep_ranges):
                writer.write(frame)
                wrote_any = True
    finally:
        cap.release()
        writer.release()

    return wrote_any


def delete_video_file(path):
    """분석이 끝난 다운로드 원본 영상을 삭제한다. 실패해도 조용히 넘어간다(디스크 정리 목적일 뿐)."""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
