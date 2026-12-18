"""Camada compartilhada de aquisição HTTP, rate-limiting, stealth/Playwright e extração PDF/OCR/HTML."""
from __future__ import annotations

import hashlib
import html as html_lib
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

import fitz  # PyMuPDF
import httpx
from bs4 import BeautifulSoup

from app.domain.schedule import extract_submission_deadline_strict
from app.domain.status import parse_date_safe
from app.domain.text_search import normalize_lines_ws, normalize_text, normalize_ws, sanitize_utf8_text
from app.domain.validation import classify_acquisition

_USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
)


def random_ua() -> str:
    return _USER_AGENTS[int(time.time()) % len(_USER_AGENTS)]


def build_scrape_headers(referer: str | None = None, accept: str | None = None) -> dict[str, str]:
    h = {
        "User-Agent": random_ua(),
        "Accept": accept or "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if referer:
        h["Referer"] = referer
    return h


def extract_domain(url: str | None) -> str:
    try:
        return urlsplit(str(url or "")).netloc.lower()
    except Exception:
        return ""


def resolve_url(base_url: str, href: str | None) -> str:
    h = str(href or "").strip()
    if not h or h.startswith("#") or h.lower().startswith("javascript:"):
        return ""
    return urljoin(base_url, h)


class DomainRateLimiter:
    def __init__(self, same_domain_delay: float = 2.0, diff_domain_delay: float = 0.5) -> None:
        self.same_domain_delay = float(os.getenv("SCRAPE_DOMAIN_DELAY", str(same_domain_delay)))
        self.diff_domain_delay = float(os.getenv("SCRAPE_DIFF_DELAY", str(diff_domain_delay)))
        self._lock = threading.Lock()
        self._last_domain_ts: dict[str, float] = {}
        self._last_global_ts: float = 0.0

    def wait(self, url: str) -> None:
        dom = extract_domain(url)
        with self._lock:
            now = time.monotonic()
            need_same = max(0.0, self.same_domain_delay - (now - self._last_domain_ts.get(dom, 0.0)))
            need_global = max(0.0, self.diff_domain_delay - (now - self._last_global_ts))
            sleep_for = max(need_same, need_global)
        if sleep_for > 0:
            time.sleep(min(sleep_for, 5.0))
        with self._lock:
            t = time.monotonic()
            self._last_domain_ts[dom] = t
            self._last_global_ts = t


_RATE_LIMITER = DomainRateLimiter()


def is_host_alive(url: str, timeout: float = 8.0) -> bool:
    dom = extract_domain(url)
    host = dom.split(":")[0]
    if not host:
        return False
    try:
        socket.getaddrinfo(host, 443 if url.startswith("https") else 80)
        return True
    except OSError:
        return False


def _needs_headless(url: str) -> bool:
    return bool(re.search(r"cordis|ec\.europa|eurekanetwork|research-and-innovation|worldlabs\.org", str(url or ""), re.IGNORECASE))


def unwrap_safelink(url: str) -> str:
    u = str(url or "").strip()
    if "safelinks.protection.outlook.com" in u.lower():
        try:
            qs = parse_qs(urlsplit(u).query)
            inner = (qs.get("url") or [None])[0]
            if inner:
                return unquote(str(inner)).strip()
        except Exception:
            pass
    return u


def _extract_meta_refresh_url(html_text: str, base_url: str) -> str:
    if not html_text or len(html_text) > 8000:
        return ""
    m = re.search(
        r"""<meta[^>]+http-equiv\s*=\s*["']?refresh["']?[^>]+content\s*=\s*["'][^"']*url\s*=\s*['"]?([^'">\s]+)""",
        html_text,
        re.IGNORECASE,
    )
    if not m:
        return ""
    return resolve_url(base_url, m.group(1).strip())


def fetch_stealth_curl_cffi(url: str, timeout: float = 25.0) -> dict[str, Any]:
    try:
        from curl_cffi import requests as cf_requests

        r = cf_requests.get(
            url,
            impersonate="chrome120",
            headers=build_scrape_headers(),
            timeout=timeout,
            allow_redirects=True,
        )
        return {"ok": r.status_code < 400, "status": r.status_code, "html": r.text, "final_url": str(r.url), "method": "curl_cffi"}
    except Exception as exc:
        return {"ok": False, "status": 0, "html": "", "final_url": url, "error": str(exc), "method": "curl_cffi"}


def fetch_playwright_page(url: str, timeout_ms: int = 30000) -> dict[str, Any]:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=random_ua())
            page = context.new_page()
            resp = page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            html = page.content()
            final_u = page.url
            st = resp.status if resp else 200
            browser.close()
        return {"ok": st < 400, "status": st, "html": html, "final_url": final_u, "method": "playwright"}
    except Exception as exc:
        return {"ok": False, "status": 0, "html": "", "final_url": url, "error": str(exc), "method": "playwright"}


