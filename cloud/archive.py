"""Permanent archive of finished games: immutable JSON records written once.

S3 conditional writes (``If-None-Match: *``) make the write idempotent: a retry
finds the object already present (412) and verifies it is byte-identical.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any


class ArchiveMismatch(Exception):
    """An object already exists under the key with different content."""


class MemoryArchive:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail = False  # tests: simulate an S3 outage

    def put_once(self, key: str, body: bytes) -> None:
        if self.fail:
            raise ConnectionError("archive unavailable")
        existing = self.objects.get(key)
        if existing is None:
            self.objects[key] = body
        elif existing != body:
            raise ArchiveMismatch(key)


@dataclass
class S3Archive:
    bucket: str
    client: Any = field(default=None)

    def __post_init__(self) -> None:
        if self.client is None:
            import boto3
            from botocore.config import Config

            self.client = boto3.client("s3", config=Config(retries={"max_attempts": 3, "mode": "standard"},
                                                            connect_timeout=2, read_timeout=5))

    def put_once(self, key: str, body: bytes) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=body, IfNoneMatch="*",
                                   ContentType="application/json", ChecksumAlgorithm="SHA256")
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code not in ("PreconditionFailed", "412", "ConditionalRequestConflict", "409"):
                raise
            existing = self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
            if hashlib.sha256(existing).digest() != hashlib.sha256(body).digest():
                raise ArchiveMismatch(key) from exc
