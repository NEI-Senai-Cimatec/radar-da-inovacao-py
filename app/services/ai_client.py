"""Cliente multi-provedor de IA com circuit breaker, rate limiter, vision e tradução."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote

import httpx

from app.domain.adherence import evaluate_nucleus_heuristic, derive_campus_from_levels, NUCLEUS_SPECS
from app.domain.text_search import sanitize_utf8_text, trim_for_ai

AI_KEY_ENV = {
    "bluesminds": "BLUESMINDS_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}

AI_DEFAULT_MODEL = {
    "bluesminds": "moonshotai/kimi-k2.6",
    "gemini": "gemini-1.5-flash",
    "openai": "gpt-4o-mini",
    "nvidia": "poolside/laguna-xs-2.1",
    "anthropic": "claude-3-5-haiku-latest",
    "groq": "llama-3.3-70b-versatile",
    "openrouter": "liquid/lfm-2.5-2.6b:free",
    "deepseek": "deepseek-chat",
}

AI_DEFAULT_URL = {
    "bluesminds": "https://api.bluesminds.com/v1/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    "openai": "https://api.openai.com/v1/chat/completions",
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "deepseek": "https://api.deepseek.com/v1/chat/completions",
}

FALLBACK_ORDER = ("groq", "openai", "gemini", "anthropic", "nvidia", "deepseek", "openrouter", "bluesminds")

_CIRCUIT_LOCK = threading.Lock()
_CIRCUIT_STATE: dict[str, dict[str, Any]] = {}


def redact_secrets(text: str | None) -> str:
    if not text:
        return ""
    s = str(text)
    for pat in (
        r"Bearer\s+[A-Za-z0-9\-._~+/]+=*",
        r"sk-[A-Za-z0-9\-_]{10,}",
        r"gsk_[A-Za-z0-9\-_]{10,}",
        r"AIza[0-9A-Za-z\-_]{15,}",
        r"nvapi-[A-Za-z0-9\-_]{10,}",
        r"(?i)(api[_-]?key|apikey|authorization|x-api-key|x-goog-api-key)\s*[:=]\s*[^\s,;\"']+",
    ):
        s = re.sub(pat, "[REDACTED]", s)
    return s


def get_ai_config(provider: str | None = None) -> dict[str, Any]:
    prov = (provider or os.getenv("AI_PROVIDER") or "groq").strip().lower()
    if prov not in AI_KEY_ENV:
        prov = "groq"
    env_var = AI_KEY_ENV[prov]
    api_key = os.getenv(env_var, "").strip() or (os.getenv("AI_API_KEY", "").strip() if not provider else "")
    model = (os.getenv("AI_MODEL", "").strip() if not provider else "") or AI_DEFAULT_MODEL[prov]
    raw_url = (os.getenv("AI_API_URL", "").strip() if not provider else "") or AI_DEFAULT_URL[prov]
    url = raw_url.replace("{model}", model)
    return {
        "provider": prov,
        "api_key": api_key,
        "model": model,
        "url": url,
        "configured": bool(api_key),
    }


def is_provider_available(provider: str) -> bool:
    with _CIRCUIT_LOCK:
        st = _CIRCUIT_STATE.get(provider)
        if not st:
            return True
        if st.get("cooldown_until", 0.0) > time.time():
            return False
        return True


def record_ai_failure(provider: str) -> None:
    with _CIRCUIT_LOCK:
        st = _CIRCUIT_STATE.setdefault(provider, {"failures": 0, "cooldown_until": 0.0})
        st["failures"] += 1
        if st["failures"] >= 3:
            st["cooldown_until"] = time.time() + 300.0


def reset_ai_provider(provider: str) -> None:
    with _CIRCUIT_LOCK:
        _CIRCUIT_STATE.pop(provider, None)


def build_ai_fallback_chain(primary: str | None = None) -> list[dict[str, Any]]:
    prim = (primary or os.getenv("AI_PROVIDER") or "groq").strip().lower()
    ordered = [prim] + [p for p in FALLBACK_ORDER if p != prim]
    chain = []
    for p in ordered:
        cfg = get_ai_config(p)
        if cfg["configured"] and is_provider_available(p):
            chain.append(cfg)
    return chain


def ai_available() -> bool:
    return len(build_ai_fallback_chain()) > 0


def _perform_ai_http(cfg: dict[str, Any], prompt: str, system_prompt: str = "", timeout: float = 35.0) -> str | None:
    prov = cfg["provider"]
    headers: dict[str, str] = {"Content-Type": "application/json"}
    payload: dict[str, Any]
    if prov == "gemini":
        headers["x-goog-api-key"] = cfg["api_key"]
        full_prompt = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt
        payload = {"contents": [{"parts": [{"text": full_prompt}]}]}
    elif prov == "anthropic":
        headers["x-api-key"] = cfg["api_key"]
        headers["anthropic-version"] = "2023-06-01"
        payload = {
            "model": cfg["model"],
            "max_tokens": 2048,
            "system": system_prompt or "Responda apenas JSON válido.",
            "messages": [{"role": "user", "content": prompt}],
        }
    else:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
        msgs = []
        if system_prompt:
            msgs.append({"role": "system", "content": system_prompt})
        msgs.append({"role": "user", "content": prompt})
        payload = {"model": cfg["model"], "messages": msgs, "temperature": 0.1}

    with httpx.Client(timeout=timeout) as client:
        r = client.post(cfg["url"], headers=headers, json=payload)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {redact_secrets(r.text[:200])}")
    data = r.json()
    if prov == "gemini":
        return data["candidates"][0]["content"]["parts"][0]["text"]
    if prov == "anthropic":
        return data["content"][0]["text"]
    return data["choices"][0]["message"]["content"]


def ai_request_with_fallback(prompt: str, system_prompt: str = "") -> tuple[str | None, str | None]:
    chain = build_ai_fallback_chain()
    for cfg in chain:
        try:
            text = _perform_ai_http(cfg, prompt, system_prompt=system_prompt)
            reset_ai_provider(cfg["provider"])
            return text, cfg["provider"]
        except Exception:
            record_ai_failure(cfg["provider"])
            continue
    return None, None


def ai_request_vision(prompt: str, image_b64: str, mime: str = "image/png") -> str | None:
    chain = [c for c in build_ai_fallback_chain() if c["provider"] != "gemini"]
    for cfg in chain:
        prov = cfg["provider"]
        headers = {"Content-Type": "application/json"}
        try:
            if prov == "anthropic":
                headers["x-api-key"] = cfg["api_key"]
                headers["anthropic-version"] = "2023-06-01"
                payload = {
                    "model": cfg["model"],
                    "max_tokens": 1024,
                    "messages": [{"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": image_b64}},
                        {"type": "text", "text": prompt},
                    ]}],
                }
            else:
                headers["Authorization"] = f"Bearer {cfg['api_key']}"
                payload = {
                    "model": cfg["model"],
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
                    ]}],
                }
            with httpx.Client(timeout=40.0) as client:
                r = client.post(cfg["url"], headers=headers, json=payload)
            if r.status_code < 400:
                data = r.json()
                reset_ai_provider(prov)
                return data["content"][0]["text"] if prov == "anthropic" else data["choices"][0]["message"]["content"]
        except Exception:
            record_ai_failure(prov)
    return None


_RE_EN_WORDS = re.compile(
    r"\b(?:the|and|for|with|this|that|from|will|research|funding|program|programme|proposals?|eligible|applicants?|deadline|solicitation|support|projects?|development|innovation|call|under|which|are|have|into|between|through|about|including|applications?|award|awards)\b",
    re.IGNORECASE,
)
_RE_PT_WORDS = re.compile(
    r"\b(?:para|com|não|nao|são|sao|dos|das|uma|como|pelo|pela|edital|chamada|pesquisa|inovação|inovacao|fomento|apoio|projetos?|desenvolvimento|inscrições|inscricoes|submissão|submissao)\b",
    re.IGNORECASE,
)


def needs_pt_translation(text: str, idioma: str = "") -> bool:
    txt = sanitize_utf8_text(text).strip()
    if not txt or txt.lower() in {"não informado", "nao informado", "na", "-"}:
        return False
    lang = (idioma or "").strip().lower()
    en_hits = len(_RE_EN_WORDS.findall(txt))
    pt_hits = len(_RE_PT_WORDS.findall(txt))
    if lang.startswith(("en", "de", "fr", "es")) and pt_hits == 0:
        return True
    return en_hits >= 2 and en_hits > pt_hits


def translate_text_pt(text: str) -> str:
    txt = sanitize_utf8_text(text).strip()
    if not txt:
        return ""
    url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=pt&dt=t&q={quote(txt[:4500])}"
    try:
        with httpx.Client(timeout=12.0) as client:
            r = client.get(url)
        if r.status_code == 200:
            parsed = r.json()
            chunks = [seg[0] for seg in (parsed[0] or []) if seg and seg[0]]
            if chunks:
                return "".join(chunks)
    except Exception:
        pass
    return txt


def translate_records_to_pt_br(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    translate_flag = os.getenv("AI_TRANSLATE_EU", "true").strip().lower() != "false"
    if not translate_flag:
        return rows
    out = []
    for row in rows:
        r = dict(row)
        lang = str(r.get("idioma") or "").strip().lower()
        desc_res = str(r.get("descricao_resumida") or "").strip()
        desc_comp = str(r.get("descricao_completa") or "").strip()
        elig = str(r.get("elegibilidade") or "").strip()
        if needs_pt_translation(desc_res, lang):
            r["descricao_resumida"] = translate_text_pt(desc_res)
            r["idioma"] = "pt"
        if needs_pt_translation(desc_comp, lang):
            r["descricao_completa"] = translate_text_pt(desc_comp)
            r["idioma"] = "pt"
        if needs_pt_translation(elig, lang):
            r["elegibilidade"] = translate_text_pt(elig)
        out.append(r)
    return out


def evaluate_all_nuclei_for_row(row: dict[str, Any], use_ai: bool = False) -> dict[str, Any]:
    r = dict(row)
    tit = str(r.get("titulo") or "")
    desc = str(r.get("descricao_resumida") or r.get("descricao_completa") or "")
    for nuc in NUCLEUS_SPECS:
        res = evaluate_nucleus_heuristic(nuc, tit, desc)
        r.update(res)
    if use_ai and ai_available():
        prompt = (
            "Classifique brevemente em JSON os campos campus (lista dentre Mar, Sertão, Aeroespacial, Digital, Sede e Park, Startups, Universidade), "
            f"tipo_oportunidade e palavras_chave para:\nTítulo: {tit}\nResumo: {trim_for_ai(desc, max_chars=2500)}"
        )
        raw, _ = ai_request_with_fallback(prompt)
        if raw:
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                try:
                    parsed = json.loads(m.group(0))
                    if parsed.get("palavras_chave") and not r.get("palavras_chave"):
                        r["palavras_chave"] = ", ".join(parsed["palavras_chave"]) if isinstance(parsed["palavras_chave"], list) else str(parsed["palavras_chave"])
                except Exception:
                    pass
    if not r.get("campus"):
        r["campus"] = derive_campus_from_levels(r)
    return r


def enrich_records_parallel(rows: list[dict[str, Any]], use_ai: bool = False, workers: int = 4) -> list[dict[str, Any]]:
    if not rows:
        return []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(rows)))) as pool:
        return list(pool.map(lambda r: evaluate_all_nuclei_for_row(r, use_ai=use_ai), rows))
