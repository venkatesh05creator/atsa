"""OCR integration using Windows 11 built-in WinRT OcrEngine (zero model downloads)."""

from __future__ import annotations

import asyncio
from typing import Protocol

from PIL import Image

from .models import OcrTextRegion


class OcrBackend(Protocol):
    async def recognize(self, image: Image.Image) -> list[OcrTextRegion]: ...


class WindowsWinRtOcrBackend:
    """Real Windows.Media.Ocr backend. Never fabricates text when unavailable."""

    def is_available(self) -> bool:
        try:
            from winrt.windows.media.ocr import OcrEngine

            engine = OcrEngine.try_create_from_user_profile_languages()
            return engine is not None
        except Exception:
            return False

    async def recognize(self, image: Image.Image) -> list[OcrTextRegion]:
        from winrt.windows.graphics.imaging import (
            BitmapAlphaMode,
            BitmapPixelFormat,
            SoftwareBitmap,
        )
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter

        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise RuntimeError("Windows OCR engine unavailable for current user profile languages.")

        rgba = image.convert("RGBA")
        width, height = rgba.size
        raw_bytes = rgba.tobytes()

        writer = DataWriter()
        writer.write_bytes(raw_bytes)
        ibuffer = writer.detach_buffer()

        bitmap = SoftwareBitmap.create_copy_from_buffer(
            ibuffer,
            BitmapPixelFormat.RGBA8,
            width,
            height,
            BitmapAlphaMode.PREMULTIPLIED,
        )

        result = await engine.recognize_async(bitmap)
        regions: list[OcrTextRegion] = []
        for line in result.lines:
            words = list(line.words)
            if not words:
                continue
            left = min(int(w.bounding_rect.x) for w in words)
            top = min(int(w.bounding_rect.y) for w in words)
            right = max(int(w.bounding_rect.x + w.bounding_rect.width) for w in words)
            bottom = max(int(w.bounding_rect.y + w.bounding_rect.height) for w in words)
            regions.append(
                OcrTextRegion(
                    text=str(line.text),
                    bounds=(left, top, right, bottom),
                    confidence=0.85,
                    untrusted_input=True,
                )
            )
        return regions

    def recognize_sync(self, image: Image.Image) -> list[OcrTextRegion]:
        return asyncio.run(self.recognize(image))
