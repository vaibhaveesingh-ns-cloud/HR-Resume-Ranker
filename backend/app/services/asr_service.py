"""Speech-to-text (ASR) integration helpers."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import httpx
from fastapi import UploadFile


class ASRServiceError(RuntimeError):
    """Raised when the ASR service fails to transcribe audio."""


class ASRService:
    """Helper around OpenAI's speech-to-text transcription endpoint."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        endpoint: str = "https://api.openai.com/v1/audio/transcriptions",
    ) -> None:
        self.api_key = (api_key or os.getenv("OPENAI_API_KEY", "")).strip()
        self.model = model or os.getenv("OPENAI_ASR_MODEL", "gpt-4o-mini-transcribe")
        self.timeout = timeout or float(os.getenv("OPENAI_TIMEOUT", "60") or 60)
        self.endpoint = endpoint

    # ------------------------------------------------------------------
    # Properties & helpers
    # ------------------------------------------------------------------
    @property
    def is_configured(self) -> bool:
        """Return True when an API key is available."""

        return bool(self.api_key)

    def _headers(self) -> Dict[str, str]:
        if not self.api_key:
            raise ASRServiceError("OPENAI_API_KEY is not configured")
        return {
            "Authorization": f"Bearer {self.api_key}",
        }

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    async def transcribe_upload(
        self,
        upload: UploadFile,
        *,
        prompt: Optional[str] = None,
        response_format: str = "json",
        temperature: Optional[float] = None,
    ) -> Any:
        """Transcribe an :class:`UploadFile` using OpenAI's Whisper API."""

        file_bytes = await upload.read()
        return await self.transcribe_bytes(
            file_bytes,
            filename=upload.filename or "audio",
            content_type=upload.content_type,
            prompt=prompt,
            response_format=response_format,
            temperature=temperature,
        )

    async def transcribe_bytes(
        self,
        file_bytes: bytes,
        *,
        filename: str = "audio",
        content_type: Optional[str] = None,
        prompt: Optional[str] = None,
        response_format: str = "json",
        temperature: Optional[float] = None,
    ) -> Any:
        """Transcribe bytes from an audio payload.

        Parameters
        ----------
        file_bytes:
            Audio content encoded as bytes.
        filename:
            Name that will be sent to OpenAI.
        content_type:
            MIME type for the audio payload. Defaults to ``application/octet-stream``.
        prompt:
            Optional prompt to guide the transcription.
        response_format:
            OpenAI response format (``json``, ``text``, ``verbose_json``...).
        temperature:
            Optional sampling temperature supported by OpenAI's API.
        """

        if not file_bytes:
            raise ASRServiceError("Audio payload is empty")

        data: Dict[str, Any] = {"model": self.model, "response_format": response_format}
        if prompt:
            data["prompt"] = prompt
        if temperature is not None:
            data["temperature"] = temperature

        files = {
            "file": (
                filename,
                file_bytes,
                content_type or "application/octet-stream",
            )
        }

        timeout = httpx.Timeout(self.timeout)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                self.endpoint,
                headers=self._headers(),
                data=data,
                files=files,
            )

        if response.status_code >= 400:
            raise ASRServiceError(
                f"ASR request failed ({response.status_code}): {response.text.strip()}"
            )

        if response_format == "json":
            return response.json()
        return response.text

    async def __call__(self, upload: UploadFile, **kwargs: Any) -> Any:
        """Allow the service to be used as a callable helper."""

        return await self.transcribe_upload(upload, **kwargs)


asr_service = ASRService()


__all__ = ["ASRService", "ASRServiceError", "asr_service"]
