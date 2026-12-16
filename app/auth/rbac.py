"""Controle de acesso (RBAC), resolução de cargos e auditoria local."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.auth.supabase_client import SupabaseAuthClient
from app.config import get_settings
from app.domain.text_search import normalize_text

ROLE_FULL_ACCESS: dict[str, tuple[str, ...]] = {
    "diretoria": ("diretoria", "diretor", "diretora", "admin", "administrator", "administrador", "curador", "coordenacao", "coordenador", "diretoria/dev"),
    "superintendencia": ("superintendencia", "superintendente"),
    "desenvolvedor": ("desenvolvedor", "desenvolvedores", "desenvolvedora", "dev", "developer"),
}
ROLE_READER = ("leitor", "usuario", "user", "viewer", "pesquisador")


def _normalize_role(x: Any) -> str:
    txt = normalize_text(x or "")
    return re.sub(r"[^a-z/]", "", txt)


def canonical_role(x: Any) -> str:
    r = _normalize_role(x)
    if not r:
        return ""
    for canon, aliases in ROLE_FULL_ACCESS.items():
        if r in aliases:
            return canon
    if r in ROLE_READER:
        return "leitor"
    return ""


def role_has_full_access(x: Any) -> bool:
    return canonical_role(x) in ROLE_FULL_ACCESS


def role_is_developer(x: Any) -> bool:
    return canonical_role(x) == "desenvolvedor"


def role_display_name(x: Any) -> str:
    return {
        "diretoria": "Diretoria",
        "superintendencia": "Superintendência",
        "desenvolvedor": "Desenvolvedores",
        "leitor": "Leitor / Pesquisador",
    }.get(canonical_role(x), "Leitor / Pesquisador")


def resolve_user_role(
    user: dict[str, Any] | None,
    access_token: str | None = None,
    db: Any = None,
    client: SupabaseAuthClient | None = None,
) -> str:
    if not user:
        return "leitor"
    cached = canonical_role(user.get("cargo"))
    if cached:
        return cached

    email = str(user.get("email") or "").strip().lower()
    dev_emails = get_settings()["dev_emails"]

    sb = client or SupabaseAuthClient()
    if access_token and sb.is_configured:
        sb_role = canonical_role(sb.get_user_role_from_db(user.get("id"), email, access_token=access_token))
        if sb_role:
            if sb_role == "leitor" and email and email in dev_emails:
                return "diretoria"
            return sb_role

    if email and email in dev_emails:
        return "diretoria"

    if db is not None and email:
        try:
            rows = db.query("SELECT role FROM user_permissions WHERE lower(email) = lower(?)", [email])
            if rows:
                r = canonical_role(rows[0].get("role"))
                if r in ROLE_FULL_ACCESS:
                    return r
        except Exception:
            pass

    for meta_key in ("app_metadata", "user_metadata"):
        meta = user.get(meta_key)
        if isinstance(meta, dict):
            r = canonical_role(meta.get("role"))
            if r in ROLE_FULL_ACCESS:
                return r
            if meta.get("is_admin") or meta.get("is_dev"):
                return "diretoria"

    return "leitor"


def set_user_permission(db: Any, email: str, role: str = "usuario") -> bool:
    em = str(email or "").strip().lower()
    if not em or db is None:
        return False
    rl = str(role or "usuario").strip().lower()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute(
        "INSERT INTO user_permissions (email, role, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(email) DO UPDATE SET role = excluded.role, updated_at = excluded.updated_at",
        [em, rl, now_str],
    )
    return True


def remove_user_permission(db: Any, email: str) -> bool:
    em = str(email or "").strip().lower()
    if not em or db is None:
        return False
    return db.execute("DELETE FROM user_permissions WHERE lower(email) = lower(?)", [em]) > 0


def get_user_permissions(db: Any) -> list[dict[str, Any]]:
    if db is None:
        return []
    return db.query("SELECT email, role, updated_at FROM user_permissions ORDER BY email ASC")


def log_user_access(db: Any, user: dict[str, Any] | None, action: str, details: str = "") -> None:
    if db is None:
        return
    u = user or {}
    uid = str(u.get("id") or "anônimo")
    email = str(u.get("email") or "anônimo")
    role = canonical_role(u.get("cargo")) or (
        "leitor" if action in {"RECUPERAR_SENHA", "CADASTRO"} or email == "recuperado" else resolve_user_role(u, db=db)
    )
    if role == "leitor":
        role = "usuario"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        db.execute(
            "INSERT INTO user_access_logs (user_id, email, role, action, details, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            [uid, email, role, str(action), str(details or ""), now_str],
        )
    except Exception:
        pass


def get_user_access_logs(db: Any, limit: int = 200) -> list[dict[str, Any]]:
    if db is None:
        return []
    return db.query("SELECT id, timestamp, email, role, action, details FROM user_access_logs ORDER BY id DESC LIMIT ?", [int(limit)])