def safe_request_page(
    url: str,
    timeout: float = 25.0,
    use_browser_fallback: bool = True,
    verify_ssl: bool = True,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    _RATE_LIMITER.wait(url)
    hdrs = build_scrape_headers()
    if headers:
        hdrs.update(headers)

    if use_browser_fallback and _needs_headless(url):
        pw = fetch_playwright_page(url)
        if pw.get("ok") and classify_acquisition(pw.get("html"), pw.get("status"))["ok"]:
            return pw

    err_msg = ""
    cur_url = unwrap_safelink(url)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, verify=verify_ssl) as client:
            r = client.get(cur_url, headers=hdrs)
            for _ in range(2):
                meta_next = _extract_meta_refresh_url(r.text, str(r.url))
                if not meta_next or meta_next == str(r.url):
                    break
                r = client.get(meta_next, headers=hdrs)
        acq = classify_acquisition(r.text, r.status_code)
        if acq["ok"]:
            return {
                "ok": True,
                "status": r.status_code,
                "html": r.text,
                "final_url": str(r.url),
                "redirecionamentos": len(r.history),
                "acq": acq,
                "method": "httpx",
            }
        cur_url = str(r.url) or cur_url
        err_msg = acq["reason"]
    except Exception as exc:
        err_msg = str(exc)

    if use_browser_fallback:
        cf = fetch_stealth_curl_cffi(cur_url, timeout=timeout)
        acq_cf = classify_acquisition(cf.get("html"), cf.get("status"), cf.get("error"))
        if cf.get("ok") and acq_cf["ok"]:
            cf["acq"] = acq_cf
            return cf

        pw = fetch_playwright_page(cur_url)
        acq_pw = classify_acquisition(pw.get("html"), pw.get("status"), pw.get("error"))
        if pw.get("ok") and acq_pw["ok"]:
            pw["acq"] = acq_pw
            return pw

    return {"ok": False, "status": 0, "html": "", "final_url": url, "error": err_msg, "acq": classify_acquisition("", 0, err_msg)}


def safe_request_page_us(url: str, timeout: float = 25.0, use_browser_fallback: bool = True) -> dict[str, Any]:
    res = safe_request_page(url, timeout=timeout, use_browser_fallback=use_browser_fallback)
    if res.get("ok"):
        return res
    proxy = os.getenv("EU_API_PROXY_URL", "").strip()
    if proxy:
        proxied_url = f"{proxy.rstrip('/')}?url={quote(url, safe='')}"
        p_res = safe_request_page(proxied_url, timeout=timeout, use_browser_fallback=False)
        if p_res.get("ok"):
            p_res["final_url"] = url
            return p_res
    return res


def get_eu_api_base_url() -> str:
    proxy = os.getenv("EU_API_PROXY_URL", "").strip()
    return proxy.rstrip("/") if proxy else "https://api.tech.ec.europa.eu/search-api/prod/rest"


def eu_api_request(url: str, body_data: str, timeout: float = 60.0, languages: str = '["en"]') -> dict[str, Any] | None:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Referer": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/",
        "Origin": "https://ec.europa.eu",
        "Accept": "application/json, text/plain, */*",
    }
    data = {"query": body_data, "languages": languages, "displayLanguage": "en"}
    for verify in (True, False):
        for _ in range(2):
            try:
                with httpx.Client(timeout=timeout, verify=verify) as client:
                    r = client.post(url, headers=headers, data=data)
                if r.status_code < 400 and r.content:
                    return r.json()
            except Exception:
                time.sleep(1.0)
    return None


def _has_ocr() -> bool:
    if shutil.which("tesseract"):
        return True
    try:
        import pytesseract  # noqa: F401
        return True
    except Exception:
        return False


