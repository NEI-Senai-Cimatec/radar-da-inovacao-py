"""Cliente HTTP REST para Supabase GoTrue e PostgREST (perfis/RBAC)."""
from __future__ import annotations

from typing import Any
import httpx

from app.config import get_settings


class SupabaseAuthClient:
    """Wrapper sobre API REST do Supabase com timeout e tradução de erros em PT-BR."""

    def __init__(self, url: str | None = None, anon_key: str | None = None) -> None:
        settings = get_settings()
        self.url = (url if url is not None else settings["supabase_url"]).rstrip("/")
        self.anon_key = anon_key if anon_key is not None else settings["supabase_anon_key"]

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.anon_key)

    def _headers(self, token: str | None = None) -> dict[str, str]:
        h = {"apikey": self.anon_key, "Content-Type": "application/json"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    def authenticate(self, email: str, password: str) -> dict[str, Any]:
        email = (email or "").strip()
        if not email or not password:
            return {"success": False, "message": "Por favor, informe e-mail e senha."}
        if not self.is_configured:
            return {"success": False, "message": "Configuração do Supabase ausente."}
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    f"{self.url}/auth/v1/token",
                    params={"grant_type": "password"},
                    headers=self._headers(),
                    json={"email": email, "password": password},
                )
        except Exception as exc:
            return {"success": False, "message": f"Erro ao conectar ao Supabase: {exc}"}

        data = r.json() if r.content else {}
        if r.status_code == 200 and data.get("access_token"):
            return {
                "success": True,
                "access_token": data["access_token"],
                "refresh_token": data.get("refresh_token"),
                "expires_in": data.get("expires_in"),
                "user": data.get("user") or {"email": email},
            }

        raw = str(data.get("error_description") or data.get("msg") or data.get("message") or "")
        low = raw.lower()
        if "invalid login credentials" in low:
            msg = "E-mail ou senha incorretos."
        elif "email not confirmed" in low:
            msg = "E-mail ainda não confirmado. Verifique sua caixa de entrada."
        elif "too many requests" in low:
            msg = "Muitas tentativas de login. Aguarde alguns instantes e tente novamente."
        else:
            msg = raw or f"Falha na autenticação (HTTP {r.status_code})."
        return {"success": False, "message": msg, "status_code": r.status_code}

    def sign_up(self, email: str, password: str) -> dict[str, Any]:
        email = (email or "").strip()
        if not email or not password:
            return {"success": False, "message": "Por favor, preencha o e-mail institucional e defina uma senha."}
        if len(password) < 6:
            return {"success": False, "message": "A senha deve ter no mínimo 6 caracteres."}
        if not self.is_configured:
            return {"success": False, "message": "Configuração do Supabase ausente."}
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    f"{self.url}/auth/v1/signup",
                    headers=self._headers(),
                    json={"email": email, "password": password},
                )
        except Exception as exc:
            return {"success": False, "message": f"Não foi possível conectar ao servidor Supabase: {exc}"}

        data = r.json() if r.content else {}
        if r.status_code in {200, 201}:
            user = data.get("user") or data
            has_tok = bool(data.get("access_token"))
            msg = (
                "Conta criada com sucesso! Acesso concedido como Leitor."
                if has_tok
                else "Conta criada com sucesso! Caso a confirmação de e-mail esteja ativada no seu Supabase, verifique sua caixa de entrada antes de entrar."
            )
            return {
                "success": True,
                "user": user,
                "access_token": data.get("access_token"),
                "refresh_token": data.get("refresh_token"),
                "auto_login": has_tok,
                "message": msg,
            }

        raw = str(data.get("msg") or data.get("error_description") or data.get("message") or "")
        low = raw.lower()
        if "already registered" in low or "user already exists" in low or "email already in use" in low:
            msg = "Este e-mail já está cadastrado no sistema. Por favor, acesse a aba 'Entrar' para fazer login."
        elif "at least 6 characters" in low or "weak_password" in low:
            msg = "A senha deve conter no mínimo 6 caracteres."
        elif "valid email" in low or "invalid email" in low:
            msg = "Por favor, informe um endereço de e-mail institucional válido."
        elif "signups not allowed" in low:
            msg = "Novos cadastros públicos estão desabilitados no projeto Supabase."
        else:
            msg = raw or f"Não foi possível concluir o cadastro (HTTP {r.status_code})."
        return {"success": False, "message": msg, "status_code": r.status_code}

    def sign_out(self, access_token: str) -> None:
        if not self.is_configured or not access_token:
            return
        try:
            with httpx.Client(timeout=10.0) as client:
                client.post(f"{self.url}/auth/v1/logout", headers=self._headers(access_token))
        except Exception:
            pass

    def request_password_reset(self, email: str, redirect_to: str | None = None) -> dict[str, Any]:
        email = (email or "").strip()
        if not email:
            return {"success": False, "message": "Informe o e-mail cadastrado."}
        if not self.is_configured:
            return {"success": False, "message": "Configuração do Supabase ausente."}
        payload: dict[str, Any] = {"email": email}
        params = {"redirect_to": redirect_to} if redirect_to else None
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    f"{self.url}/auth/v1/recover",
                    params=params,
                    headers=self._headers(),
                    json=payload,
                )
        except Exception as exc:
            return {"success": False, "message": f"Erro ao enviar solicitação de recuperação: {exc}"}

        if r.status_code in {200, 204}:
            return {"success": True, "message": "Se o e-mail estiver cadastrado, um link de redefinição foi enviado para sua caixa de entrada."}
        data = r.json() if r.content else {}
        return {"success": False, "message": str(data.get("msg") or data.get("message") or f"Erro HTTP {r.status_code}")}

    def update_password(self, access_token: str, new_password: str) -> dict[str, Any]:
        if len(new_password or "") < 6:
            return {"success": False, "message": "A nova senha deve ter no mínimo 6 caracteres."}
        if not self.is_configured or not access_token:
            return {"success": False, "message": "Sessão inválida para alterar senha."}
        token = access_token.strip()
        try:
            with httpx.Client(timeout=15.0) as client:
                if token.count(".") < 2:
                    vr = client.post(
                        f"{self.url}/auth/v1/verify",
                        headers=self._headers(),
                        json={"token_hash": token, "type": "recovery"},
                    )
                    if vr.status_code == 200 and vr.json().get("access_token"):
                        token = vr.json()["access_token"]
                r = client.put(
                    f"{self.url}/auth/v1/user",
                    headers=self._headers(token),
                    json={"password": new_password},
                )
        except Exception as exc:
            return {"success": False, "message": f"Erro ao atualizar senha: {exc}"}

        if r.status_code == 200:
            return {"success": True, "message": "Senha alterada com sucesso!"}
        data = r.json() if r.content else {}
        return {"success": False, "message": str(data.get("msg") or data.get("message") or f"Falha ao atualizar senha (HTTP {r.status_code}).")}

    def get_user(self, access_token: str) -> dict[str, Any] | None:
        if not self.is_configured or not access_token:
            return None
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.get(f"{self.url}/auth/v1/user", headers=self._headers(access_token))
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    def refresh_session(self, refresh_token: str) -> dict[str, Any] | None:
        if not self.is_configured or not refresh_token:
            return None
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.post(
                    f"{self.url}/auth/v1/token",
                    params={"grant_type": "refresh_token"},
                    headers=self._headers(),
                    json={"refresh_token": refresh_token},
                )
            if r.status_code == 200 and r.json().get("access_token"):
                return r.json()
        except Exception:
            pass
        return None

    def get_user_role_from_db(self, user_id: str | None, email: str | None, access_token: str | None = None) -> str:
        if not self.is_configured or not access_token:
            return ""
        try:
            with httpx.Client(timeout=10.0) as client:
                if user_id:
                    r = client.get(
                        f"{self.url}/rest/v1/perfis",
                        params={"id": f"eq.{user_id}", "select": "cargo"},
                        headers=self._headers(access_token),
                    )
                    if r.status_code == 200 and r.json():
                        return str(r.json()[0].get("cargo") or "")
                if email:
                    r = client.get(
                        f"{self.url}/rest/v1/perfis",
                        params={"email": f"eq.{email}", "select": "cargo"},
                        headers=self._headers(access_token),
                    )
                    if r.status_code == 200 and r.json():
                        return str(r.json()[0].get("cargo") or "")
        except Exception:
            pass
        return ""

    def dev_list_users(self, access_token: str) -> list[dict[str, Any]]:
        if not self.is_configured or not access_token:
            return []
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(f"{self.url}/rest/v1/rpc/dev_listar_usuarios", headers=self._headers(access_token), json={})
                if r.status_code == 200:
                    return r.json() or []
                r2 = client.get(
                    f"{self.url}/rest/v1/perfis",
                    params={"select": "id,email,cargo,criado_em,atualizado_em", "order": "email.asc"},
                    headers=self._headers(access_token),
                )
                if r2.status_code == 200:
                    return r2.json() or []
        except Exception:
            pass
        return []

    def dev_update_user_role(self, access_token: str, target_user_id: str, new_role: str) -> dict[str, Any]:
        if not self.is_configured or not access_token:
            return {"success": False, "message": "Supabase não configurado."}
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    f"{self.url}/rest/v1/rpc/dev_atualizar_cargo_usuario",
                    headers=self._headers(access_token),
                    json={"p_user_id": target_user_id, "p_novo_cargo": new_role},
                )
                if r.status_code in {200, 204}:
                    return {"success": True, "message": "Cargo atualizado no Supabase."}
                r2 = client.patch(
                    f"{self.url}/rest/v1/perfis",
                    params={"id": f"eq.{target_user_id}"},
                    headers={**self._headers(access_token), "Prefer": "return=representation"},
                    json={"cargo": new_role},
                )
                if r2.status_code in {200, 204}:
                    return {"success": True, "message": "Cargo atualizado na tabela perfis."}
                return {"success": False, "message": f"Erro ao atualizar cargo (HTTP {r2.status_code})."}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    def dev_list_audit_logs(self, access_token: str, limit: int = 100) -> list[dict[str, Any]]:
        if not self.is_configured or not access_token:
            return []
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.get(
                    f"{self.url}/rest/v1/perfis_audit_logs",
                    params={"select": "*", "order": "criado_em.desc", "limit": str(limit)},
                    headers=self._headers(access_token),
                )
                if r.status_code == 200:
                    return r.json() or []
        except Exception:
            pass
        return []
