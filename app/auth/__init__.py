"""Módulo de autenticação Supabase e controle de acesso (RBAC)."""
from app.auth.rbac import (
    canonical_role,
    role_display_name,
    role_has_full_access,
    role_is_developer,
    resolve_user_role,
    get_user_permissions,
    set_user_permission,
    remove_user_permission,
    log_user_access,
    get_user_access_logs,
)
from app.auth.supabase_client import SupabaseAuthClient

__all__ = [
    "SupabaseAuthClient",
    "canonical_role",
    "role_display_name",
    "role_has_full_access",
    "role_is_developer",
    "resolve_user_role",
    "get_user_permissions",
    "set_user_permission",
    "remove_user_permission",
    "log_user_access",
    "get_user_access_logs",
]
