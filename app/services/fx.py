"""Conversão diária de moedas (EUR, USD, GBP, CAD -> BRL) com cache por data."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.config import STATUS_TZ_NAME
from app.domain.status import format_br_number

_FX_TZ = ZoneInfo(STATUS_TZ_NAME)
_FX_LOCK = threading.RLock()
_FX_CACHE: dict[str, Any] = {"date": "", "payload": None}

# Taxas de contingência caso as APIs externas estejam indisponíveis/offline
DEFAULT_FX_RATES: dict[str, float] = {
    "BRL": 1.0,
    "USD": 5.75,
    "EUR": 6.10,
    "GBP": 7.25,
    "CAD": 4.10,
}

_CURRENCY_SYMBOLS: dict[str, str] = {
    "BRL": "R$ ",
    "USD": "US$ ",
    "EUR": "€ ",
    "GBP": "£ ",
    "CAD": "CAD ",
}


def _today_brt_str() -> str:
    return datetime.now(_FX_TZ).strftime("%Y-%m-%d")


def _fetch_awesomeapi(timeout: float = 1.5) -> dict[str, float] | None:
    url = "https://economia.awesomeapi.com.br/json/last/USD-BRL,EUR-BRL,GBP-BRL,CAD-BRL"
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        resp = client.get(url, headers={"Accept": "application/json", "User-Agent": "RadarInovacao/12.0"})
        if resp.status_code != 200:
            return None
        data = resp.json() or {}
    rates = {"BRL": 1.0}
    for code in ("USD", "EUR", "GBP", "CAD"):
        entry = data.get(f"{code}BRL")
        if isinstance(entry, dict):
            try:
                bid = float(entry.get("bid") or entry.get("ask") or 0)
                if bid > 0:
                    rates[code] = bid
            except (TypeError, ValueError):
                pass
    if "USD" in rates and "EUR" in rates:
        for k, v in DEFAULT_FX_RATES.items():
            rates.setdefault(k, v)
        return rates
    return None


def _fetch_frankfurter(timeout: float = 1.5) -> dict[str, float] | None:
    url = "https://api.frankfurter.app/latest?base=BRL&symbols=USD,EUR,GBP,CAD"
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        resp = client.get(url, headers={"Accept": "application/json", "User-Agent": "RadarInovacao/12.0"})
        if resp.status_code != 200:
            return None
        data = resp.json() or {}
    raw_rates = data.get("rates") or {}
    rates = {"BRL": 1.0}
    for code in ("USD", "EUR", "GBP", "CAD"):
        try:
            inv = float(raw_rates.get(code) or 0)
            if inv > 0:
                rates[code] = round(1.0 / inv, 6)
        except (TypeError, ValueError):
            pass
    if "USD" in rates and "EUR" in rates:
        for k, v in DEFAULT_FX_RATES.items():
            rates.setdefault(k, v)
        return rates
    return None


def _fx_cache_file() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "logs" / "fx_cache.json"


def get_fx_rates(force_refresh: bool = False) -> dict[str, Any]:
    """Retorna taxas do dia em BRL (USD, EUR, GBP, CAD) com cache diário em memória e disco."""
    today_str = _today_brt_str()
    with _FX_LOCK:
        cached = _FX_CACHE.get("payload")
        if not force_refresh and cached is not None and _FX_CACHE.get("date") == today_str:
            return cached

    cache_path = _fx_cache_file()
    if not force_refresh and cache_path.exists():
        try:
            disk = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(disk, dict) and disk.get("date") == today_str and isinstance(disk.get("rates"), dict):
                with _FX_LOCK:
                    _FX_CACHE["date"] = today_str
                    _FX_CACHE["payload"] = disk
                return disk
        except Exception:
            pass

    if os.getenv("RADAR_OFFLINE_FX", "").strip().lower() in {"1", "true", "yes"}:
        payload = {"date": today_str, "source": "fallback", "rates": dict(DEFAULT_FX_RATES)}
        with _FX_LOCK:
            _FX_CACHE["date"] = today_str
            _FX_CACHE["payload"] = payload
        return payload

    rates: dict[str, float] | None = None
    source = "fallback"
    for candidate_source, fn in (("awesomeapi", _fetch_awesomeapi), ("frankfurter", _fetch_frankfurter)):
        try:
            res = fn()
            if res:
                rates = res
                source = candidate_source
                break
        except Exception:
            continue

    payload = {
        "date": today_str,
        "source": source,
        "rates": rates or dict(DEFAULT_FX_RATES),
    }
    with _FX_LOCK:
        _FX_CACHE["date"] = today_str
        _FX_CACHE["payload"] = payload
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass
    return payload


def detect_currency(moeda: Any = None, valor_texto: Any = None) -> str:
    m = str(moeda or "").strip().upper()
    if m in {"BRL", "USD", "EUR", "GBP", "CAD"}:
        return m
    if m in {"R$", "REAL", "REAIS"}:
        return "BRL"
    if m in {"US$", "$", "DOLAR", "DÓLAR", "DOLLAR", "DOLLARS"}:
        return "USD"
    if m in {"€", "EURO", "EUROS"}:
        return "EUR"
    if m in {"£", "LIBRA", "POUND"}:
        return "GBP"

    txt = str(valor_texto or "").strip()
    low = txt.lower()
    if "€" in txt or re.search(r"\beur(?:o|os)?\b", low):
        return "EUR"
    if "r$" in low or re.search(r"\bbrl\b|\breais\b", low):
        return "BRL"
    if "cad" in low or "c$" in low:
        return "CAD"
    if "£" in txt or "gbp" in low:
        return "GBP"
    if "us$" in low or "$" in txt or re.search(r"\busd\b|\bdolar(?:es)?\b|\bdollars?\b", low):
        return "USD"
    return "BRL"


def parse_numeric_amount(valor: Any = None, valor_texto: Any = None) -> float | None:
    if valor is not None:
        try:
            num = float(valor)
            if num == num and num > 0:
                return num
        except (TypeError, ValueError):
            pass

    txt = str(valor_texto or "").strip()
    if not txt or txt.lower() in {"na", "none", "null", "nao informado", "não informado", "-"}:
        return None
    m = re.search(r"(\d[\d.,]*)", txt)
    if not m:
        return None
    num_s = m.group(1)
    # Normaliza separadores BR/EU vs US
    if "," in num_s and "." in num_s:
        if num_s.rfind(",") > num_s.rfind("."):
            num_s = num_s.replace(".", "").replace(",", ".")
        else:
            num_s = num_s.replace(",", "")
    elif "," in num_s:
        parts = num_s.split(",")
        if len(parts[-1]) <= 2:
            num_s = num_s.replace(",", ".")
        else:
            num_s = num_s.replace(",", "")
    elif "." in num_s:
        parts = num_s.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[-1]) == 3):
            num_s = num_s.replace(".", "")
    try:
        num = float(num_s)
        return num if (num == num and num > 0) else None
    except ValueError:
        return None


def convert_value_to_brl(
    valor: Any = None,
    moeda: Any = "BRL",
    valor_texto: Any = None,
    fx_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Converte o valor numérico da oportunidade para BRL usando a cotação do dia."""
    fx = fx_payload or get_fx_rates()
    rates: dict[str, float] = fx.get("rates") or DEFAULT_FX_RATES
    fx_date = str(fx.get("date") or _today_brt_str())
    fx_source = str(fx.get("source") or "fallback")

    orig_cur = detect_currency(moeda, valor_texto)
    num = parse_numeric_amount(valor, valor_texto)
    if num is None or num <= 0:
        vt = str(valor_texto or "").strip()
        if vt and vt.lower() not in {"na", "nao informado", "não informado", "-", "none", "null"}:
            return {
                "valor_brl": None,
                "valor_brl_display": vt,
                "valor_original_display": "",
                "moeda_original": orig_cur,
                "fx_rate": float(rates.get(orig_cur, 1.0)),
                "fx_date": fx_date,
                "fx_source": fx_source,
            }
        return {
            "valor_brl": None,
            "valor_brl_display": "Não informado",
            "valor_original_display": "",
            "moeda_original": orig_cur,
            "fx_rate": float(rates.get(orig_cur, 1.0)),
            "fx_date": fx_date,
            "fx_source": fx_source,
        }

    rate = float(rates.get(orig_cur, 1.0))
    orig_sym = _CURRENCY_SYMBOLS.get(orig_cur, f"{orig_cur} ")
    orig_disp = f"{orig_sym}{format_br_number(num, digits=2)}"
    val_brl = round(num * rate, 2)
    brl_disp = f"R$ {format_br_number(val_brl, digits=2)}"

    return {
        "valor_brl": val_brl,
        "valor_brl_display": brl_disp,
        "valor_original_display": "" if orig_cur == "BRL" else orig_disp,
        "moeda_original": orig_cur,
        "fx_rate": rate,
        "fx_date": fx_date,
        "fx_source": fx_source,
    }
