"""События по результатам анализа кадров."""

from smartvision_core.events.engine import CustomerEvent, EventEngine
from smartvision_core.events.snapshot import render_snapshot

__all__ = ["CustomerEvent", "EventEngine", "render_snapshot"]
