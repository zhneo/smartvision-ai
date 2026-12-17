"""Основной цикл Agent для одной камеры: чтение → анализ → отображение.

Клавиши в окне просмотра:
    Q / Esc — выход
    R       — запустить видео сначала (номера покупателей начнутся с №001)
    P / Пробел — пауза

Те же команды (перезапуск, пауза) доступны из Dashboard на странице Live.
"""

from __future__ import annotations

import logging
import queue
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

import cv2
from smartvision_contracts import CameraRole, CameraStatus
from smartvision_core.actions import ActionAnalyzer, ActionConfig
from smartvision_core.events import EventEngine
from smartvision_core.pipeline import FrameAnalysis, VisionPipeline
from smartvision_core.rendering import draw_hud, draw_message, draw_persons
from smartvision_core.video import FrameReader, ReaderStatus, SourceType, create_source

from smartvision_agent.event_sink import EventSink
from smartvision_agent.heartbeat import HeartbeatSender
from smartvision_agent.live import LiveServer
from smartvision_agent.outbox import Outbox
from smartvision_agent.settings import AgentSettings
from smartvision_agent.uploader import EventUploader

log = logging.getLogger(__name__)

WINDOW_TITLE = "SmartVision AI"

_CAMERA_STATUS = {
    ReaderStatus.IDLE: CameraStatus.CONNECTING,
    ReaderStatus.CONNECTING: CameraStatus.CONNECTING,
    ReaderStatus.STREAMING: CameraStatus.STREAMING,
    ReaderStatus.RECONNECTING: CameraStatus.RECONNECTING,
    ReaderStatus.PAUSED: CameraStatus.PAUSED,
    ReaderStatus.FINISHED: CameraStatus.FINISHED,
    ReaderStatus.ERROR: CameraStatus.ERROR,
    ReaderStatus.STOPPED: CameraStatus.ERROR,
}
STATS_INTERVAL_S = 10.0


def _role_description(settings: AgentSettings) -> str:
    match settings.camera_role:
        case CameraRole.ENTRANCE:
            sides = {"top": "сверху", "bottom": "снизу", "left": "слева", "right": "справа"}
            return (
                f"у входа (магазин {sides[settings.entrance_inside.value]} в кадре) — "
                "события «вошёл» и «вышел»"
            )
        case CameraRole.CHECKOUT:
            return (
                f"над кассой — событие «подошёл к кассе» "
                f"(стоит у кассы {settings.checkout_seconds:g} с)"
            )
    return "торговый зал"


@dataclass(slots=True)
class RunStats:
    frames_processed: int = 0
    detect_ms_total: float = 0.0
    started_at: float = 0.0
    customers_seen: int = 0
    events: int = 0
    finished_at: float | None = None

    @property
    def avg_detect_ms(self) -> float:
        return self.detect_ms_total / self.frames_processed if self.frames_processed else 0.0

    @property
    def avg_fps(self) -> float:
        end = self.finished_at or time.monotonic()
        elapsed = end - self.started_at
        return self.frames_processed / elapsed if elapsed > 0 else 0.0


class _FpsMeter:
    """FPS по последним N кадрам — для экрана."""

    def __init__(self, window: int = 30) -> None:
        self._times: deque[float] = deque(maxlen=window)

    def tick(self) -> float:
        self._times.append(time.monotonic())
        if len(self._times) < 2:
            return 0.0
        return (len(self._times) - 1) / (self._times[-1] - self._times[0])


