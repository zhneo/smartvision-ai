import json
import socket

import httpx
import numpy as np
import pytest
from smartvision_agent.heartbeat import HeartbeatSender
from smartvision_agent.live import BOUNDARY, LiveServer
from smartvision_agent.settings import AgentSettings

ORIGIN = "http://127.0.0.1:8000"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def live():
    server = LiveServer("127.0.0.1", free_port(), origins=[ORIGIN])
    assert server.start()
    server.publish(np.full((720, 1280, 3), 100, np.uint8), {"status": "streaming", "in_view": []})
    yield server
    server.stop()


def base(live: LiveServer) -> str:
    return f"http://127.0.0.1:{live.port}"


def test_token_required(live):
    assert httpx.get(f"{base(live)}/state.json").status_code == 403
    assert httpx.get(f"{base(live)}/state.json?token=wrong").status_code == 403
    assert live.url.startswith(f"http://127.0.0.1:{live.port}/?token=")


def test_state_frame_and_cors(live):
    t = live.token
    resp = httpx.get(f"{base(live)}/state.json?token={t}", headers={"Origin": ORIGIN})
    assert resp.json()["status"] == "streaming"
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    other = httpx.get(f"{base(live)}/state.json?token={t}", headers={"Origin": "http://evil"})
    assert "access-control-allow-origin" not in other.headers

    frame = httpx.get(f"{base(live)}/frame.jpg?token={t}")
    assert frame.headers["content-type"] == "image/jpeg" and frame.content[:2] == b"\xff\xd8"


def test_control_commands(live):
    t = live.token
    assert httpx.post(f"{base(live)}/control?token={t}&action=restart").status_code == 202
    assert httpx.post(f"{base(live)}/control?token={t}&action=delete").status_code == 400
    assert live.commands.get_nowait() == "restart"
    assert live.commands.empty()


def test_mjpeg_stream(live):
    with httpx.stream("GET", f"{base(live)}/stream.mjpg?token={live.token}", timeout=5) as resp:
        assert resp.headers["content-type"] == f"multipart/x-mixed-replace; boundary={BOUNDARY}"
        chunk = next(resp.iter_bytes())
        assert chunk.startswith(f"--{BOUNDARY}".encode())


def test_heartbeat_sends_snapshot():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.headers["authorization"], json.loads(request.content)))
        return httpx.Response(204)

    client = httpx.Client(
        base_url="http://backend",
        headers={"Authorization": "Bearer sva_x"},
        transport=httpx.MockTransport(handler),
    )
    snapshot = {
        "camera_key": "cam-1",
        "camera_name": "Камера №1",
        "status": "streaming",
        "source_type": "file",
        "source_label": "demo.mp4",
        "frame_width": 1280,
        "frame_height": 720,
        "fps": 7.9,
        "live_url": "http://127.0.0.1:8765/?token=abc",
        "in_view": 2,
    }
    sender = HeartbeatSender("http://backend", "sva_x", 5, lambda: snapshot, client=client)
    assert sender.send_once()
    assert seen[0][0] == "Bearer sva_x" and seen[0][1]["in_view"] == 2


def test_heartbeat_tolerates_backend_down():
    def handler(request):
        raise httpx.ConnectError("down")

    client = httpx.Client(base_url="http://backend", transport=httpx.MockTransport(handler))
    snapshot = {
        "camera_key": "cam-1",
        "camera_name": "К",
        "status": "streaming",
        "source_type": "webcam",
        "source_label": "Веб-камера 0",
    }
    sender = HeartbeatSender("http://backend", "k", 5, lambda: snapshot, client=client)
    assert sender.send_once() is False


def test_source_label_hides_secrets(tmp_path):
    rtsp = AgentSettings(
        _env_file=None,
        source_type="rtsp",
        rtsp_url="rtsp://admin:Secret1@10.0.0.5:554/h264?user=admin&password=Secret1",
    )
    label = rtsp.source_label()
    assert "Secret1" not in label and "admin" not in label
    assert label == "rtsp://***:***@10.0.0.5:554/h264"

    video = AgentSettings(
        _env_file=None, source_type="file", video_file=tmp_path / "Мои видео" / "demo.mp4"
    )
    assert video.source_label() == "demo.mp4"
    assert AgentSettings(_env_file=None, webcam_index=1).source_label() == "Веб-камера 1"