def _ocr_image_bytes(raw_bytes: bytes) -> str:
    if not raw_bytes or not _has_ocr():
        return ""
    try:
        import pytesseract
        from PIL import Image
        import io

        img = Image.open(io.BytesIO(raw_bytes))
        for lang in ("por+eng", "eng"):
            try:
                txt = pytesseract.image_to_string(img, lang=lang)
                if txt and txt.strip():
                    return normalize_lines_ws(txt)
            except Exception:
                continue
    except Exception:
        pass
    tess = shutil.which("tesseract")
    if not tess:
        return ""
    for lang in ("por+eng", "eng"):
        try:
            proc = subprocess.run(
                [tess, "stdin", "stdout", "-l", lang],
                input=raw_bytes,
                capture_output=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                txt = proc.stdout.decode("utf-8", errors="ignore")
                if txt.strip():
                    return normalize_lines_ws(txt)
        except Exception:
            continue
    return ""


def extract_text_from_pdf_bytes(raw_bytes: bytes, max_pages: int = 25) -> str:
    if not raw_bytes:
        return ""
    try:
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        chunks = []
        for idx, page in enumerate(doc):
            if idx >= max_pages:
                break
            chunks.append(page.get_text("text"))
        raw_txt = html_lib.unescape("\n".join(chunks))
        clean_lines = [
            ln for ln in raw_txt.splitlines()
            if not re.search(r"\.{5,}", ln) and not re.match(r"^\s*\d+\s*$", ln)
        ]
        txt = normalize_lines_ws("\n".join(clean_lines))
        if len(txt) >= 80:
            return txt
        # PDF possivelmente digitalizado (imagem): tenta OCR nas primeiras páginas se tesseract estiver disponível
        if _has_ocr():
            ocr_chunks: list[str] = []
            for idx, page in enumerate(doc):
                if idx >= min(max_pages, 8):
                    break
                pix = page.get_pixmap(dpi=180)
                o_txt = _ocr_image_bytes(pix.tobytes("png"))
                if o_txt:
                    ocr_chunks.append(o_txt)
            ocr_joined = normalize_lines_ws("\n".join(ocr_chunks))
            if len(ocr_joined) > len(txt):
                return ocr_joined
        if len(txt) >= 30:
            return txt
    except Exception:
        pass
    return ""


def extract_text_from_pdf_url(pdf_url: str, timeout: float = 30.0, max_pages: int = 25) -> str:
    if not pdf_url:
        return ""
    _RATE_LIMITER.wait(pdf_url)
    for verify in (True, False):
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True, verify=verify) as client:
                r = client.get(pdf_url, headers=build_scrape_headers())
            if r.status_code < 400 and r.content:
                txt = extract_text_from_pdf_bytes(r.content, max_pages=max_pages)
                if txt:
                    return txt
        except Exception:
            continue
    return ""


def extract_text_from_doc_url(doc_url: str, timeout: float = 30.0, max_pages: int = 25) -> str:
    """Extrai texto de documentos .pdf, .docx ou .odt (incluindo URLs Liferay com UUID após a extensão)."""
    if not doc_url:
        return ""
    low = doc_url.lower()
    if re.search(r"\.pdf(?:[/?#]|$)", low) or ("download=true" in low and ".odt" not in low and ".docx" not in low):
        txt = extract_text_from_pdf_url(doc_url, timeout=timeout, max_pages=max_pages)
        if txt:
            return txt
    _RATE_LIMITER.wait(doc_url)
    for verify in (True, False):
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True, verify=verify) as client:
                r = client.get(doc_url, headers=build_scrape_headers())
            if r.status_code >= 400 or not r.content:
                continue
            ctype = (r.headers.get("content-type") or "").lower()
            raw = r.content
            if raw[:4] == b"%PDF" or "application/pdf" in ctype:
                return extract_text_from_pdf_bytes(raw, max_pages=max_pages)
            if ".docx" in low or "wordprocessingml" in ctype:
                import io
                from docx import Document

                doc = Document(io.BytesIO(raw))
                parts = [p.text for p in doc.paragraphs if p.text and p.text.strip()]
                for tbl in doc.tables:
                    for row in tbl.rows:
                        parts.append(" | ".join(c.text.strip() for c in row.cells if c.text.strip()))
                return normalize_lines_ws("\n".join(parts))
            if ".odt" in low or "opendocument.text" in ctype:
                import io
                import zipfile
                import xml.etree.ElementTree as ET

                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    if "content.xml" in zf.namelist():
                        xml_bytes = zf.read("content.xml")
                        root = ET.fromstring(xml_bytes)
                        return normalize_lines_ws(" ".join(root.itertext()))
        except Exception:
            continue
    return ""


def extract_structured_page_text(html_text: str) -> str:
    if not html_text:
        return ""
    soup = BeautifulSoup(html_text, "lxml")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    for tag in soup(["nav", "header", "footer"]):
        # Nunca remove wrapper que contém o conteúdo principal (ex.: portal FAPESP com <header> envolvendo <main>)
        if tag.find(["main", "article"]) is not None or tag.select_one("#content, .content, #content-core"):
            continue
        tag.decompose()
    for sel in (
        ".social-links", "#social-links", ".toggle-social-links", ".social-share",
        "#plone-document-byline", ".documentByLine", "#portal-breadcrumbs", ".breadcrumb",
        "#viewlet-above-content", "#viewlet-below-content", ".share-buttons",
        ".usa-banner", "[aria-label='Official government website']",
    ):
        for el in soup.select(sel):
            if el.find(["main", "article"]) is None:
                el.decompose()
    raw_txt = html_lib.unescape(soup.get_text("\n"))
    # Remove linhas de índice/sumário com pontinhos (..... 12) e banners .gov
    clean_lines = []
    for ln in raw_txt.splitlines():
        s_ln = ln.strip()
        if re.search(r"\.{5,}", s_ln):
            continue
        if re.search(r"an official website of the united states|here's how you know|official websites use \.gov|secure \.gov websites", s_ln, re.IGNORECASE):
            continue
        clean_lines.append(ln)
    return normalize_lines_ws("\n".join(clean_lines))


