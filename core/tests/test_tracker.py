import numpy as np
from smartvision_core.config import TrackerConfig
from smartvision_core.detection import Detections
from smartvision_core.tracking import PersonTracker


def _dets(*boxes: tuple[float, float, float, float], conf: float = 0.9) -> Detections:
    if not boxes:
        return Detections.empty()
    return Detections(np.array(boxes, np.float32), np.full(len(boxes), conf, np.float32))


def test_moving_person_keeps_same_id():
    tracker = PersonTracker(TrackerConfig(), frame_rate=8)
    ids = set()
    for step in range(20):
        x = 100 + step * 10
        tracks = tracker.update(_dets((x, 100, x + 80, 300)))
        ids.update(t.track_id for t in tracks)
    assert len(ids) == 1


def test_two_people_get_different_ids():
    tracker = PersonTracker(TrackerConfig(), frame_rate=8)
    for step in range(5):
        tracks = tracker.update(
            _dets(
                (100 + step * 5, 100, 180 + step * 5, 300),
                (600 - step * 5, 100, 680 - step * 5, 300),
            )
        )
    assert len({t.track_id for t in tracks}) == 2


def test_short_occlusion_keeps_id_long_absence_gives_new_id():
    config = TrackerConfig(lost_track_seconds=1.0)
    tracker = PersonTracker(config, frame_rate=8)
    box = (200, 100, 280, 300)
    for _ in range(5):
        first = tracker.update(_dets(box))
    original_id = first[0].track_id

    # Пропал на 0.5 с (4 кадра) — ID сохраняется
    for _ in range(4):
        tracker.update(_dets())
    for _ in range(3):
        back = tracker.update(_dets(box))
    assert back[0].track_id == original_id

    # Пропал на 3 с (24 кадра) — новый ID
    for _ in range(24):
        tracker.update(_dets())
    for _ in range(3):
        again = tracker.update(_dets(box))
    assert again[0].track_id != original_id


def test_low_confidence_detection_does_not_start_track():
    tracker = PersonTracker(TrackerConfig(new_track_threshold=0.5), frame_rate=8)
    for _ in range(5):
        tracks = tracker.update(_dets((10, 10, 90, 200), conf=0.2))
    assert tracks == []


def test_reset_restarts_ids():
    tracker = PersonTracker(TrackerConfig(), frame_rate=8)
    for _ in range(3):
        tracker.update(_dets((10, 10, 90, 200)))
    tracker.reset()
    for _ in range(3):
        tracks = tracker.update(_dets((300, 10, 380, 200)))
    assert tracks[0].track_id == 1
