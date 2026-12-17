"""Testes para aderência por núcleo, classificação de unidades e SVG Radar."""
from app.domain.adherence import compute_adherence_scores, derive_campus_from_levels, ensure_nucleus_levels
from app.domain.units import ECO_ORDER, build_svg_radar_html, enrich_opportunities_v12


def test_nucleus_adherence_and_radar():
    rows = [
        {
            "id_registro": "t1",
            "entidade": "FINEP",
            "titulo": "Chamada Pública de Computação Quântica e Inteligência Artificial com HPC",
            "descricao_resumida": "Subvenção econômica para startups e desenvolvimento de software em supercomputação.",
            "pais_origem": "Brasil",
            "data_limite": "2027-03-15",
            "status_oficial": "aberto",
            "validacao_status": "validado",
        }
    ]
    rows = ensure_nucleus_levels(rows)
    assert rows[0]["aderencia_digital_nivel"] in {"Alta", "Muito alta"}
    assert "Digital" in (derive_campus_from_levels(rows[0]) or "")

    enriched = enrich_opportunities_v12(rows)
    scored = compute_adherence_scores(enriched)
    assert scored[0]["score_aderencia"] >= 30
    assert "Digital" in scored[0]["eco_units"]
    assert "QuIIN" in scored[0]["eco_units"]

    svg = build_svg_radar_html(scored)
    assert "<svg" in svg
    assert 'data-open-id="t1"' in svg
    assert len(ECO_ORDER) == 8
    assert ECO_ORDER[0] == "QuIIN"