def extract_meta_title(html_text: str) -> str:
    if not html_text:
        return ""
    soup = BeautifulSoup(html_text, "lxml")
    for cand in (
        soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else "",
        soup.find("meta", attrs={"property": "og:title"}).get("content", "") if soup.find("meta", attrs={"property": "og:title"}) else "",
        soup.title.get_text(" ", strip=True) if soup.title else "",
    ):
        t = normalize_ws(html_lib.unescape(str(cand or "")))
        if len(t) > 3 and re.search(r"[A-Za-z0-9À-ÿ]{3,}", t):
            return t
    return ""


_SUMMARY_BOILERPLATE_RE = re.compile(
    r"proposal\s*&\s*award\s+policies|pappg|select\s+print\s+to\s+pdf|save\s+a\s+pdf\s+of\s+this\s+solicitation|"
    r"updated\s+its\s+research\s+security\s+policies|official\s+website\s+of\s+the\s+united\s+states|"
    r"here's\s+how\s+you\s+know|official\s+websites\s+use\s+\.gov|secure\s+\.gov\s+websites|"
    r"skip\s+to\s+main\s+content|enable\s+javascript|utilizamos\s+cookies|pol[íi]tica\s+de\s+privacidade|"
    r"pol[íi]tica\s+de\s+cookies|experi[êe]ncia\s+de\s+navega[çc][ãa]o|aceitar\s+(?:todos\s+os\s+)?cookies|"
    r"menu\s+de\s+acessibilidade|alto\s+contraste|vlibras|mapa\s+do\s+site|compartilhe\s+por|"
    r"navegador\s+n[ãa]o\s+consegue\s+exibir|todos\s+os\s+direitos\s+reservados|ir\s+para\s+o\s+conte[úu]do",
    re.IGNORECASE,
)

_SUMMARY_HEADING_PRIORITY_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\s*[-–.)]?\s*)?(?:do\s+objeto|objeto(?:\s+da\s+chamada|\s+do\s+edital)?|"
    r"do\s+objetivo|objetivos?|resumo(?:\s+executivo)?|s[íi]ntese|sinopse|apresenta[çc][ãa]o|"
    r"finalidade|sobre\s+(?:o\s+edital|a\s+chamada|o\s+programa)|introdu[çc][ãa]o|"
    r"synopsis|program\s+summary|executive\s+summary|summary|overview|abstract|"
    r"funding\s+opportunity\s+description|purpose|scope|background|description)\b[:\s\-–]*",
    re.IGNORECASE,
)

_SUMMARY_CONTEXT_SIGNAL_RE = re.compile(
    r"\b(?:tem\s+por\s+objeto|tem\s+como\s+objetivo|visa\s+apoiar|destina-se\s+a|selecionar\s+propostas|"
    r"apoio\s+financeiro|conceder\s+bolsas|fomentar|subven[çc][ãa]o|"
    r"aims\s+to|seeks\s+to|invests\s+in|supports\s+research|invites\s+proposals|provides\s+funding|intended\s+to)\b",
    re.IGNORECASE,
)