class AgentRunner:
    def __init__(
        self,
        settings: AgentSettings,
        show_window: bool = True,
        max_frames: int | None = None,
    ) -> None:
        self.settings = settings
        self.show_window = show_window
        self.max_frames = max_frames
        self.stats = RunStats()
        self._fps = _FpsMeter()
        self._stop = False
        self.live: LiveServer | None = None
        self._heartbeat: HeartbeatSender | None = None
        #: Текущее состояние камеры: читает поток heartbeat, пишет основной цикл
        self._camera_state: dict = {}
        self._frame_size: tuple[int, int] | None = None
        self._current_fps = 0.0
        self._finish_logged = False
        self._last_confirmed: list = []

    def stop(self) -> None:
        self._stop = True

    def run(self) -> RunStats:
        settings = self.settings
        source = create_source(settings.source_spec())
        log.info("Загрузка модели %s ...", settings.model)
        pipeline = VisionPipeline.from_config(settings.pipeline_config(), settings.models_dir)
        log.info(
            "Модель: %s на %s, анализ %.0f кадр/с, imgsz=%d",
            pipeline.detector.name,
            pipeline.detector.device,
            settings.target_fps,
            settings.imgsz,
        )
        log.info("Роль камеры: %s", _role_description(settings))
        if settings.actions_enabled and not settings.actions_active:
            log.warning("SV_ACTIONS_ENABLED работает только для камеры зала (SV_CAMERA_ROLE=floor)")
        elif settings.actions_active:
            log.warning(
                "Включено ЭКСПЕРИМЕНТАЛЬНОЕ определение действий с товаром: точность не "
                "проверена на записях этого магазина, возможны ошибки"
            )

        engine = EventEngine(
            left_view_after_seconds=settings.left_view_seconds,
            roles=settings.role_config(),
            actions=(
                ActionAnalyzer(ActionConfig(report_returns=settings.actions_report_returns))
                if settings.actions_active
                else None
            ),
        )
        outbox, uploader = self._start_delivery()
        sink = EventSink(settings.camera_key, settings.camera_name, outbox)

        reader = FrameReader(source)
        try:
            reader.start()
        except Exception:
            self._stop_delivery(outbox, uploader)
            raise
        self._start_live()
        self._last_confirmed = []
        self._update_state(reader, pipeline, engine, [])
        self._start_heartbeat()

        if self.show_window:
            cv2.namedWindow(WINDOW_TITLE, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(WINDOW_TITLE, 1280, 720)

        self.stats = RunStats(started_at=time.monotonic())
        interval = 1.0 / settings.target_fps
        next_due = time.monotonic()
        last_seq = 0
        last_generation: int | None = None
        last_stats_at = time.monotonic()
        last_view = None

        try:
            while not self._stop:
                # --- ждём момента следующего анализа (и обрабатываем клавиши)
                wait_s = max(0.0, next_due - time.monotonic())
                if not self._handle_input(reader, pipeline, wait_s, last_view):
                    break
                self._handle_remote_commands(reader)

                # С окном ждём недолго, чтобы клавиши срабатывали сразу
                fast = self.show_window or self.live is not None
                packet = reader.wait_for_frame(last_seq, timeout=0.2 if fast else 1.0)
                if packet is None:
                    # Пауза или нет кадров: показываем тех, кого видели на последнем кадре
                    self._update_state(reader, pipeline, engine, self._last_confirmed)
                    status = reader.status
                    if status is ReaderStatus.FINISHED:
                        if not self._finish_logged:
                            log.info("Видео закончилось. R — запустить снова, Q — выход.")
                            self._finish_logged = True
                        if not self.show_window and self.live is None:
                            break
                        last_view = self._show_status(
                            "Video finished. R - replay, Q - quit", last_view
                        )
                    elif status is ReaderStatus.ERROR:
                        log.error("Источник недоступен: %s", reader.last_error)
                        break
                    elif status is not ReaderStatus.PAUSED:
                        last_view = self._show_status(
                            f"{source.name}: {status.value}...", last_view
                        )
                    continue

                self._finish_logged = False
                last_seq = packet.seq
                self._frame_size = (packet.frame.shape[1], packet.frame.shape[0])
                next_due = max(next_due + interval, time.monotonic())

                if last_generation is not None and packet.generation != last_generation:
                    log.info("Новый прогон видео — номера покупателей сброшены")
                    pipeline.reset()
                    engine.reset()
                    self._last_confirmed = []
                last_generation = packet.generation

                analysis = pipeline.process(packet.frame)
                self._last_confirmed = analysis.confirmed
                self._record(analysis, pipeline)
                sink.handle(engine.update(analysis, datetime.fromtimestamp(packet.timestamp, UTC)))
                self.stats.events = sink.total
                if self.show_window or self.live is not None:
                    queued = outbox.count() if outbox else None
                    view = self._render(analysis, source.name, pipeline, reader, queued)
                    if self.show_window:
                        last_view = view
                        cv2.imshow(WINDOW_TITLE, view)
                    self._update_state(reader, pipeline, engine, analysis.confirmed, view)
                else:
                    self._update_state(reader, pipeline, engine, analysis.confirmed)

                if time.monotonic() - last_stats_at >= STATS_INTERVAL_S:
                    last_stats_at = time.monotonic()
                    self._log_stats(analysis)

                if self.max_frames and self.stats.frames_processed >= self.max_frames:
                    break
        except KeyboardInterrupt:
            log.info("Остановка по Ctrl+C")
        finally:
            self.stats.finished_at = time.monotonic()
            if self._heartbeat:
                self._heartbeat.stop()
            if self.live:
                self.live.stop()
            reader.stop()
            if self.show_window:
                cv2.destroyAllWindows()
            self._stop_delivery(outbox, uploader)

        log.info(
            "Итог: обработано %d кадров, средняя скорость %.1f кадр/с, детекция %.0f мс/кадр, "
            "покупателей за сессию: %d, событий: %d",
            self.stats.frames_processed,
            self.stats.avg_fps,
            self.stats.avg_detect_ms,
            self.stats.customers_seen,
            self.stats.events,
        )
        return self.stats

    # ------------------------------------------------------------------ helpers

    def _start_live(self) -> None:
        settings = self.settings
        if not settings.live_enabled:
            return
        live = LiveServer(
            settings.live_host, settings.live_port, settings.live_public_url, settings.origins
        )
        if live.start():
            self.live = live

    def _start_heartbeat(self) -> None:
        settings = self.settings
        if not settings.backend_url or settings.agent_key is None:
            return
        self._heartbeat = HeartbeatSender(
            settings.backend_url,
            settings.agent_key.get_secret_value(),
            settings.heartbeat_seconds,
            self.camera_snapshot,
        )
        self._heartbeat.start()

    def camera_snapshot(self) -> dict:
        """Состояние камеры для Backend (вызывается из потока heartbeat)."""
        state = self._camera_state
        settings = self.settings
        size = self._frame_size
        return {
            "camera_key": settings.camera_key,
            "camera_name": settings.camera_name,
            "status": state.get("status", CameraStatus.CONNECTING.value),
            "source_type": settings.source_type.value,
            "source_label": settings.source_label(),
            "frame_width": size[0] if size else None,
            "frame_height": size[1] if size else None,
            "fps": round(self._current_fps, 1) if self._current_fps else None,
            "live_url": self.live.url if self.live else None,
            "in_view": len(state.get("in_view", [])),
            "camera_role": settings.camera_role.value,
            "actions_enabled": settings.actions_active,
        }

    def _update_state(self, reader, pipeline, engine, confirmed, view=None) -> None:
        dwell = engine.dwell_seconds()
        status = _CAMERA_STATUS.get(reader.status, CameraStatus.CONNECTING)
        if reader.is_paused:
            status = CameraStatus.PAUSED
        self._camera_state = {
            "camera_name": self.settings.camera_name,
            "status": status.value,
            "source_type": self.settings.source_type.value,
            "can_restart": self.settings.source_type is SourceType.FILE,
            "paused": reader.is_paused,
            "fps": round(self._current_fps, 1),
            "frame_width": self._frame_size[0] if self._frame_size else None,
            "frame_height": self._frame_size[1] if self._frame_size else None,
            "customers_session": pipeline.registry.confirmed_count,
            "in_view": [
                {
                    "number": p.customer_number,
                    "label": f"Покупатель №{p.customer_number:03d}",
                    "seconds": round(dwell.get(p.customer_number, 0.0), 1),
                }
                for p in sorted(confirmed, key=lambda p: p.customer_number)
            ],
            "events": self.stats.events,
            "detector": f"{pipeline.detector.name} ({pipeline.detector.device})",
        }
        if self.live:
            self.live.publish(view, self._camera_state)

    def _handle_remote_commands(self, reader: FrameReader) -> None:
        if self.live is None:
            return
        while True:
            try:
                action = self.live.commands.get_nowait()
            except queue.Empty:
                return
            if action == "restart":
                if reader.restart():
                    log.info("Перезапуск видео из Dashboard")
                else:
                    log.info("Перезапуск из Dashboard доступен только для видеофайла")
            elif action in ("pause", "resume") and reader.is_paused != (action == "pause"):
                paused = reader.toggle_pause()
                log.info("Пауза из Dashboard" if paused else "Продолжение из Dashboard")

    def _start_delivery(self) -> tuple[Outbox | None, EventUploader | None]:
        """Очередь событий и отправка на Backend. Без SV_BACKEND_URL события только в логе."""
        settings = self.settings
        if not settings.backend_url:
            log.warning("SV_BACKEND_URL не задан: события пишутся только в лог")
            return None, None
        outbox = Outbox(settings.outbox_path, settings.outbox_max_items)
        pending = outbox.count()
        if pending:
            log.info("В очереди %d неотправленных событий с прошлого запуска", pending)
        if settings.agent_key is None:
            log.warning(
                "SV_AGENT_KEY не задан: события копятся в очереди %s, но не отправляются. "
                "Выполните: python -m smartvision_backend bootstrap-local",
                settings.outbox_path,
            )
            return outbox, None
        uploader = EventUploader(
            outbox, settings.backend_url, settings.agent_key.get_secret_value()
        )
        store = uploader.check_connection()
        if store:
            log.info("Backend %s, магазин «%s»", settings.backend_url, store)
        uploader.start()
        return outbox, uploader

    def _stop_delivery(self, outbox: Outbox | None, uploader: EventUploader | None) -> None:
        if uploader:
            uploader.stop()
        if outbox:
            left = outbox.count()
            if left:
                log.info(
                    "Неотправленных событий в очереди: %d (отправятся при следующем запуске)", left
                )
            outbox.close()

    def _record(self, analysis: FrameAnalysis, pipeline: VisionPipeline) -> None:
        self.stats.frames_processed += 1
        self.stats.detect_ms_total += analysis.detect_ms
        self.stats.customers_seen = max(
            self.stats.customers_seen, pipeline.registry.confirmed_count
        )

    def _render(
        self, analysis: FrameAnalysis, source_name: str, pipeline, reader, queued: int | None
    ) -> object:
        view = analysis.frame.copy()
        draw_persons(view, analysis.persons)
        fps = self._fps.tick()
        self._current_fps = fps
        lines = [
            f"SmartVision AI | {source_name}",
            f"Analysis: {fps:4.1f} fps | detect {analysis.detect_ms:4.0f} ms | "
            f"{pipeline.detector.name} on {pipeline.detector.device}",
            f"In frame: {len(analysis.confirmed)} | Customers this session: "
            f"{pipeline.registry.confirmed_count}",
        ]
        delivery = "backend off" if queued is None else f"queue {queued}"
        lines.append(f"Events: {self.stats.events} | {delivery}")
        if reader.is_paused:
            lines.append("PAUSED (P - continue)")
        draw_hud(view, lines)
        return view

    def _show_status(self, text: str, last_view):
        if not self.show_window:
            return last_view
        size = (last_view.shape[1], last_view.shape[0]) if last_view is not None else (1280, 720)
        view = draw_message(text, size)
        cv2.imshow(WINDOW_TITLE, view)
        return last_view

    def _handle_input(self, reader: FrameReader, pipeline, wait_s: float, last_view) -> bool:
        """Ждёт wait_s, обрабатывая клавиши. False — пользователь хочет выйти."""
        if not self.show_window:
            if wait_s > 0:
                time.sleep(wait_s)
            return True

        deadline = time.monotonic() + wait_s
        while True:
            remaining_ms = max(1, int((deadline - time.monotonic()) * 1000))
            key = cv2.waitKey(min(remaining_ms, 50)) & 0xFF
            if cv2.getWindowProperty(WINDOW_TITLE, cv2.WND_PROP_VISIBLE) < 1:
                return False  # окно закрыли крестиком
            if key in (ord("q"), ord("Q"), 27):
                return False
            if key in (ord("r"), ord("R")):
                if reader.restart():
                    log.info("Перезапуск видео по клавише R")
                else:
                    log.info("Перезапуск доступен только для видеофайла")
            if key in (ord("p"), ord("P"), ord(" ")):
                paused = reader.toggle_pause()
                log.info("Пауза" if paused else "Продолжение")
                if paused and last_view is not None:
                    cv2.imshow(WINDOW_TITLE, last_view)
            if time.monotonic() >= deadline:
                return True

    def _log_stats(self, analysis: FrameAnalysis) -> None:
        log.info(
            "Анализ %.1f кадр/с, детекция %.0f мс, в кадре %d, покупателей за сессию %d",
            self.stats.avg_fps,
            self.stats.avg_detect_ms,
            len(analysis.confirmed),
            self.stats.customers_seen,
        )
