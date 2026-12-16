"""Dependências de sessão/autenticação e RBAC para as rotas FastAPI."""
from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import Depends, Header, HTTPException, Request, status

from app.auth.rbac import canonical_role, resolve_user_role, role_display_name, role_has_full_access, role_is_developer
from app.auth.supabase_client import SupabaseAuthClient
from app.db import get_db

_SESSION_LOCK = threading.RLock()
_SESSION_CACHE: dict[str, dict[str, Any]] = {}


def cache_user_session(access_token: str, user: dict[str, Any]) -> None:
    if not access_token or not user:
        return
    with _SESSION_LOCK:
        _SESSION_CACHE[access_token] = {"user": user, "ts": time.monotonic()}


def drop_cached_session(access_token: str | None) -> None:
    if not access_token:
        return
    with _SESSION_LOCK:
        _SESSION_CACHE.pop(access_token, None)


def _extract_token(request: Request, authorization: str | None = None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    cookie_tok = request.cookies.get("radar_access_token")
    if cookie_tok:
        return cookie_tok.strip()
    return ""


def get_current_user(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any] | None:
    token = _extract_token(request, authorization)
    if not token:
        return None
    with _SESSION_LOCK:
        entry = _SESSION_CACHE.get(token)
        if entry and (time.monotonic() - entry["ts"]) < 600:
            return entry["user"]

    sb = SupabaseAuthClient()
    user = sb.get_user(token)
    if not user:
        return None
    db = get_db()
    role = resolve_user_role(user, access_token=token, db=db, client=sb)
    enriched = {
        **user,
        "access_token": token,
        "cargo": role,
        "role_label": role_display_name(role),
        "is_dev_diretoria": role_has_full_access(role),
        "is_developer": role_is_developer(role),
    }
    cache_user_session(token, enriched)
    return enriched


def require_user(user: dict[str, Any] | None = Depends(get_current_user)) -> dict[str, Any]:
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão expirada ou não autenticada.")
    return user


def require_full_access(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if not user.get("is_dev_diretoria"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito à Diretoria, Superintendência ou Desenvolvedores.")
    return user


def require_developer(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if not user.get("is_developer"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso exclusivo do perfil Desenvolvedor.")
    return user