def extract_best_summary(
    full_text: str | None = "",
    html_text: str = "",
    title: str = "",
    max_chars: int = 700,
) -> str:
    """Lê todo o conteúdo extraído (HTML + anexos) e pontua blocos para escolher o melhor resumo/objeto."""
    candidates: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    clean_title = normalize_text(title)

    def _add_candidate(raw_txt: str, bonus: int = 0, order: int = 0) -> None:
        txt = normalize_ws(html_lib.unescape(re.sub(r"\s+", " ", str(raw_txt or ""))))
        txt = re.sub(r"^\s*(?:Synopsis|Summary|Overview|Objeto|Do\s+Objeto|Resumo|Objetivo|Apresenta[çc][ãa]o)\s*[:\-–]\s*", "", txt, flags=re.IGNORECASE).strip()
        if len(txt) < 40 or _SUMMARY_BOILERPLATE_RE.search(txt) or re.search(r"\.{5,}", txt):
            return
        nt = normalize_text(txt)
        if not nt or nt in seen:
            return
        seen.add(nt)
        if clean_title and (nt == clean_title or (len(nt) < len(clean_title) + 25 and clean_title in nt)):
            return
        score = bonus
        if _SUMMARY_HEADING_PRIORITY_RE.search(raw_txt or ""):
            score += 120
        if _SUMMARY_CONTEXT_SIGNAL_RE.search(txt):
            score += 45
        if 120 <= len(txt) <= 1200:
            score += 25
        elif len(txt) < 80:
            score -= 20
        if re.search(r"^(?:voltar|clique\s+aqui|acesse|edital\s+n[ºo°]|chamada\s+p[uú]blica\s+n[ºo°])\b", txt, re.IGNORECASE) and len(txt) < 110:
            score -= 50
        candidates.append((score, -order, txt))

    idx = 0
    if html_text:
        soup = BeautifulSoup(html_text, "lxml")
        for sel, bns in (
            (".field-funding-synopsis", 150),
            (".program__synopsis", 150),
            ("[itemprop='description']", 120),
            (".chamadas-publicas-content p", 95),
            (".journal-content-article p, .asset-full-content p", 90),
            ("main article p, #content-core p, .entry-content p", 60),
        ):
            for el in soup.select(sel):
                idx += 1
                _add_candidate(el.get_text(" ", strip=True), bonus=bns, order=idx)

        for h in soup.select("h1, h2, h3, h4, strong, b"):
            ht = normalize_ws(h.get_text(" ", strip=True))
            if _SUMMARY_HEADING_PRIORITY_RE.search(ht):
                nxt = h.find_next_sibling(["p", "div", "ul"])
                if nxt:
                    idx += 1
                    _add_candidate(nxt.get_text(" ", strip=True), bonus=135, order=idx)

        meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
        if meta and meta.get("content"):
            idx += 1
            _add_candidate(meta.get("content"), bonus=35, order=idx)

    if full_text:
        lines = [normalize_ws(ln) for ln in str(full_text).splitlines() if normalize_ws(ln)]
        i = 0
        while i < len(lines):
            ln = lines[i]
            if _SUMMARY_HEADING_PRIORITY_RE.match(ln):
                rest = _SUMMARY_HEADING_PRIORITY_RE.sub("", ln).strip()
                buf = [rest] if len(rest) >= 25 else []
                j = i + 1
                while j < len(lines) and len(" ".join(buf)) < max_chars and j <= i + 4:
                    if re.match(r"^(?:\d+\s*[-–.]\s*[A-ZÀ-Ú]{3,}|[A-ZÀ-Ú\s]{6,}:?$)", lines[j]):
                        break
                    if not _SUMMARY_BOILERPLATE_RE.search(lines[j]):
                        buf.append(lines[j])
                    j += 1
                if buf:
                    idx += 1
                    _add_candidate(" ".join(buf), bonus=130, order=idx)
            elif len(ln) >= 65:
                idx += 1
                _add_candidate(ln, bonus=20, order=idx)
            i += 1

    if not candidates:
        fallback = normalize_ws(full_text or "")
        return (fallback[:max_chars] if fallback and not _SUMMARY_BOILERPLATE_RE.search(fallback[:200]) else normalize_ws(title))[:max_chars]

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best = candidates[0][2]
    if len(best) <= max_chars:
        return best
    cut = best[:max_chars]
    last_dot = max(cut.rfind(". "), cut.rfind("; "))
    if last_dot >= int(max_chars * 0.55):
        return cut[: last_dot + 1].strip()
    return cut.rstrip(" ,;:-") + "..."


def extract_page_summary(html_text: str, max_chars: int = 1200) -> str:
    if not html_text:
        return ""
    return extract_best_summary(extract_structured_page_text(html_text), html_text=html_text, max_chars=max_chars)


_PDF_WRAPPER_PARAM_KEYS = ("file", "url", "src", "pdf", "doc", "path")
_PDF_HIGH_PRIORITY_RE = re.compile(
    r"edital|chamada|chamamento|solicitation|announcement|regulamento|retifica|termo|aof|authorisation.?of.?funding|funding|anexo|cronograma",
    re.IGNORECASE,
)
_PDF_LOW_PRIORITY_RE = re.compile(
    r"resultado|parcial|etapa|homolog|lista|brochure|letter.?of.?support|slide|manual|faq|cartilha",
    re.IGNORECASE,
)


def _unwrap_pdf_url(raw_url: str, base_url: str) -> str:
    resolved = resolve_url(base_url, unwrap_safelink(raw_url))
    if not resolved:
        return ""
    try:
        sp = urlsplit(resolved)
        qs = parse_qs(sp.query)
        for key in _PDF_WRAPPER_PARAM_KEYS:
            for val in qs.get(key, []):
                candidate = unquote(str(val or "")).strip()
                if re.search(r"\.pdf(?:[/?#]|$)", candidate, re.IGNORECASE):
                    inner = resolve_url(base_url, candidate)
                    if inner:
                        return inner
    except Exception:
        pass
    if re.search(r"\.pdf(?:[/?#]|$)", resolved, re.IGNORECASE):
        return resolved
    return ""


