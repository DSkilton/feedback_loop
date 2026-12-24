"""Microsoft Entra OIDC adapter.

Off by default. No self-registration, no implicit learner/staff role assignment.
Tenant, app roles, and a College-approved identity mapping are all required.

This adapter is not sufficient on its own for production use: College tenant
configuration, managed HTTPS hosting, roster verification, retention and a
safeguarding/DPIA review are still explicit release gates.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

ROLE_CLAIMS = {
    "learner": "Feedback.Learner",
    "tutor": "Feedback.Tutor",
    "admin": "Feedback.Quality",
}


SESSION_LIMIT = 8 * 60 * 60
BASE_FIELDS = {"user_id", "role"}
PROFILE_FIELDS = BASE_FIELDS | {"name", "enabled", "cohorts", "valid_from", "valid_until"}
LOCAL_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate identity mapping key.")
        result[key] = value
    return result


def read_mapping(path: Path) -> dict:
    try:
        entries = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        if not isinstance(entries, dict):
            raise ValueError
        mapping = {}
        users = set()
        for key, entry in entries.items():
            oid = str(UUID(key))
            if oid != key.lower() or oid in mapping or not isinstance(entry, dict):
                raise ValueError
            if set(entry) not in (BASE_FIELDS, PROFILE_FIELDS) or entry["role"] not in ROLE_CLAIMS:
                raise ValueError
            if not LOCAL_ID.fullmatch(entry["user_id"]) or entry["user_id"] in users:
                raise ValueError
            if "cohorts" in entry:
                cohorts, name = entry["cohorts"], entry["name"]
                if entry["role"] == "admin" or type(entry["enabled"]) is not bool:
                    raise ValueError
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or not name.isprintable():
                    raise ValueError
                if not isinstance(cohorts, list) or not all(LOCAL_ID.fullmatch(c) for c in cohorts):
                    raise ValueError
                if len(set(cohorts)) != len(cohorts) or (entry["enabled"] and not cohorts):
                    raise ValueError
                start = date.fromisoformat(entry["valid_from"])
                end = date.fromisoformat(entry["valid_until"])
                if start.isoformat() != entry["valid_from"] or end.isoformat() != entry["valid_until"] or start > end:
                    raise ValueError
            users.add(entry["user_id"])
            mapping[oid] = entry
        return mapping
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError("Approved identity mapping is unavailable, invalid or ambiguous.") from None


def effective(entry: dict, today: date) -> bool:
    if "enabled" not in entry:
        return True
    return entry["enabled"] and date.fromisoformat(entry["valid_from"]) <= today <= date.fromisoformat(entry["valid_until"])


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class EntraConfig:
    tenant_id: str
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    session_secret: str = field(repr=False)
    allowlist: dict[str, dict] = field(repr=False)
    allowlist_path: Path | None = None

    @classmethod
    def from_env(cls) -> "EntraConfig":
        tenant = str(UUID(os.environ["FEEDBACK_LOOP_ENTRA_TENANT_ID"]))
        client = str(UUID(os.environ["FEEDBACK_LOOP_ENTRA_CLIENT_ID"]))
        redirect = os.environ["FEEDBACK_LOOP_ENTRA_REDIRECT_URI"]
        secret = os.environ["FEEDBACK_LOOP_ENTRA_CLIENT_SECRET"]
        cookie_secret = os.environ["FEEDBACK_LOOP_SESSION_SECRET"]
        path = Path(os.environ["FEEDBACK_LOOP_ENTRA_ALLOWLIST_PATH"])
        parsed = urlsplit(redirect)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment:
            raise ValueError("A dedicated HTTPS callback is required.")
        if parsed.path != "/auth/callback" or any(c.isspace() or c == "\\" for c in redirect):
            raise ValueError("Invalid Entra callback.")
        if len(cookie_secret.strip()) < 32 or len(secret.strip()) < 12 or cookie_secret == secret:
            raise ValueError("Configure separate OIDC client and cookie secrets.")
        return cls(tenant, client, secret, redirect, cookie_secret, read_mapping(path), path)

    def current_mapping(self) -> dict:
        return read_mapping(self.allowlist_path) if self.allowlist_path else self.allowlist

    def active_mapping(self) -> dict:
        today = datetime.now(timezone.utc).date()
        return {key: value for key, value in self.current_mapping().items() if effective(value, today)}

    def revision(self, mapping) -> str:
        stamp = self.allowlist_path.stat().st_mtime_ns if self.allowlist_path else None
        return fingerprint([self.tenant_id, self.client_id, mapping, stamp])


def _approve(claims: dict, config: EntraConfig, mapping: dict) -> dict:
    issuer = f"https://login.microsoftonline.com/{config.tenant_id}/v2.0"
    if claims.get("tid") != config.tenant_id or claims.get("iss") != issuer or claims.get("aud") != config.client_id:
        raise ValueError("Incorrect tenant or audience.")
    oid = str(UUID(str(claims.get("oid"))))
    entry = mapping.get(oid)
    if not entry or not effective(entry, datetime.now(timezone.utc).date()):
        raise ValueError("Account is not enrolled in the pilot.")
    roles = claims.get("roles")
    if not isinstance(roles, list) or any(not isinstance(role, str) for role in roles):
        raise ValueError("Invalid role claims.")
    if set(roles).intersection(ROLE_CLAIMS.values()) != {ROLE_CLAIMS[entry["role"]]}:
        raise ValueError("A single matching Feedback Loop application role is required.")
    return {"oid": oid, "user_id": entry["user_id"], "role": entry["role"]}


def approved_identity(claims: dict, config: EntraConfig) -> dict:
    """Only use claims validated by the OIDC client."""
    return _approve(claims, config, config.current_mapping())


def session_identity(request: Request, config: EntraConfig) -> dict | None:
    session = request.session
    expires, oid = session.get("expires"), session.get("oid")
    if type(expires) is not int or expires <= time.time() or not isinstance(oid, str):
        return None
    try:
        mapping = config.current_mapping()
        if session.get("revision") != config.revision(mapping):
            return None
    except (OSError, ValueError):
        return None
    entry = mapping.get(oid)
    if not entry or not effective(entry, datetime.now(timezone.utc).date()):
        return None
    if session.get("user_id") != entry["user_id"] or session.get("role") != entry["role"]:
        return None
    return {**entry, "oid": oid, "tenant_id": config.tenant_id}


def verify_csrf(request: Request) -> None:
    expected = request.session.get("csrf")
    supplied = request.headers.get("X-CSRF-Token", "")
    if not isinstance(expected, str) or not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
        raise HTTPException(403, "Missing or invalid request token.")


def configure_entra_routes(app: FastAPI, config: EntraConfig) -> None:
    """Register validated OIDC login/logout and HTTPS-only signed sessions."""
    from authlib.integrations.starlette_client import OAuth

    oauth = OAuth()
    oauth.register(
        name="college",
        client_id=config.client_id,
        client_secret=config.client_secret,
        server_metadata_url=(
            f"https://login.microsoftonline.com/{config.tenant_id}/v2.0/"
            ".well-known/openid-configuration"
        ),
        client_kwargs={"scope": "openid profile", "code_challenge_method": "S256"},
    )
    app.add_middleware(
        SessionMiddleware, secret_key=config.session_secret,
        session_cookie="feedback_loop_session",
        same_site="lax", https_only=True, max_age=SESSION_LIMIT,
    )

    @app.get("/auth/login")
    async def login(request: Request):
        request.session.clear()
        return await oauth.college.authorize_redirect(request, config.redirect_uri)

    @app.get("/auth/callback")
    async def callback(request: Request):
        try:
            token = await oauth.college.authorize_access_token(request)
            claims = token.get("userinfo")
            if claims is None:
                raise ValueError("Verified OIDC identity token missing.")
            snapshot = config.current_mapping()
            identity = _approve(dict(claims), config, snapshot)
            expiry = claims.get("exp")
            now = int(time.time())
            if type(expiry) is not int or expiry <= now:
                raise ValueError("A current ID token is required.")
            identity["expires"] = min(expiry, now + SESSION_LIMIT)
            identity["revision"] = config.revision(snapshot)
        except Exception:
            request.session.clear()
            raise HTTPException(403, "Sign-in could not be approved.") from None

        request.session.clear()
        request.session.update(identity)
        request.session["csrf"] = secrets.token_urlsafe(32)
        return RedirectResponse("/", status_code=303)

    @app.post("/auth/logout")
    async def logout(request: Request):
        verify_csrf(request)
        request.session.clear()
        return {"success": True}
