"""Private attachment storage and local malware screening."""
from __future__ import annotations

import hashlib
import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException

if TYPE_CHECKING:
    from .api import Evidence

PREFIX = b"FL-EV1\x00"
UNAVAILABLE = "Evidence protection is unavailable. Please try again later."
UNVERIFIED = "This attachment could not be verified."


@dataclass(frozen=True)
class ClamAV:
    path: str
    timeout: float = 5.0

    def _connect(self) -> socket.socket:
        if not hasattr(socket, "AF_UNIX"):
            raise OSError("Local scanner sockets are unavailable.")
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            stream.settimeout(self.timeout)
            stream.connect(self.path)
            return stream
        except OSError:
            stream.close()
            raise

    def scan(self, content: bytes) -> None:
        deadline = monotonic() + self.timeout
        reply = bytearray()
        try:
            with self._connect() as stream:
                stream.settimeout(max(0, deadline - monotonic()))
                stream.sendall(b"zINSTREAM\x00" + len(content).to_bytes(4, "big") + content + bytes(4))
                while len(reply) <= 4096:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    stream.settimeout(remaining)
                    block = stream.recv(4097 - len(reply))
                    if not block:
                        break
                    reply.extend(block)
        except OSError:
            raise HTTPException(503, UNAVAILABLE) from None
        if reply.startswith(b"stream: ") and reply.endswith(b" FOUND\x00"):
            raise HTTPException(422, "The malware scanner blocked this file.")
        if reply != b"stream: OK\x00":
            raise HTTPException(503, UNAVAILABLE)


def metadata(record: Evidence) -> bytes:
    values = [record.id, record.feedback_id, record.author_id, record.filename, record.media_type, record.caption, record.digest]
    return PREFIX + json.dumps(values, separators=(",", ":")).encode()


@dataclass(frozen=True)
class EvidenceProtection:
    cipher: AESGCM | None = None
    scanner: ClamAV | None = None
    synthetic: bool = False

    @classmethod
    def from_environment(cls, demo: bool) -> EvidenceProtection:
        key_path = os.getenv("FEEDBACK_LOOP_EVIDENCE_KEY_FILE")
        socket_path = os.getenv("FEEDBACK_LOOP_CLAMD_SOCKET")
        if key_path is None and socket_path is None:
            return cls(synthetic=demo)
        if not key_path or not socket_path or not Path(key_path).is_absolute() or not Path(socket_path).is_absolute():
            raise ValueError("Configure absolute paths for both the evidence key file and ClamAV socket.")
        try:
            with Path(key_path).open("rb") as source:
                key = source.read(33)
        except OSError:
            raise ValueError("The evidence key could not be loaded.") from None
        if len(key) != 32:
            raise ValueError("The evidence key must contain exactly 32 raw bytes.")
        return cls(AESGCM(key), ClamAV(socket_path))

    def scan(self, content: bytes) -> None:
        if self.synthetic:
            return
        if self.scanner is None or self.cipher is None:
            raise HTTPException(503, UNAVAILABLE)
        self.scanner.scan(content)

    def seal(self, record: Evidence, content: bytes) -> bytes:
        if self.synthetic:
            return content
        if self.cipher is None:
            raise HTTPException(503, UNAVAILABLE)
        nonce = os.urandom(12)
        return PREFIX + nonce + self.cipher.encrypt(nonce, content, metadata(record))

    def open(self, record: Evidence) -> bytes:
        content = record.data
        if not self.synthetic:
            if self.cipher is None:
                raise HTTPException(503, UNAVAILABLE)
            if not content.startswith(PREFIX):
                raise HTTPException(409, UNVERIFIED)
            body = content[len(PREFIX):]
            try:
                content = self.cipher.decrypt(body[:12], body[12:], metadata(record))
            except (InvalidTag, ValueError):
                raise HTTPException(409, UNVERIFIED) from None
        if hashlib.sha256(content).hexdigest() != record.digest:
            raise HTTPException(409, UNVERIFIED)
        return content
