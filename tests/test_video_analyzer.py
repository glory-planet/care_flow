import os
from unittest.mock import MagicMock, patch

from video_analyzer import analyze_video, delete_video_file, download_video, _split_into_sets


def _mock_capture(read_side_effect, fps=20.0):
    """cv2.VideoCapture(...) 모킹: read()는 read_side_effect 그대로, get(CAP_PROP_FPS)는 fps 반환."""
    mock_cap = MagicMock()
    mock_cap.read.side_effect = read_side_effect
    mock_cap.get.return_value = fps
    return mock_cap


def test_download_video_creates_parent_dir_and_calls_urlretrieve(tmp_path):
    dest = str(tmp_path / "nested" / "out.mp4")
    with patch("video_analyzer.urllib.request.urlretrieve") as mock_retrieve:
        result = download_video("https://example.com/video.mp4", dest)

    mock_retrieve.assert_called_once_with("https://example.com/video.mp4", dest)
    assert result == dest
    assert os.path.isdir(os.path.dirname(dest))


def test_analyze_video_returns_pose_detected_true_and_final_value(tmp_path):
    # MagicMock()은 모든 속성에 응답하므로 get_tracker_value()의 hasattr(tracker, "elapsed")
    # 분기가 항상 True로 오판된다 — spec으로 count/update만 갖게 제한한다.
    fake_tracker = MagicMock(spec=["count", "update"])
    fake_tracker.count = 7
    fake_tracker.update.side_effect = [1, 7]  # 두 프레임 모두 rep 발생(간단화)

    with patch("video_analyzer.build_trackers", return_value={"1": fake_tracker}), \
         patch("video_analyzer.PoseDetector") as MockDetector, \
         patch("video_analyzer.cv2.VideoCapture") as MockCapture:
        mock_detector = MockDetector.return_value
        # Two frames with landmarks, then end of video
        mock_detector.detect.side_effect = [[(0, 0, 0, 1.0)], [(0, 0, 0, 1.0)]]
        MockCapture.return_value = _mock_capture([(True, "frame1"), (True, "frame2"), (False, None)])

        result = analyze_video(str(tmp_path / "video.mp4"), "1")

    assert result["pose_detected"] is True
    assert result["final_value"] == 7
    assert isinstance(result["sets"], list)
    assert isinstance(result["rests"], list)
    fake_tracker.update.assert_called()
    mock_detector.close.assert_called_once()
    MockCapture.return_value.release.assert_called_once()


def test_analyze_video_returns_pose_detected_false_when_no_landmarks_found(tmp_path):
    fake_tracker = MagicMock(spec=["count", "update"])
    fake_tracker.count = 0

    with patch("video_analyzer.build_trackers", return_value={"1": fake_tracker}), \
         patch("video_analyzer.PoseDetector") as MockDetector, \
         patch("video_analyzer.cv2.VideoCapture") as MockCapture:
        mock_detector = MockDetector.return_value
        mock_detector.detect.side_effect = [None, None]
        MockCapture.return_value = _mock_capture([(True, "frame1"), (True, "frame2"), (False, None)])

        result = analyze_video(str(tmp_path / "video.mp4"), "1")

    assert result["pose_detected"] is False
    assert result["final_value"] == 0
    assert result["sets"] == []
    assert result["rests"] == []
    fake_tracker.update.assert_not_called()


def test_analyze_video_splits_reps_into_sets_by_rest_gap(tmp_path):
    """3세트(각 2회)를 쉬는 시간 포함해서 하나의 영상으로 넣으면 세트별로 분리돼야 한다."""
    fake_tracker = MagicMock(spec=["count", "update"])
    fake_tracker.count = 6
    # 20fps 기준: rep이 발생하는 프레임에서만 카운트가 증가하도록 설계.
    # 프레임 0~1: 1,2회(세트1) / 큰 갭 / 프레임 100~101: 3,4회(세트2) / 큰 갭 / 프레임 200~201: 5,6회(세트3)
    counts_by_frame = {0: 1, 1: 2, 100: 3, 101: 4, 200: 5, 201: 6}
    total_frames = 202

    def update_side_effect(landmarks):
        idx = update_side_effect.frame
        update_side_effect.frame += 1
        return counts_by_frame.get(idx, update_side_effect.last)

    update_side_effect.frame = 0
    update_side_effect.last = 0

    def tracking_update(landmarks):
        idx = tracking_update.frame
        tracking_update.frame += 1
        value = counts_by_frame.get(idx, tracking_update.last)
        tracking_update.last = value
        return value

    tracking_update.frame = 0
    tracking_update.last = 0
    fake_tracker.update.side_effect = tracking_update

    read_side_effect = [(True, f"frame{i}") for i in range(total_frames + 1)] + [(False, None)]
    detect_side_effect = [[(0, 0, 0, 1.0)] for _ in range(total_frames + 1)]

    with patch("video_analyzer.build_trackers", return_value={"1": fake_tracker}), \
         patch("video_analyzer.PoseDetector") as MockDetector, \
         patch("video_analyzer.cv2.VideoCapture") as MockCapture:
        mock_detector = MockDetector.return_value
        mock_detector.detect.side_effect = detect_side_effect
        MockCapture.return_value = _mock_capture(read_side_effect, fps=20.0)

        result = analyze_video(str(tmp_path / "video.mp4"), "1", rest_gap_seconds=1.0)

    assert result["final_value"] == 6
    assert len(result["sets"]) == 3
    assert [s["reps"] for s in result["sets"]] == [2, 2, 2]
    assert len(result["rests"]) == 2
    assert result["rests"][0]["after_set"] == 1
    assert result["rests"][1]["after_set"] == 2
    # 100프레임 갭 @ 20fps = 5초 이상 -> rest_gap_seconds=1.0 기준으로 쉬는 시간으로 판단돼야 함
    assert result["rests"][0]["duration"] >= 1.0


def test_split_into_sets_returns_empty_for_no_rep_events():
    sets, rests = _split_into_sets([], rest_gap_seconds=4.0)
    assert sets == []
    assert rests == []


def test_split_into_sets_single_set_when_no_gap():
    rep_events = [(0.5, 1), (1.0, 2), (1.5, 3)]
    sets, rests = _split_into_sets(rep_events, rest_gap_seconds=4.0)
    assert len(sets) == 1
    assert sets[0]["reps"] == 3
    assert rests == []


def test_delete_video_file_removes_existing_file(tmp_path):
    path = tmp_path / "to_delete.mp4"
    path.write_text("fake video content")

    delete_video_file(str(path))

    assert not path.exists()


def test_delete_video_file_ignores_missing_file(tmp_path):
    path = str(tmp_path / "does_not_exist.mp4")
    delete_video_file(path)  # should not raise


def test_delete_video_file_ignores_none():
    delete_video_file(None)  # should not raise
