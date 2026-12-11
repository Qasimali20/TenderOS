from __future__ import annotations

from fastapi import HTTPException, UploadFile, status

from app.config import get_settings


async def read_upload(file: UploadFile) -> bytes:
    """Read an upload with a hard size cap, so an oversized body is rejected before it is buffered whole."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    chunks: list[bytes] = []
    size = 0
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                f"File exceeds the {get_settings().max_upload_mb} MB limit")
        chunks.append(chunk)
    return b"".join(chunks)
