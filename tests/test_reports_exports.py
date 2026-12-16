"""Testes de geração de relatórios (TXT/MD/DOCX/PDF), boletins e exportações XLSX/CSV."""
from pathlib import Path

from app.domain.units import enrich_opportunities_v12
from app.services.exports import export_csv_bytes, export_xlsx_bytes, generate_docx_report, generate_pdf_report
from app.services.reports import generate_adherence_report, generate_v12_bulletin


def test_reports_and_exports(tmp_path: Path):
    rows = enrich_opportunities_v12([{
        "id_registro": "rep_1",
        "entidade": "CNPq",
        "pais_origem": "Brasil",
        "titulo": "Chamada CNPq de Inteligência Artificial e Computação Quântica",
        "descricao_resumida": "Apoio a projetos de pesquisa aplicada.",
        "data_limite": "2027-06-30",
        "status_oficial": "aberto",
        "valor_financiado": 500000,
        "moeda": "BRL",
        "score_aderencia": 85,
        "link_detalhe": "https://www.gov.br/cnpq",
    }])
    rep = generate_adherence_report(rows, max_items=3)
    assert rep["count"] == 1
    assert "CNPq" in rep["text"]

    docx_p = tmp_path / "rel.docx"
    pdf_p = tmp_path / "rel.pdf"
    assert generate_docx_report(rep, docx_p) is True
    assert docx_p.stat().st_size > 1000
    assert generate_pdf_report(rep, pdf_p) is True
    assert pdf_p.stat().st_size > 500

    assert b"Chamada CNPq" in export_csv_bytes(rows)
    assert len(export_xlsx_bytes(rows)) > 500

    bol = generate_v12_bulletin(rows, tipo="sem")
    assert bol["count"] >= 0
