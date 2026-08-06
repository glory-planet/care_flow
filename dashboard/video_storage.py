"""운동 영상을 S3에 저장/조회하는 모듈 (Phase 1: EC2 로컬 디스크 저장 대체).

기존에는 `dashboard/server.py`가 브라우저에서 업로드된 영상을 `dashboard/recordings/`
(EC2 로컬 디스크)에 그대로 저장했다. 로컬 디스크에 두면 인스턴스 재생성 시 데이터가
사라지고, 여러 인스턴스로 스케일아웃할 수도 없어서 S3로 옮긴다.

세션 레코드의 `video_path` 필드는 이제 로컬 파일 경로가 아니라 S3 key(문자열)를 담는다 —
호출부(`server.py`, `patient-detail.html`)가 이 값을 파일 경로처럼 직접 열지 않고, 항상
`get_playback_url()`이 만든 presigned URL을 통해서만 접근하게 한다.
"""

import os
import tempfile

import boto3
from botocore.exceptions import ClientError

BUCKET_NAME = "careflow-exercise-videos-769456250598"
REGION = "us-east-1"
PRESIGNED_URL_EXPIRY_SECONDS = 3600  # 1시간 — 주치의가 영상 탭을 열어두고 볼 시간을 감안

_s3_client = None


def _get_client():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3", region_name=REGION)
    return _s3_client


def upload_video(local_path, s3_key):
    """로컬 파일을 S3에 업로드한다. 성공하면 s3_key를 그대로 반환(세션 레코드의 video_path로 저장)."""
    client = _get_client()
    client.upload_file(local_path, BUCKET_NAME, s3_key)
    return s3_key


def download_to_temp(s3_key):
    """S3 객체를 임시 파일로 내려받아 로컬 경로를 반환한다. 분석(analyze_video) 후 호출부가 삭제해야 한다."""
    client = _get_client()
    suffix = os.path.splitext(s3_key)[1] or ".webm"
    fd, local_path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    client.download_file(BUCKET_NAME, s3_key, local_path)
    return local_path


def get_playback_url(s3_key):
    """주치의 화면 등에서 영상을 재생할 수 있는 presigned GET URL을 만든다(1시간 유효)."""
    client = _get_client()
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET_NAME, "Key": s3_key},
        ExpiresIn=PRESIGNED_URL_EXPIRY_SECONDS,
    )


def object_exists(s3_key):
    """S3에 해당 key의 객체가 실제로 존재하는지 확인한다."""
    client = _get_client()
    try:
        client.head_object(Bucket=BUCKET_NAME, Key=s3_key)
        return True
    except ClientError:
        return False
