"""События по результатам анализа кадров."""

from smartvision_core.events.engine import CustomerEvent, EventEngine
from smartvision_core.events.roles import RoleConfig
from smartvision_core.events.snapshot import render_snapshot

__all__ = ["CustomerEvent", "EventEngine", "RoleConfig", "render_snapshot"]