def _pdf_priority_key(pdf_url: str, label: str = "") -> tuple[int, int, str]:
    blob = f"{pdf_url} {label}"
    if _PDF_HIGH_PRIORITY_RE.search(blob) and not _PDF_LOW_PRIORITY_RE.search(blob):
        tier = 0
    elif _PDF_LOW_PRIORITY_RE.search(blob):
        tier = 2
    else:
        tier = 1
    return (tier, -len(label), pdf_url)


def extract_pdf_links(html_text: str, base_url: str) -> list[str]:
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "lxml")
    candidates: dict[str, str] = {}

    def _add(raw_u: str | None, label: str = "") -> None:
        u = _unwrap_pdf_url(str(raw_u or ""), base_url)
        if not u:
            return
        prev = candidates.get(u, "")
        if len(label) > len(prev) or u not in candidates:
            candidates[u] = label

    for a in soup.select("a[href]"):
        _add(a.get("href"), normalize_ws(a.get_text(" ", strip=True)))
    for el in soup.select("iframe[src], embed[src], object[data]"):
        _add(el.get("src") or el.get("data"), normalize_ws(el.get("title") or el.get("aria-label") or ""))
    for attr in ("data-pdf", "data-file", "data-src", "data-url", "data-href"):
        for el in soup.select(f"[{attr}]"):
            _add(el.get(attr), normalize_ws(el.get_text(" ", strip=True)))
    for m in re.finditer(r"https?://[^\s\"'<>()]+\.pdf(?:/[a-zA-Z0-9-]+)?(?:\?[^\s\"'<>()]*)?", html_text, re.IGNORECASE):
        _add(m.group(0), "")

    ordered = sorted(candidates.items(), key=lambda kv: _pdf_priority_key(kv[0], kv[1]))
    return [u for u, _ in ordered]


def extract_doc_links(html_text: str, base_url: str) -> list[str]:
    """Extrai PDFs e documentos (.docx, .odt) priorizados por relevância (edital/chamada/cronograma)."""
    pdfs = extract_pdf_links(html_text, base_url)
    if not html_text:
        return pdfs
    soup = BeautifulSoup(html_text, "lxml")
    seen = set(pdfs)
    extras: list[tuple[str, str]] = []
    for a in soup.select("a[href]"):
        href = resolve_url(base_url, unwrap_safelink(a.get("href")))
        if not href or href in seen:
            continue
        if re.search(r"\.(?:docx?|odt)(?:[/?#]|$)", href, re.IGNORECASE):
            seen.add(href)
            extras.append((href, normalize_ws(a.get_text(" ", strip=True))))
    extras.sort(key=lambda kv: _pdf_priority_key(kv[0], kv[1]))
    return pdfs + [u for u, _ in extras]


_SUBPAGE_KEEP_RE = re.compile(
    r"\b(?:edital|chamada|cronograma|recursos?|or[çc]amento|financiamento|anexo|regulamento|"
    r"solicitation|award|funding|budget|deadlines?|guidelines|details|saiba\s+mais|mais\s+informa[çc][õo]es|inscri[çc][õo]es)\b",
    re.IGNORECASE,
)
_SUBPAGE_SKIP_RE = re.compile(
    r"(?:login|sign.?in|privacidad|privacy|cookies?|facebook|twitter|instagram|linkedin|youtube|whatsapp|"
    r"mailto:|tel:|#|share|imprimir|print|rss|feed|wp-login)",
    re.IGNORECASE,
)


def extract_subpage_links(html_text: str, base_url: str, max_links: int = 3) -> list[dict[str, str]]:
    if not html_text:
        return []
    base_dom = extract_domain(base_url)
    soup = BeautifulSoup(html_text, "lxml")
    out: list[dict[str, str]] = []
    seen: set[str] = {base_url.split("#")[0]}
    selectors = "main a[href], article a[href], .content a[href], #content a[href], .nav-tabs a[href], [role='tablist'] a[href]"
    links = soup.select(selectors) or soup.select("a[href]")
    for a in links:
        href = resolve_url(base_url, a.get("href"))
        if not href:
            continue
        clean_href = href.split("#")[0]
        if clean_href in seen or extract_domain(clean_href) != base_dom:
            continue
        if re.search(r"\.pdf(?:[?#].*)?$", clean_href, re.IGNORECASE) or _SUBPAGE_SKIP_RE.search(clean_href):
            continue
        txt = normalize_ws(a.get_text(" ", strip=True))
        if _SUBPAGE_KEEP_RE.search(f"{txt} {clean_href}"):
            seen.add(clean_href)
            out.append({"href": clean_href, "text": txt})
            if len(out) >= max_links:
                break
    return out


