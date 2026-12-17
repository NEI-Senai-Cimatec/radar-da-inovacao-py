"""Rotas de relatórios executivos, boletins v12, exportação de tabelas e manual do usuário."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.auth.rbac import log_user_access
from app.config import get_settings
from app.db import get_db
from app.domain.units import ECO_ORDER
from app.routes.deps import require_user
from app.services.exports import export_csv_bytes, export_xlsx_bytes, generate_docx_report, generate_pdf_report
from app.services.portfolio import filter_opportunities, get_portfolio_snapshot
from app.services.reports import generate_adherence_report, generate_v12_bulletin

router = APIRouter(prefix="/api", tags=["reports"])


class ExportTableReq(BaseModel):
    fmt: str = "csv"  # csv | xlsx
    filters: dict[str, Any] = {}


@router.get("/reports/adherence")
def adherence_report(campus: str = "", user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    rows = snap["opportunities"]
    if campus and campus in ECO_ORDER:
        c_key = "Park" if campus == "Sede e Park" else campus
        rows = [r for r in rows if c_key in (r.get("eco_units") or [])]
    rep = generate_adherence_report(rows, max_items=3)
    return rep


@router.get("/reports/export/{fmt}")
def export_adherence_report(fmt: str, campus: str = "", user: dict[str, Any] = Depends(require_user)) -> Response:
    snap = get_portfolio_snapshot()
    rows = snap["opportunities"]
    if campus and campus in ECO_ORDER:
        c_key = "Park" if campus == "Sede e Park" else campus
        rows = [r for r in rows if c_key in (r.get("eco_units") or [])]
    rep = generate_adherence_report(rows, max_items=3)
    if rep["count"] == 0:
        raise HTTPException(status_code=400, detail="Nenhum edital aberto encontrado para gerar o relatório.")

    log_user_access(get_db(), user, "EXPORTAR_RELATORIO", f"Formato {fmt.upper()} campus={campus or 'todos'}")
    fmt_l = fmt.lower()
    if fmt_l == "txt":
        return Response(rep["text"].encode("utf-8"), media_type="text/plain; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="relatorio_editais_nei.txt"'})
    if fmt_l == "md":
        return Response(rep["markdown"].encode("utf-8"), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="relatorio_editais_nei.md"'})
    if fmt_l == "docx":
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
            tmp_p = Path(tf.name)
        ok = generate_docx_report(rep, tmp_p)
        if not ok:
            raise HTTPException(status_code=500, detail="Falha ao gerar arquivo DOCX.")
        data = tmp_p.read_bytes()
        tmp_p.unlink(missing_ok=True)
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers={"Content-Disposition": 'attachment; filename="relatorio_editais_nei.docx"'})
    if fmt_l == "pdf":
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tmp_p = Path(tf.name)
        ok = generate_pdf_report(rep, tmp_p)
        if not ok:
            raise HTTPException(status_code=500, detail="Falha ao gerar arquivo PDF.")
        data = tmp_p.read_bytes()
        tmp_p.unlink(missing_ok=True)
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="relatorio_editais_nei.pdf"'})
    raise HTTPException(status_code=400, detail="Formato inválido.")


@router.get("/bulletins/{tipo}")
def get_bulletin(tipo: str, download: str = "", user: dict[str, Any] = Depends(require_user)) -> Any:
    snap = get_portfolio_snapshot()
    t = "men" if tipo == "men" else "sem"
    bol = generate_v12_bulletin(snap["opportunities"], tipo=t)
    if download == "md":
        return Response(bol["markdown"].encode("utf-8"), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="boletim_{t}.md"'})
    if download == "html":
        doc_html = f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><title>{bol['title']}</title></head><body style='font-family:Inter,Arial,sans-serif;max-width:960px;margin:24px auto'>{bol['html']}</body></html>"
        return Response(doc_html.encode("utf-8"), media_type="text/html; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="boletim_{t}.html"'})
    return {"title": bol["title"], "count": bol["count"], "html": bol["html"], "markdown": bol["markdown"]}


@router.post("/exports/table")
def export_table(body: ExportTableReq, user: dict[str, Any] = Depends(require_user)) -> Response:
    snap = get_portfolio_snapshot()
    rows = filter_opportunities(snap, body.filters)
    log_user_access(get_db(), user, "EXPORTAR", f"Tabela {body.fmt.upper()} ({len(rows)} linhas)")
    if body.fmt.lower() == "xlsx":
        return Response(
            export_xlsx_bytes(rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="qfunding_oportunidades.xlsx"'},
        )
    return Response(
        export_csv_bytes(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="qfunding_oportunidades.csv"'},
    )


@router.get("/manual")
def download_manual(user: dict[str, Any] = Depends(require_user)) -> FileResponse:
    docs_dir = get_settings()["docs_dir"]
    fname = (
        "Manual do Usuário - Gerência e Superintendência.docx"
        if user.get("is_dev_diretoria")
        else "Manual do Usuário - Leitor.docx"
    )
    fpath = docs_dir / fname
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Manual não encontrado.")
    log_user_access(get_db(), user, "DOWNLOAD_MANUAL", fname)
    return FileResponse(fpath, filename=fname, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
