"""Configurações centrais e carregamento de variáveis de ambiente."""
from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Carrega .env local (e .Renviron como fallback de compatibilidade local)
for env_file in (BASE_DIR / ".env", BASE_DIR / ".Renviron"):
    if env_file.exists():
        load_dotenv(env_file, override=False)


def app_path(*parts: str) -> Path:
    return BASE_DIR.joinpath(*parts)


def env_str(name: str, default: str = "") -> str:
    val = os.getenv(name)
    return val.strip() if isinstance(val, str) else default


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "sim", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except (ValueError, AttributeError):
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except (ValueError, AttributeError):
        return default


@lru_cache(maxsize=1)
def get_settings() -> dict:
    is_vercel = bool(env_str("VERCEL"))
    writable_dir = (Path(tempfile.gettempdir()) / "radar_da_inovacao") if is_vercel else BASE_DIR
    sqlite_env = env_str("SQLITE_DB_PATH")
    db_path = str(app_path(sqlite_env)) if sqlite_env else str(writable_dir / "funding_intelligence.sqlite")
    return {
        "base_dir": BASE_DIR,
        "is_vercel": is_vercel,
        "db_path": db_path,
        "database_url": env_str("DATABASE_URL"),
        "supabase_url": env_str("SUPABASE_URL"),
        "supabase_anon_key": env_str("SUPABASE_ANON_KEY") or env_str("SUPABASE_KEY"),
        "app_url": env_str("APP_URL", "http://127.0.0.1:8765"),
        "dev_emails": [
            e.strip().lower()
            for e in (env_str("SUPABASE_DEV_EMAILS") + "," + env_str("ADMIN_EMAILS")).split(",")
            if e.strip()
        ],
        "ai_max_chars": env_int("AI_MAX_CHARS", 12000),
        "scrape_workers": env_int("SCRAPE_WORKERS", 4),
        "scrape_domain_delay": env_float("SCRAPE_DOMAIN_DELAY", 2.0),
        "scrape_diff_delay": env_float("SCRAPE_DIFF_DELAY", 0.5),
        "eu_api_proxy_url": env_str("EU_API_PROXY_URL"),
        "demo_mode": env_bool("FI_DEMO_MODE", False),
        "auto_scheduler_enabled": env_bool("AUTO_SCHEDULER_ENABLED", not is_vercel),
        "logs_dir": writable_dir / "logs",
        "exports_dir": writable_dir / "data_exports",
        "static_dir": app_path("static"),
        "templates_dir": app_path("app", "templates"),
        "docs_dir": app_path("docs"),
        "report_templates_dir": app_path("templates"),
    }


STATUS_TZ_NAME = "America/Sao_Paulo"
APP_TITLE = (
    "QFUNDING · Plataforma piloto de prospecção de oportunidades de financiamento "
    "de atividades acadêmicas e de colaboração internacional em projetos de pesquisa para o "
    "ecossistema SENAI CIMATEC."
)
APP_SUBTITLE = (
    "Plataforma piloto de prospecção de oportunidades de financiamento de atividades acadêmicas "
    "e de colaboração internacional em projetos de pesquisa para o ecossistema SENAI CIMATEC."
)
