"""Testes de conversão diária de moedas (EUR/USD/GBP/CAD -> BRL) e velocidades do radar/ticker."""
from app.domain.units import build_svg_radar_html, enrich_opportunities_v12
from app.services.fx import convert_value_to_brl, get_fx_rates
from app.services.value_extractor import extract_explicit_funding_value


def test_convert_value_to_brl_currencies(monkeypatch):
    monkeypatch.setenv("RADAR_OFFLINE_FX", "1")
    fx = {"date": "2026-12-16", "source": "test", "rates": {"BRL": 1.0, "USD": 5.5, "EUR": 6.0, "GBP": 7.0, "CAD": 4.0}}

    res_eur = convert_value_to_brl(75.0, "EUR", fx_payload=fx)
    assert res_eur["valor_brl"] == 450.0
    assert res_eur["valor_brl_display"] == "R$ 450,00"
    assert res_eur["valor_original_display"] == "€ 75,00"

    res_eur_big = convert_value_to_brl(60000000.0, "EUR", fx_payload=fx)
    assert res_eur_big["valor_brl"] == 360000000.0
    assert res_eur_big["valor_brl_display"] == "R$ 360.000.000,00"

    res_usd = convert_value_to_brl(None, None, "US$ 100,000.00", fx_payload=fx)
    assert res_usd["valor_brl"] == 550000.0
    assert res_usd["valor_brl_display"] == "R$ 550.000,00"
    assert res_usd["valor_original_display"] == "US$ 100.000,00"

    res_brl = convert_value_to_brl(800000.0, "BRL", fx_payload=fx)
    assert res_brl["valor_brl"] == 800000.0
    assert res_brl["valor_brl_display"] == "R$ 800.000,00"
    assert res_brl["valor_original_display"] == ""


def test_enrich_and_radar_half_speed(monkeypatch):
    monkeypatch.setenv("RADAR_OFFLINE_FX", "1")
    fx = get_fx_rates(force_refresh=True)
    assert fx["source"] == "fallback"
    rows = enrich_opportunities_v12([
        {
            "id_registro": "e_small",
            "entidade": "ESA",
            "pais_origem": "União Europeia",
            "titulo": "ESA Aerospace Satellite Research Grant",
            "descricao_resumida": "Satellite and aerospace propulsion research.",
            "data_limite": "2027-06-01",
            "status_oficial": "aberto",
            "valor_financiado": 75.0,
            "moeda": "EUR",
            "validacao_status": "validado",
        },
        {
            "id_registro": "e_big",
            "entidade": "ERC",
            "pais_origem": "União Europeia",
            "titulo": "ERC Quantum Research Grant",
            "descricao_resumida": "Quantum computing and artificial intelligence research.",
            "data_limite": "2027-03-18",
            "status_oficial": "aberto",
            "valor_financiado": 60000000.0,
            "moeda": "EUR",
            "validacao_status": "validado",
        },
    ])
    assert rows[0]["valor_display"].startswith("R$ ")
    assert rows[1]["valor_brl"] > rows[0]["valor_brl"]

    # Verifica período de varredura do radar reduzido pela metade (T_sec = 16s)
    svg = build_svg_radar_html(rows)
    assert "<svg" in svg
    assert 'class="sweep"' in svg
    import re
    delays = [float(x) for x in re.findall(r"--d:(-?\d+\.\d+)s", svg)]
    assert delays and min(delays) < -8.0


def test_explicit_value_extractor_rejects_false_positives():
    assert extract_explicit_funding_value({
        "titulo": "Chamada Finep",
        "texto_bruto": "Orçamento disponível de R$ 120 milhões para projetos.",
        "pais_origem": "Brasil",
    })[:2] == (120000000.0, "BRL")

    assert extract_explicit_funding_value({
        "titulo": "Grants.gov Program",
        "descricao_completa": "Expected project funding: $11,562,500.",
        "pais_origem": "Estados Unidos",
    })[:2] == (11562500.0, "USD")

    # Não extrai citações legais/orçamento global de agência/faturamento empresarial
    assert extract_explicit_funding_value({
        "titulo": "NSF Program",
        "texto_bruto": "The head of each agency with $3 billion or more shall submit a report.",
        "pais_origem": "Estados Unidos",
    }) is None
    assert extract_explicit_funding_value({
        "titulo": "Subvenção",
        "texto_bruto": "Receita Operacional Bruta Média Empresa II R$ 300.000.000,00.",
        "pais_origem": "Brasil",
    }) is None

    # Formato "20 million EUR" (Horizon Europe / Quantum) e _extract_budget_from_map com lista
    assert extract_explicit_funding_value({
        "titulo": "Quantum Call",
        "descricao_completa": "Total indicative budget is 20 million EUR for selected consortia.",
        "pais_origem": "União Europeia",
    })[:2] == (20000000.0, "EUR")

    from app.collectors.sources.eu_portals import _extract_budget_from_map
    assert _extract_budget_from_map({
        "budgetTopicActionMap": {
            "117121": [{"budgetYearMap": {"2026": "20000000"}, "minContribution": 5000000, "maxContribution": 20000000}]
        }
    }) == 20000000.0

    # Não extrai valores de perdas/danos/custos macroeconômicos nem valores irreais (> 20B)
    assert extract_explicit_funding_value({
        "titulo": "Climate Resilience Call",
        "descricao_completa": "Floods caused estimated economic losses of EUR 230 billion across the region.",
        "pais_origem": "União Europeia",
    }) is None
    assert extract_explicit_funding_value({
        "titulo": "Chamada Ambiental",
        "texto_bruto": "As perdas estimadas em desastres somam R$ 50 bilhões anuais.",
        "pais_origem": "Brasil",
    }) is None
