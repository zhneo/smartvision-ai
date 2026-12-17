"""Экспериментальное определение действий с товаром (этап 5).

Взял с полки, положил в корзину, вернул на полку — по движению кистей рук
(модель позы) и положению корзин и тележек (детектор предметов). Точность
не гарантируется до проверки на записях конкретного магазина; по умолчанию
выключено (SV_ACTIONS_ENABLED=false).
"""

from smartvision_core.actions.analyzer import ActionAnalyzer, ActionConfig, ActionEvent
from smartvision_core.actions.containers import Container, ContainerSource

__all__ = ["ActionAnalyzer", "ActionConfig", "ActionEvent", "Container", "ContainerSource"]
