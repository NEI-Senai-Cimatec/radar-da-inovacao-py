"""Testes de registro de coletores, aliases e classificação de aquisição."""
from app.collectors.registry import COLLECTOR_REGISTRY, get_collector, resolve_source_id
from app.domain.validation import classify_acquisition, stable_opportunity_id


def test_collector_registry_and_validation():
    assert resolve_source_id("anp_shell") == "sigitec"
    assert "cnpq" in COLLECTOR_REGISTRY
    assert "horizon_europe" in COLLECTOR_REGISTRY
    assert "sigitec" in COLLECTOR_REGISTRY
    assert callable(get_collector("fapesp"))
    assert callable(get_collector("facepe"))  # Fallback genérico

    assert classify_acquisition("<html><title>Just a moment...</title></html>", 403)["kind"] == "blocked"
    assert classify_acquisition("<html><body><h1>Edital de Inovação</h1><p>" + ("Texto " * 20) + "</p></body></html>", 200)["ok"] is True

    sid1 = stable_opportunity_id("cnpq", url="https://www.gov.br/cnpq/chamada-1/?utm_source=x")
    sid2 = stable_opportunity_id("cnpq", url="https://gov.br/cnpq/chamada-1")
    assert sid1 == sid2
