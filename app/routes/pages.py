"""Rotas de página HTML modular (Jinja2) e healthcheck."""
from __future__ import annotations

import base64
import time
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from app.auth.supabase_client import SupabaseAuthClient
from app.config import APP_SUBTITLE, APP_TITLE, get_settings
from app.domain.units import ECO_ORDER, UNIT_META, unit_display_name, unit_icon_html
from app.services.portfolio import get_portfolio_snapshot

router = APIRouter()
_SETTINGS = get_settings()
templates = Jinja2Templates(directory=str(_SETTINGS["templates_dir"]))


def _img_data_uri(filename: str, mime: str = "image/png") -> str:
    p = _SETTINGS["static_dir"] / filename
    if p.exists() and p.stat().st_size < 2 * 1024 * 1024:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    return f"/{filename}"


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    snap = get_portfolio_snapshot()
    sb = SupabaseAuthClient()
    unit_tabs = [
        {
            "unit": u,
            "tone": UNIT_META[u]["tone"],
            "icon_html": unit_icon_html(u),
            "label": unit_display_name(u, for_subtab=True),
            "full": unit_display_name(u, for_subtab=False),
        }
        for u in ECO_ORDER
    ]
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "app_title": APP_TITLE,
            "app_subtitle": APP_SUBTITLE,
            "cache_bust": int(time.time()),
            "supabase_configured": sb.is_configured,
            "radar_logo_src": _img_data_uri("radar_inovacao_logo.png"),
            "cimatec_logo_src": _img_data_uri("logotipo-SENAI-CIMATEC-Vjul2025 1.png"),
            "unit_tabs": unit_tabs,
            "eco_order": list(ECO_ORDER),
            "last_update_str": snap["last_update_str"],
            "current_year": time.strftime("%Y"),
        },
    )


@router.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "runtime": "python-fastapi"}


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    icon_path = _SETTINGS["static_dir"] / "radar_inovacao_logo.png"
    if icon_path.exists():
        return FileResponse(str(icon_path))
    return HTMLResponse("", status_code=204)
