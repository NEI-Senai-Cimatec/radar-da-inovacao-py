"""Exportações CSV, XLSX, DOCX institucional (modelo_editais.docx) e PDF multiplataforma."""
from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.config import get_settings
from app.domain.status import format_date_ddmmyyyy


def prepare_export_rows(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    out = []
    for r in rows:
        out.append({
            "Título": str(r.get("titulo") or ""),
            "Entidade": str(r.get("entidade_std") or r.get("entidade") or ""),
            "Prazo Limite": format_date_ddmmyyyy(r.get("data_limite")),
            "Valor (R$)": str(r.get("valor_display") or "Não informado"),
            "Link Portal": str(r.get("link_origem") or ""),
            "Link Detalhes": str(r.get("link_detalhe") or ""),
            "Link PDF": str(r.get("link_documento_pdf") or ""),
        })
    return out


def export_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    prep = prepare_export_rows(rows)
    headers = ["Título", "Entidade", "Prazo Limite", "Valor (R$)", "Link Portal", "Link Detalhes", "Link PDF"]
    writer = csv.DictWriter(buf, fieldnames=headers, delimiter=";")
    writer.writeheader()
    for r in prep:
        writer.writerow(r)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_xlsx_bytes(rows: list[dict[str, Any]]) -> bytes:
    import xlsxwriter

    prep = prepare_export_rows(rows)
    headers = ["Título", "Entidade", "Prazo Limite", "Valor (R$)", "Link Portal", "Link Detalhes", "Link PDF"]
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("Oportunidades")
    hdr_fmt = wb.add_format({"bold": True, "bg_color": "#0b2a5b", "font_color": "#ffffff"})
    for col_i, h in enumerate(headers):
        ws.write(0, col_i, h, hdr_fmt)
        ws.set_column(col_i, col_i, 36 if col_i == 0 else 24)
    for row_i, row in enumerate(prep, start=1):
        for col_i, h in enumerate(headers):
            ws.write(row_i, col_i, row[h])
    wb.close()
    return buf.getvalue()


def _merge_split_placeholders(xml_str: str) -> str:
    # Mescla tags OpenXML que o Word possa ter quebrado dentro de {{...}}
    return re.sub(
        r"\{\{(?:[^{}<]|<[^>]+>){1,160}?\}\}",
        lambda m: re.sub(r"<[^>]+>", "", m.group(0)),
        xml_str,
    )


def _wrap_nonbold_run(escaped_val: str) -> str:
    return (
        '</w:t></w:r><w:r><w:rPr><w:rFonts w:ascii="Sora Light" w:hAnsi="Sora Light" w:cs="Sora Light"/>'
        '<w:b w:val="0"/><w:bCs w:val="0"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
        f'<w:t xml:space="preserve">{escaped_val}</w:t></w:r><w:r><w:t>'
    )


def generate_docx_report(report_data: dict[str, Any], output_file: str | Path, template_path: str | Path | None = None) -> bool:
    items = (report_data.get("items") or [])[:3]
    if not items:
        return False

    settings = get_settings()
    tmpl = Path(template_path) if template_path else (settings["report_templates_dir"] / "modelo_editais.docx")
    if not tmpl.exists():
        return False

    out_path = Path(output_file)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="docx_radar_") as tmp:
        tmp_dir = Path(tmp)
        with zipfile.ZipFile(tmpl, "r") as zin:
            zin.extractall(tmp_dir)

        doc_xml_file = tmp_dir / "word" / "document.xml"
        rels_xml_file = tmp_dir / "word" / "_rels" / "document.xml.rels"
        if not doc_xml_file.exists():
            return False

        clean_xml = _merge_split_placeholders(doc_xml_file.read_text(encoding="utf-8"))
        clean_xml = clean_xml.replace(
            '<w:headerReference w:type="default" r:id="rId16"/>',
            '<w:headerReference w:type="default" r:id="rId11"/>',
        )
        rels_content = rels_xml_file.read_text(encoding="utf-8") if rels_xml_file.exists() else ""
        extra_rels: list[str] = []

        for idx in range(1, 4):
            it = items[idx - 1] if idx <= len(items) else None
            if it:
                edital_val = _wrap_nonbold_run(xml_escape(str(it.get("edital") or "")))
                tipo_val = _wrap_nonbold_run(xml_escape(str(it.get("tipo") or "")))
                pais_val = _wrap_nonbold_run(xml_escape(str(it.get("pais") or "")))
                prazo_val = _wrap_nonbold_run(xml_escape(str(it.get("prazo") or "")))
                area_val = _wrap_nonbold_run(xml_escape(str(it.get("area") or "")))
                orc_val = _wrap_nonbold_run(xml_escape(str(it.get("orcamento") or "")))
                resumo_val = _wrap_nonbold_run(xml_escape(str(it.get("resumo") or "")))
                link_url = str(it.get("link_url") or "").strip()
                link_lbl = str(it.get("link_label") or link_url or "Acessar Edital").strip()
                if re.match(r"^https?://", link_url, re.IGNORECASE):
                    rel_id = f"rIdFundingHl{idx}"
                    extra_rels.append(
                        f'<Relationship Id="{rel_id}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                        f'Target="{xml_escape(link_url)}" TargetMode="External"/>'
                    )
                    link_val = (
                        f'</w:t></w:r><w:hyperlink r:id="{rel_id}" w:history="1"><w:r><w:rPr>'
                        '<w:rStyle w:val="Hyperlink"/><w:rFonts w:ascii="Sora Light" w:hAnsi="Sora Light" w:cs="Sora Light"/>'
                        '<w:b w:val="0"/><w:bCs w:val="0"/><w:color w:val="0563C1"/><w:sz w:val="18"/><w:szCs w:val="18"/><w:u w:val="single"/>'
                        f'</w:rPr><w:t xml:space="preserve">{xml_escape(link_lbl)}</w:t></w:r></w:hyperlink><w:r><w:t>'
                    )
                else:
                    link_val = _wrap_nonbold_run(xml_escape(link_lbl))
            else:
                edital_val = tipo_val = pais_val = prazo_val = area_val = orc_val = resumo_val = link_val = ""

            clean_xml = clean_xml.replace(f"{{{{edital_{idx}}}}}", edital_val)
            clean_xml = clean_xml.replace(f"{{{{tipo_{idx}}}}}", tipo_val)
            clean_xml = clean_xml.replace(f"{{{{pais_{idx}}}}}", pais_val)
            clean_xml = clean_xml.replace(f"{{{{prazo_{idx}}}}}", prazo_val)
            clean_xml = re.sub(rf"\{{\{{(?:área|area)_{idx}\}}\}}", area_val, clean_xml)
            clean_xml = re.sub(rf"\{{\{{(?:orçamento|orcamento)_{idx}\}}\}}", orc_val, clean_xml)
            clean_xml = clean_xml.replace(f"{{{{link_{idx}}}}}", link_val)
            clean_xml = clean_xml.replace(f"{{{{resumo_{idx}}}}}", resumo_val)

        clean_xml = re.sub(r"\{\{[^{}<]{1,40}\}\}", "", clean_xml)
        if extra_rels and rels_content:
            rels_content = rels_content.replace("</Relationships>", "\n".join(extra_rels) + "\n</Relationships>")
            rels_xml_file.write_text(rels_content, encoding="utf-8")
        doc_xml_file.write_text(clean_xml, encoding="utf-8")

        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for fp in tmp_dir.rglob("*"):
                if fp.is_file():
                    zout.write(fp, fp.relative_to(tmp_dir).as_posix())

    return out_path.exists() and out_path.stat().st_size > 1000


