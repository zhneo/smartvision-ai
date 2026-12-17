import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from smartvision_core.video import (
    FileSource,
    FrameReader,
    ReaderStatus,
    RTSPSource,
    SourceSpec,
    SourceType,
    VideoSourceError,
    create_source,
    mask_url,
)


@pytest.fixture
def tiny_video(tmp_path: Path) -> Path:
    path = tmp_path / "tiny.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 50, (160, 120))
    for i in range(10):
        frame = np.full((120, 160, 3), i * 20, np.uint8)
        writer.write(frame)
    writer.release()
    return path


def test_mask_url_hides_credentials():
    url = "rtsp://admin:S3cret!@192.168.1.10:554/Streaming/Channels/101"
    masked = mask_url(url)
    assert "S3cret" not in masked
    assert "admin" not in masked
    assert masked == "rtsp://***:***@192.168.1.10:554/Streaming/Channels/101"


def test_mask_url_without_credentials_unchanged():
    assert mask_url("rtsp://10.0.0.5/live") == "rtsp://10.0.0.5/live"


def test_rtsp_name_never_contains_password():
    source = RTSPSource("rtsp://user:topsecret@10.0.0.5:554/s1")
    assert "topsecret" not in source.name
    assert "topsecret" not in repr(source)


def test_rtsp_rejects_non_rtsp_url():
    with pytest.raises(VideoSourceError):
        RTSPSource("192.168.1.10:554")


def test_factory_errors_are_clear():
    with pytest.raises(VideoSourceError, match="SV_VIDEO_FILE"):
        create_source(SourceSpec(type=SourceType.FILE))
    with pytest.raises(VideoSourceError, match="SV_RTSP_URL"):
        create_source(SourceSpec(type=SourceType.RTSP))
    with pytest.raises(VideoSourceError, match="не найден"):
        create_source(SourceSpec(type=SourceType.FILE, video_file=Path("nope.mp4")))


def test_file_source_loops(tiny_video: Path):
    source = FileSource(tiny_video, loop=True)
    source.open()
    frames = [source.read() for _ in range(25)]
    source.release()
    assert all(f is not None for f in frames)
    assert source.rewinds >= 2


def test_file_source_without_loop_finishes(tiny_video: Path):
    source = FileSource(tiny_video, loop=False)
    source.open()
    count = 0
    while source.read() is not None:
        count += 1
    source.release()
    assert count == 10
    assert source.finished


def test_reader_delivers_frames_and_restarts(tiny_video: Path):
    reader = FrameReader(FileSource(tiny_video, loop=False))
    reader.start()
    try:
        seq = 0
        deadline = time.monotonic() + 5
        while reader.status is not ReaderStatus.FINISHED and time.monotonic() < deadline:
            packet = reader.wait_for_frame(seq, timeout=0.5)
            if packet:
                seq = packet.seq
        assert reader.status is ReaderStatus.FINISHED
        assert seq > 0

        assert reader.restart()
        packet = reader.wait_for_frame(seq, timeout=2)
        assert packet is not None
        assert packet.generation == 1
    finally:
        reader.stop()


def test_reader_missing_file_fails_fast(tmp_path: Path):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"not a video")
    reader = FrameReader(FileSource(bad))
    with pytest.raises(VideoSourceError):
        reader.start()


def test_reader_keeps_retrying_unreachable_rtsp():
    # Адрес из диапазона TEST-NET: гарантированно недоступен
    source = RTSPSource("rtsp://user:pw@192.0.2.1:554/x", timeout_ms=500)
    reader = FrameReader(source, reconnect_initial_s=0.1, reconnect_max_s=0.2)
    reader.start()
    try:
        time.sleep(0.5)
        assert reader.status is ReaderStatus.RECONNECTING
        assert "pw" not in (reader.last_error or "")
    finally:
        reader.stop()
