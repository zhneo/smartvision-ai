import time
from pathlib import Path

import httpx
import pytest
from smartvision_agent.outbox import Outbox
from smartvision_agent.uploader import EventUploader


@pytest.fixture
def outbox(tmp_path: Path):
    box = Outbox(tmp_path / "outbox.db", max_items=100)
    yield box
    box.close()


def _uploader(outbox: Outbox, handler) -> EventUploader:
    client = httpx.Client(base_url="http://backend", transport=httpx.MockTransport(handler))
    return EventUploader(outbox, "http://backend", "sva_x", client=client)


def test_outbox_basic_flow(outbox):
    outbox.put("a", '{"x":1}', b"\xff\xd8\xffjpeg")
    outbox.put("a", '{"x":1}', None)  # дубликат игнорируется
    outbox.put("b", '{"x":2}', None)
    assert outbox.count() == 2
    items = outbox.due()
    assert [i.event_id for i in items] == ["a", "b"]
    assert items[0].snapshot == b"\xff\xd8\xffjpeg"

    outbox.retry_later("a", 60, "timeout")
    assert [i.event_id for i in outbox.due()] == ["b"]
    outbox.remove("b")
    assert outbox.count() == 1


def test_outbox_survives_restart(tmp_path):
    path = tmp_path / "o.db"
    box = Outbox(path)
    box.put("a", "{}", None)
    box.close()
    reopened = Outbox(path)
    assert reopened.count() == 1
    reopened.close()


def test_outbox_drops_oldest_when_full(tmp_path):
    box = Outbox(tmp_path / "o.db", max_items=100)
    for i in range(105):
        box.put(f"e{i:03d}", "{}", None)
        time.sleep(0.001)
    assert box.count() == 100
    assert box.due(1)[0].event_id == "e005"
    box.close()


def test_success_removes_event(outbox):
    received = []

    def handler(request: httpx.Request):
        received.append(request)
        return httpx.Response(201, json={"created": True})

    outbox.put("a", '{"k":1}', b"\xff\xd8\xffdata")
    uploader = _uploader(outbox, handler)
    assert uploader.send(outbox.due()[0])
    assert outbox.count() == 0
    body = received[0].content
    assert b'{"k":1}' in body and b"\xff\xd8\xffdata" in body


def test_server_error_keeps_event_for_retry(outbox):
    outbox.put("a", "{}", None)
    uploader = _uploader(outbox, lambda r: httpx.Response(503))
    assert not uploader.send(outbox.due()[0])
    assert outbox.count() == 1
    assert outbox.due() == []  # отложено


def test_network_error_keeps_event(outbox):
    def handler(request):
        raise httpx.ConnectError("refused")

    outbox.put("a", "{}", None)
    assert not _uploader(outbox, handler).send(outbox.due()[0])
    assert outbox.count() == 1


def test_invalid_event_is_dropped(outbox):
    outbox.put("a", "{}", None)
    assert _uploader(outbox, lambda r: httpx.Response(422, json={})).send(outbox.due()[0])
    assert outbox.count() == 0


def test_bad_key_pauses_but_keeps_events(outbox):
    outbox.put("a", "{}", None)
    uploader = _uploader(outbox, lambda r: httpx.Response(401))
    assert not uploader.send(outbox.due()[0])
    assert outbox.count() == 1
    assert uploader._paused_until > time.time()