def _draw_wrapped_field(c: canvas.Canvas, x: float, y: float, label: str, val: str, max_w: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    c.setFont("Helvetica-Bold", 10)
    c.drawString(x, y, label)
    lw = stringWidth(label, "Helvetica-Bold", 10)
    c.setFont("Helvetica", 10)
    words = (val or "Não informado").split()
    line = ""
    first_x = x + lw + 4
    avail = max_w - lw - 4
    cur_x = first_x
    for w in words:
        cand = f"{line} {w}".strip()
        if stringWidth(cand, "Helvetica", 10) <= avail:
            line = cand
        else:
            c.drawString(cur_x, y, line)
            y -= 14
            cur_x = x
            avail = max_w
            line = w
    if line:
        c.drawString(cur_x, y, line)
        y -= 18
    return y


def generate_pdf_report(report_data: dict[str, Any], output_pdf: str | Path, template_path: str | Path | None = None) -> bool:
    out_path = Path(output_pdf)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    items = (report_data.get("items") or [])[:3]
    if not items:
        return False

    # 1. Tenta gerar DOCX e converter via LibreOffice headless se disponível no host
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
        tmp_docx = Path(tf.name)
    try:
        docx_ok = generate_docx_report(report_data, tmp_docx, template_path=template_path)
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if docx_ok and soffice:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_path.parent), str(tmp_docx)],
                capture_output=True,
                timeout=45,
                check=False,
            )
            gen_pdf = out_path.parent / (tmp_docx.stem + ".pdf")
            if gen_pdf.exists() and gen_pdf.stat().st_size > 1000:
                if out_path.exists():
                    out_path.unlink()
                gen_pdf.rename(out_path)
                return True
    finally:
        if tmp_docx.exists():
            tmp_docx.unlink(missing_ok=True)

    # 2. Fallback puro em Python com ReportLab + background institucional + links clicáveis
    settings = get_settings()
    bg_path = settings["report_templates_dir"] / "modelo_editais_bg.png"
    w_pt, h_pt = A4
    c = canvas.Canvas(str(out_path), pagesize=A4)
    for idx, it in enumerate(items, start=1):
        if bg_path.exists():
            c.drawImage(str(bg_path), 0, 0, width=w_pt, height=h_pt, preserveAspectRatio=False)
        else:
            c.setFillColorRGB(0.04, 0.23, 0.58)
            c.rect(0, h_pt - 70, w_pt, 70, fill=1, stroke=0)
            c.setFillColorRGB(1, 1, 1)
            c.setFont("Helvetica-Bold", 14)
            c.drawString(42, h_pt - 42, "RADAR DA INOVAÇÃO · NEI / SENAI CIMATEC")

        c.setFillColorRGB(0.06, 0.14, 0.30)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(42, h_pt - 115, f"Oportunidade Recomendada #{idx}")

        y = h_pt - 145
        for lbl, val in (
            ("Edital:", it.get("edital", "")),
            ("Tipo de oportunidade:", it.get("tipo", "")),
            ("País de origem:", it.get("pais", "")),
            ("Prazo limite de submissão:", it.get("prazo", "")),
            ("Área temática:", it.get("area", "")),
            ("Orçamento estimado:", it.get("orcamento", "")),
            ("Resumo:", it.get("resumo", "")),
        ):
            y = _draw_wrapped_field(c, 42, y, lbl, str(val or ""), w_pt - 84)

        link_url = str(it.get("link_url") or "").strip()
        link_lbl = str(it.get("link_label") or link_url or "Acessar Edital").strip()
        c.setFont("Helvetica-Bold", 10)
        c.setFillColorRGB(0.06, 0.14, 0.30)
        c.drawString(42, y, "Link de acesso:")
        c.setFillColorRGB(0.02, 0.39, 0.76)
        c.setFont("Helvetica", 10)
        c.drawString(125, y, link_lbl[:75])
        if re.match(r"^https?://", link_url, re.IGNORECASE):
            c.linkURL(link_url, (125, y - 3, 520, y + 11), relative=0)
        c.showPage()
    c.save()
    return out_path.exists() and out_path.stat().st_size > 500
