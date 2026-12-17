"""Командная строка Agent.

python -m smartvision_agent run                          # настройки из .env
python -m smartvision_agent run --source file --path samples\\demo.mp4
python -m smartvision_agent run --source webcam --index 1
python -m smartvision_agent run --source rtsp --url "rtsp://user:pass@192.168.1.10:554/stream1"
python -m smartvision_agent check                        # проверка окружения
python -m smartvision_agent cameras                      # поиск веб-камер
"""

from __future__ import annotations

import argparse
import logging
import sys

from pydantic import ValidationError
from smartvision_core.video import SourceType, VideoSourceError


def _configure_logging(level: str) -> None:
    # Консоль Windows по умолчанию не в UTF-8 — без этого русские логи превращаются в «????»
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Ultralytics очень разговорчив
    logging.getLogger("ultralytics").setLevel(logging.WARNING)
    # Каждый успешный запрос к Backend в логе не нужен: ошибки пишет сам Agent
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="smartvision_agent", description="SmartVision AI Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="запустить анализ видео")
    run.add_argument("--source", choices=[t.value for t in SourceType], help="тип источника")
    run.add_argument("--path", help="путь к видеофайлу (для --source file)")
    run.add_argument("--index", type=int, help="номер веб-камеры (для --source webcam)")
    run.add_argument("--url", help="адрес RTSP (для --source rtsp)")
    run.add_argument("--no-loop", action="store_true", help="не повторять видеофайл по кругу")
    run.add_argument("--fps", type=float, help="сколько кадров в секунду анализировать")
    run.add_argument("--imgsz", type=int, help="размер входа модели (640, 480, 416...)")
    run.add_argument("--device", help="cpu | cuda | auto")
    run.add_argument("--model", help="файл модели, например yolo11n.pt или yolo11s.pt")
    run.add_argument("--no-window", action="store_true", help="без окна (только логи)")
    run.add_argument("--max-frames", type=int, help="остановиться после N обработанных кадров")

    sub.add_parser("check", help="проверить Python, torch, OpenCV, GPU и модель")

    cams = sub.add_parser("cameras", help="найти подключённые веб-камеры")
    cams.add_argument("--max-index", type=int, default=5)
    return parser


def _settings_with_overrides(args: argparse.Namespace):
    from smartvision_agent.settings import AgentSettings

    overrides: dict = {}
    if args.source:
        overrides["source_type"] = args.source
    if args.path:
        overrides["video_file"] = args.path
        overrides.setdefault("source_type", SourceType.FILE)
    if args.index is not None:
        overrides["webcam_index"] = args.index
    if args.url:
        overrides["rtsp_url"] = args.url
        overrides.setdefault("source_type", SourceType.RTSP)
    if args.no_loop:
        overrides["loop_video"] = False
    if args.fps:
        overrides["target_fps"] = args.fps
    if args.imgsz:
        overrides["imgsz"] = args.imgsz
    if args.device:
        overrides["device"] = args.device
    if args.model:
        overrides["model"] = args.model
    return AgentSettings(**overrides)


def _cmd_run(args: argparse.Namespace) -> int:
    from smartvision_agent.runner import AgentRunner

    try:
        settings = _settings_with_overrides(args)
    except ValidationError as exc:
        print(f"Ошибка в настройках (.env или параметры):\n{exc}", file=sys.stderr)
        return 2
    _configure_logging(settings.log_level)
    log = logging.getLogger("smartvision_agent")
    runner = AgentRunner(settings, show_window=not args.no_window, max_frames=args.max_frames)
    try:
        runner.run()
    except VideoSourceError as exc:
        log.error("%s", exc)
        return 1
    except RuntimeError as exc:
        log.error("%s", exc)
        return 1
    return 0


def _cmd_check() -> int:
    _configure_logging("INFO")
    import platform

    import cv2
    import torch

    print(f"Python      {platform.python_version()} ({sys.executable})")
    print(f"OpenCV      {cv2.__version__}")
    print(f"torch       {torch.__version__}")
    cuda = torch.cuda.is_available()
    gpu = torch.cuda.get_device_name(0) if cuda else "недоступна (CPU-сборка torch или нет NVIDIA)"
    print(f"CUDA        {gpu}")
    try:
        import ultralytics

        print(f"ultralytics {ultralytics.__version__}")
    except ImportError:
        print("ultralytics НЕ установлен")
        return 1

    from smartvision_agent.settings import AgentSettings

    settings = AgentSettings()
    print(f"Источник    {settings.source_type.value}")
    from smartvision_core.detection.yolo_detector import resolve_weights

    weights = resolve_weights(settings.model, settings.models_dir)
    print(f"Модель      {weights}")
    print("Окружение в порядке.")
    return 0


def _cmd_cameras(max_index: int) -> int:
    _configure_logging("WARNING")
    from smartvision_core.video import WebcamSource

    found = 0
    for index in range(max_index + 1):
        source = WebcamSource(index)
        try:
            source.open()
        except VideoSourceError:
            continue
        frame = source.read()
        width, height = source.resolution
        source.release()
        state = "кадр получен" if frame is not None else "открылась, но кадра нет"
        print(f"  [{index}] {width}x{height} — {state}")
        found += 1
    if not found:
        print(
            "Веб-камеры не найдены. Проверьте подключение и доступ к камере в настройках Windows."
        )
        return 1
    print("Используйте номер в SV_WEBCAM_INDEX или --index.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "check":
        return _cmd_check()
    if args.command == "cameras":
        return _cmd_cameras(args.max_index)
    return 2


if __name__ == "__main__":
    sys.exit(main())
