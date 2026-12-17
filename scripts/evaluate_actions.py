r"""Прогон анализа действий по видеофайлам — для проверки и настройки (этап 5).

Без Agent и Backend: читает файлы, анализирует кадры с заданной частотой и
печатает события по каждому ролику. С --debug сохраняет кадры с отметками
(кисти, корзины, состояние рук) — чтобы увидеть, почему событие было или не было.

    .\.venv\Scripts\python.exe scripts\evaluate_actions.py samples\main167_Trim6.mp4
    .\.venv\Scripts\python.exe scripts\evaluate_actions.py samples\*.mp4 --json result.json
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
from smartvision_contracts import EventType
from smartvision_core.actions import ActionAnalyzer
from smartvision_core.config import DetectorConfig, PipelineConfig
from smartvision_core.events import EventEngine
from smartvision_core.pipeline import VisionPipeline

ACTION_TYPES = {
    EventType.TOOK_ITEM: "took",
    EventType.PUT_IN_BASKET: "basket",
    EventType.RETURNED_ITEM: "returned",
    EventType.UNCERTAIN_ACTION: "uncertain",
}


def analyse(path: Path, pipeline: VisionPipeline, fps: float, debug_dir: Path | None) -> list:
    capture = cv2.VideoCapture(str(path))
    source_fps = capture.get(cv2.CAP_PROP_FPS) or 30
    step = max(1, round(source_fps / fps))
    pipeline.reset()
    engine = EventEngine(left_view_after_seconds=3, actions=ActionAnalyzer())
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    found, index, analysis, at = [], 0, None, t0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        if index % step == 0:
            at = t0 + timedelta(seconds=index / source_fps)
            analysis = pipeline.process(frame)
            for event in engine.update(analysis, at):
                if event.type in ACTION_TYPES:
                    found.append(
                        (
                            ACTION_TYPES[event.type],
                            event.customer_number,
                            round((event.occurred_at - t0).total_seconds(), 1),
                        )
                    )
            if debug_dir is not None:
                _debug_frame(debug_dir, path.stem, index, analysis, engine)
        index += 1
    capture.release()
    # Конец ролика: незавершённые протягивания решаются так же, как при уходе из кадра
    if analysis is not None:
        empty = type(analysis)(frame=analysis.frame)
        for _ in range(4):
            at += timedelta(seconds=2)
            for event in engine.update(empty, at):
                if event.type in ACTION_TYPES:
                    found.append(
                        (
                            ACTION_TYPES[event.type],
                            event.customer_number,
                            round((event.occurred_at - t0).total_seconds(), 1),
                        )
                    )
    return found


def _debug_frame(directory: Path, stem: str, index: int, analysis, engine) -> None:
    img = analysis.frame.copy()
    for c in analysis.containers:
        x1, y1, x2, y2 = map(int, c.xyxy)
        cv2.rectangle(img, (x1, y1), (x2, y2), (255, 0, 255), 2)
    states = engine._actions._customers if engine._actions else {}
    for p in analysis.confirmed:
        x1, y1, x2, y2 = map(int, p.xyxy)
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 200, 255), 1)
        customer = states.get(p.customer_number)
        label = f"#{p.customer_number}"
        if customer:
            label += " " + "/".join(h.state.value for h in customer.hands)
        cv2.putText(img, label, (x1, max(14, y1 - 4)), 0, 0.5, (0, 200, 255), 2)
        if p.keypoints is not None:
            for j, color in ((9, (0, 255, 0)), (10, (0, 0, 255))):
                x, y, conf = p.keypoints[j]
                if conf >= 0.35:
                    cv2.circle(img, (int(x), int(y)), 6, color, -1)
    cv2.putText(img, f"{index}", (6, 20), 0, 0.6, (255, 255, 255), 2)
    out = directory / stem
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / f"{index:05d}.jpg"), img)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", nargs="+")
    parser.add_argument("--fps", type=float, default=8.0)
    parser.add_argument("--model", default="yolo26n-pose.pt")
    parser.add_argument("--containers", default="yoloe-11s-seg-pf.pt")
    parser.add_argument("--container-every", type=int, default=4)
    parser.add_argument("--debug", type=Path, help="папка для кадров с отметками")
    parser.add_argument("--json", type=Path, help="сохранить события в JSON")
    args = parser.parse_args()

    files = sorted({Path(f) for pattern in args.files for f in glob.glob(pattern)})
    if not files:
        print("Файлы не найдены", file=sys.stderr)
        return 1
    config = PipelineConfig(
        detector=DetectorConfig(model=args.model),
        target_fps=args.fps,
        container_model=args.containers or None,
        container_every=args.container_every,
    )
    pipeline = VisionPipeline.from_config(config, Path("models"))
    results, totals, started = {}, Counter(), time.perf_counter()
    for path in files:
        events = analyse(path, pipeline, args.fps, args.debug)
        results[path.name] = events
        totals.update(kind for kind, *_ in events)
        print(f"{path.name:28s} " + (", ".join(f"{k}#{n}@{t}s" for k, n, t in events) or "—"))
    print(
        f"\nРоликов: {len(files)}, событий: {dict(totals)}, "
        f"время: {time.perf_counter() - started:.0f} с"
    )
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