_IMG_SKIP_RE = re.compile(r"(?:logo|icon|sprite|avatar|favicon|emoji|badge|social|banner-cookie|pixel|\.svg(?:$|\?))", re.IGNORECASE)


def extract_image_texts_from_html(html_text: str, base_url: str, max_images: int = 4) -> str:
    if not html_text:
        return ""
    soup = BeautifulSoup(html_text, "lxml")
    chunks: list[str] = []
    seen_txt: set[str] = set()
    for cap in soup.select("main figcaption, article figcaption, .entry-content figcaption"):
        ct = normalize_ws(cap.get_text(" ", strip=True))
        if len(ct) >= 25 and ct not in seen_txt:
            seen_txt.add(ct)
            chunks.append(ct)

    img_urls: list[str] = []
    for img in soup.select("main img, article img, .entry-content img, .content img, #content img"):
        alt = normalize_ws(img.get("alt") or img.get("title") or "")
        if len(alt) >= 25 and alt not in seen_txt and not _IMG_SKIP_RE.search(alt):
            seen_txt.add(alt)
            chunks.append(alt)
        if _has_ocr() and len(img_urls) < max_images:
            src = resolve_url(base_url, img.get("data-src") or img.get("src"))
            if src and not _IMG_SKIP_RE.search(src) and src not in img_urls:
                img_urls.append(src)

    if _has_ocr() and img_urls:
        for img_u in img_urls:
            try:
                _RATE_LIMITER.wait(img_u)
                with httpx.Client(timeout=15.0, follow_redirects=True, verify=False) as client:
                    r = client.get(img_u, headers=build_scrape_headers(referer=base_url, accept="image/*,*/*;q=0.8"))
                if r.status_code < 400 and 8_000 <= len(r.content or b"") <= 5_000_000:
                    o_txt = _ocr_image_bytes(r.content)
                    if len(o_txt) >= 30:
                        chunks.append(f"[OCR Imagem]: {o_txt}")
            except Exception:
                continue
    return normalize_lines_ws("\n".join(chunks))


def extract_candidate_links(html_text: str, base_url: str) -> list[dict[str, str]]:
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "lxml")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for a in soup.select("a[href]"):
        href = resolve_url(base_url, a.get("href"))
        if not href or href in seen:
            continue
        seen.add(href)
        out.append({"href": href, "text": normalize_ws(a.get_text(" ", strip=True))})
    return out


def parse_money_text(text: str | None, pais_origem: str = "Brasil") -> float | None:
    if not text:
        return None
    from app.services.value_extractor import extract_explicit_funding_value

    res = extract_explicit_funding_value({"texto_bruto": str(text), "pais_origem": pais_origem})
    return float(res[0]) if res else None


def extract_keywords_simple(text: str | None, max_kw: int = 8) -> str:
    tokens = [t for t in normalize_text(text or "").split() if len(t) >= 5 and t.isalpha()]
    counts: dict[str, int] = {}
    stop = {"sobre", "entre", "todos", "todas", "forma", "partir", "atraves", "projeto", "projetos", "edital", "chamada", "publica", "pesquisa", "desenvolvimento", "oportunidade", "about", "which", "their", "these", "other", "funding", "program", "programs"}
    for t in tokens:
        if t not in stop:
            counts[t] = counts.get(t, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_kw]
    return "; ".join(k for k, _ in top)


