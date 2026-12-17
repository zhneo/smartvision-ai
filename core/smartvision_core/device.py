"""Выбор устройства для нейросети: CPU или видеокарта NVIDIA."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def resolve_device(requested: str) -> str:
    """Превращает 'cpu' | 'cuda' | 'cuda:N' | 'auto' в реальное устройство.

    Если запрошена видеокарта, но CUDA недоступна (например, установлена
    CPU-сборка torch), работаем на CPU и пишем предупреждение.
    """
    import torch

    value = (requested or "cpu").strip().lower()
    if value == "auto":
        return "cuda:0" if torch.cuda.is_available() else "cpu"
    if value.startswith("cuda") or value.isdigit():
        if not torch.cuda.is_available():
            log.warning(
                "Запрошено устройство '%s', но CUDA недоступна (torch %s). Работаю на CPU. "
                "Для видеокарты установите CUDA-сборку torch: scripts\\setup.ps1 -Gpu",
                requested,
                torch.__version__,
            )
            return "cpu"
        return "cuda:0" if value in ("cuda", "0") else value
    if value != "cpu":
        log.warning("Неизвестное устройство '%s', использую CPU", requested)
    return "cpu"
