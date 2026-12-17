"""Получение видео: веб-камера, файл, RTSP."""

from smartvision_core.video.factory import SourceSpec, SourceType, create_source
from smartvision_core.video.reader import FramePacket, FrameReader, ReaderStatus
from smartvision_core.video.security import mask_url
from smartvision_core.video.sources import (
    FileSource,
    RTSPSource,
    VideoSource,
    VideoSourceError,
    WebcamSource,
)

__all__ = [
    "FileSource",
    "FramePacket",
    "FrameReader",
    "RTSPSource",
    "ReaderStatus",
    "SourceSpec",
    "SourceType",
    "VideoSource",
    "VideoSourceError",
    "WebcamSource",
    "create_source",
    "mask_url",
]