def extract_detail_bundle(
    url: str,
    fallback_title: str = "",
    use_browser_fallback: bool = False,
    pais_origem: str = "Brasil",
    follow_subpages: bool = True,
) -> dict[str, Any]:
    res = safe_request_page_us(url, use_browser_fallback=use_browser_fallback)
    if not res.get("ok"):
        return {"ok": False, "url": url, "title": fallback_title, "summary": "", "text": "", "pdfs": [], "deadline": None, "valor_financiado": None}
    html = res["html"]
    final_url = res.get("final_url") or url
    title = extract_meta_title(html) or fallback_title
    struct_txt = extract_structured_page_text(html)
    pdfs = extract_pdf_links(html, final_url)
    docs = extract_doc_links(html, final_url)
    dl = extract_submission_deadline_strict(struct_txt)
    val = parse_money_text(struct_txt, pais_origem=pais_origem)

    # Inspeciona TODOS os documentos/PDFs priorizados (até 6 por edital, 25 págs.) quando faltar prazo, valor ou resumo suficiente
    inspected_docs: set[str] = set()
    for doc_u in docs[:6]:
        if dl is not None and val is not None and len(struct_txt) >= 800:
            break
        inspected_docs.add(doc_u)
        doc_txt = extract_text_from_doc_url(doc_u, max_pages=25)
        if not doc_txt:
            continue
        struct_txt = f"{struct_txt}\n\n[Documento Anexo]: {doc_txt[:22000]}"
        if dl is None:
            dl = extract_submission_deadline_strict(doc_txt)
        if val is None:
            val = parse_money_text(doc_txt, pais_origem=pais_origem)

    # Segue até 3 sub-páginas/abas do mesmo domínio (ex: /solicitation, /cronograma, /anexos)
    if follow_subpages and (dl is None or val is None):
        for sub in extract_subpage_links(html, final_url, max_links=3):
            sub_res = safe_request_page_us(sub["href"], use_browser_fallback=False)
            if not sub_res.get("ok"):
                continue
            sub_html = sub_res["html"]
            sub_final = sub_res.get("final_url") or sub["href"]
            sub_txt = extract_structured_page_text(sub_html)
            if sub_txt:
                struct_txt = f"{struct_txt}\n\n[Subpágina: {sub['text'] or sub_final}]\n{sub_txt[:15000]}"
                if dl is None:
                    dl = extract_submission_deadline_strict(sub_txt)
                if val is None:
                    val = parse_money_text(sub_txt, pais_origem=pais_origem)
            sub_docs = extract_doc_links(sub_html, sub_final)
            for sdoc in sub_docs[:3]:
                if sdoc not in pdfs and re.search(r"\.pdf(?:[/?#]|$)", sdoc, re.IGNORECASE):
                    pdfs.append(sdoc)
                if sdoc in inspected_docs or (dl is not None and val is not None):
                    continue
                inspected_docs.add(sdoc)
                ptxt = extract_text_from_doc_url(sdoc, max_pages=25)
                if ptxt:
                    struct_txt = f"{struct_txt}\n\n[Documento Anexo]: {ptxt[:22000]}"
                    if dl is None:
                        dl = extract_submission_deadline_strict(ptxt)
                    if val is None:
                        val = parse_money_text(ptxt, pais_origem=pais_origem)
            if dl is not None and val is not None:
                break

    # Última camada: legendas/alt e OCR de imagens de conteúdo se valor ou prazo ainda não apareceram
    if dl is None or val is None:
        img_txt = extract_image_texts_from_html(html, final_url, max_images=4)
        if img_txt:
            struct_txt = f"{struct_txt}\n\n{img_txt[:6000]}"
            if dl is None:
                dl = extract_submission_deadline_strict(img_txt)
            if val is None:
                val = parse_money_text(img_txt, pais_origem=pais_origem)

    # Só depois de ler toda a página, anexos e subpáginas, busca o melhor objeto/resumo
    summary = extract_best_summary(struct_txt, html_text=html, title=title, max_chars=900)

    return {
        "ok": True,
        "url": final_url,
        "title": title,
        "summary": summary,
        "text": struct_txt[:50000],
        "pdfs": pdfs,
        "deadline": dl.isoformat() if dl else None,
        "valor_financiado": val,
        "html": html,
    }


def make_base_record(**kwargs: Any) -> dict[str, Any]:
    defaults = {
        "id_registro": "",
        "entidade": "",
        "pais_origem": "Brasil",
        "titulo": "",
        "subtitulo": None,
        "descricao_resumida": None,
        "descricao_completa": None,
        "tipo_oportunidade": "Fomento à pesquisa",
        "modalidade": None,
        "area_tematica": None,
        "palavras_chave": None,
        "elegibilidade": None,
        "publico_alvo": None,
        "nivel_academico": None,
        "instituicao_financiadora": None,
        "valor_financiado": None,
        "moeda": "BRL",
        "data_publicacao": None,
        "data_abertura": None,
        "data_limite": None,
        "data_encerramento": None,
        "status_oportunidade": "desconhecido",
        "status_oficial": None,
        "fluxo_continuo": 0,
        "link_origem": None,
        "link_detalhe": None,
        "link_documento_pdf": None,
        "idioma": "pt",
        "localidade": None,
        "observacoes": None,
        "texto_bruto": None,
        "pagina_coletada": 1,
        "fonte_oficial": "",
        "data_hora_coleta": None,
        "validacao_status": "validado",
    }
    defaults.update(kwargs)
    return defaults


def make_id(prefix: str, *parts: Any) -> str:
    raw = "||".join(str(p or "") for p in parts)
    return f"{prefix}_{hashlib.blake2b(raw.encode('utf-8', errors='ignore'), digest_size=8).hexdigest()}"
