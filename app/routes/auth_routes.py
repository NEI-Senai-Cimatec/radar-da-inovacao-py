"""Rotas de autenticação Supabase, restauração de sessão e troca de senha."""
from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.auth.rbac import log_user_access, resolve_user_role, role_display_name, role_has_full_access, role_is_developer
from app.auth.supabase_client import SupabaseAuthClient
from app.config import get_settings
from app.db import get_db
from app.routes.deps import cache_user_session, drop_cached_session, get_current_user, require_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginReq(BaseModel):
    email: str
    password: str


class SignupReq(BaseModel):
    email: str
    password: str
    password_confirm: str = ""


class RecoverReq(BaseModel):
    email: str
    redirect_to: str | None = None


class ResetPwdReq(BaseModel):
    password: str
    access_token: str


class RestoreReq(BaseModel):
    access_token: str = ""
    refresh_token: str = ""


class ChangePwdReq(BaseModel):
    new_password: str
    confirm_password: str = ""


def _enrich_session_payload(user: dict[str, Any], access_token: str, refresh_token: str | None) -> dict[str, Any]:
    db = get_db()
    sb = SupabaseAuthClient()
    role = resolve_user_role(user, access_token=access_token, db=db, client=sb)
    enriched = {
        **user,
        "access_token": access_token,
        "cargo": role,
        "role_label": role_display_name(role),
        "is_dev_diretoria": role_has_full_access(role),
        "is_developer": role_is_developer(role),
    }
    cache_user_session(access_token, enriched)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token or "",
        "user": {
            "id": enriched.get("id"),
            "email": enriched.get("email"),
            "cargo": role,
            "role": role,
            "role_label": enriched["role_label"],
            "is_dev_diretoria": enriched["is_dev_diretoria"],
            "is_developer": enriched["is_developer"],
        },
    }


@router.post("/login")
def login(body: LoginReq, response: Response) -> dict[str, Any]:
    sb = SupabaseAuthClient()
    res = sb.authenticate(body.email, body.password)
    if not res.get("success"):
        return res
    session_data = _enrich_session_payload(res["user"], res["access_token"], res.get("refresh_token"))
    threading.Thread(
        target=lambda: log_user_access(get_db(), session_data["user"], "LOGIN", "Acesso via e-mail/senha"),
        daemon=True,
    ).start()
    response.set_cookie("radar_access_token", res["access_token"], httponly=True, samesite="lax", max_age=86400 * 7)
    return {"success": True, "session": session_data}


@router.post("/signup")
def signup(body: SignupReq, response: Response) -> dict[str, Any]:
    if body.password_confirm and body.password != body.password_confirm:
        return {"success": False, "message": "As senhas digitadas não coincidem."}
    sb = SupabaseAuthClient()
    res = sb.sign_up(body.email, body.password)
    if not res.get("success"):
        return res
    log_user_access(get_db(), {"email": body.email, "cargo": "leitor"}, "CADASTRO", "Novo cadastro institucional")
    if res.get("auto_login") and res.get("access_token"):
        session_data = _enrich_session_payload(res["user"], res["access_token"], res.get("refresh_token"))
        response.set_cookie("radar_access_token", res["access_token"], httponly=True, samesite="lax", max_age=86400 * 7)
        return {"success": True, "auto_login": True, "message": res["message"], "session": session_data}
    return {"success": True, "auto_login": False, "message": res["message"]}


@router.post("/recover")
def recover(body: RecoverReq) -> dict[str, Any]:
    sb = SupabaseAuthClient()
    redir = body.redirect_to or get_settings()["app_url"]
    res = sb.request_password_reset(body.email, redirect_to=redir)
    if res.get("success"):
        log_user_access(get_db(), {"email": body.email, "cargo": "leitor"}, "RECUPERAR_SENHA", "Solicitou recuperação de senha")
    return res


@router.post("/reset-password")
def reset_password(body: ResetPwdReq) -> dict[str, Any]:
    sb = SupabaseAuthClient()
    return sb.update_password(body.access_token, body.password)


@router.post("/restore")
def restore(body: RestoreReq, request: Request, response: Response) -> dict[str, Any]:
    tok = (body.access_token or "").strip() or request.cookies.get("radar_access_token", "").strip()
    sb = SupabaseAuthClient()
    user = sb.get_user(tok) if tok else None
    new_tok = tok
    new_ref = body.refresh_token
    if not user and body.refresh_token:
        ref = sb.refresh_session(body.refresh_token)
        if ref and ref.get("access_token"):
            new_tok = ref["access_token"]
            new_ref = ref.get("refresh_token") or body.refresh_token
            user = ref.get("user") or sb.get_user(new_tok)
    if not user or not new_tok:
        response.delete_cookie("radar_access_token")
        return {"success": False, "message": "Sessão inválida ou expirada."}
    session_data = _enrich_session_payload(user, new_tok, new_ref)
    response.set_cookie("radar_access_token", new_tok, httponly=True, samesite="lax", max_age=86400 * 7)
    return {"success": True, "session": session_data}


@router.post("/change-password")
def change_password(body: ChangePwdReq, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if body.confirm_password and body.new_password != body.confirm_password:
        return {"success": False, "message": "A confirmação de senha não confere."}
    sb = SupabaseAuthClient()
    res = sb.update_password(user["access_token"], body.new_password)
    if res.get("success"):
        log_user_access(get_db(), user, "ALTERAR_SENHA", "Alterou senha pelo painel")
    return res


@router.post("/logout")
def logout(response: Response, user: dict[str, Any] | None = Depends(get_current_user)) -> dict[str, Any]:
    if user:
        SupabaseAuthClient().sign_out(user.get("access_token") or "")
        drop_cached_session(user.get("access_token"))
        log_user_access(get_db(), user, "LOGOUT", "Encerrou sessão")
    response.delete_cookie("radar_access_token")
    return {"success": True}
