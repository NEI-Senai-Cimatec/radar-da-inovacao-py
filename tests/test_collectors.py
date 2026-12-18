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


def test_pdf_iframe_unwrap_and_priority_sort():
    from app.collectors.transport import extract_pdf_links

    html = """
    <html><body>
      <iframe class="pdfjs-iframe" src="https://www.fapema.br/wp-content/plugins/pdfjs-viewer-shortcode/pdfjs/web/viewer.php?file=https://www.fapema.br/wp-content/uploads/2026/11/Resultado-Parcial-etapa-II.pdf&attachment_id=0#zoom=auto"></iframe>
      <iframe class="pdfjs-iframe" src="https://www.fapema.br/wp-content/plugins/pdfjs-viewer-shortcode/pdfjs/web/viewer.php?file=https://www.fapema.br/wp-content/uploads/2026/08/PUBLICACAO-Edital-20-2026.pdf&attachment_id=0#zoom=auto"></iframe>
    </body></html>
    """
    pdfs = extract_pdf_links(html, "https://www.fapema.br/edital-no-20-2026/")
    assert len(pdfs) == 2
    assert pdfs[0].endswith("PUBLICACAO-Edital-20-2026.pdf")
    assert pdfs[1].endswith("Resultado-Parcial-etapa-II.pdf")


def test_extract_detail_bundle_reads_pdf_for_value_even_with_deadline(monkeypatch):
    from app.collectors import transport

    main_html = """
    <html><head><title>Edital FAPEMA 20/2026</title></head><body>
      <main>
        <h1>EDITAL nº 20/2026 FAPEMA/SECTI/CNPq/CAPES</h1>
        <p>Submissão de propostas até 30/09/2026 para fixação de doutores.</p>
        <iframe src="https://www.fapema.br/viewer.php?file=https://www.fapema.br/Resultado-Parcial.pdf"></iframe>
        <iframe src="https://www.fapema.br/viewer.php?file=https://www.fapema.br/Edital-20-2026.pdf"></iframe>
      </main>
    </body></html>
    """
    monkeypatch.setattr(
        transport,
        "safe_request_page_us",
        lambda u, **kw: {"ok": True, "html": main_html, "final_url": u},
    )
    monkeypatch.setattr(
        transport,
        "extract_text_from_pdf_url",
        lambda u, **kw: (
            "4.1 As propostas aprovadas serão financiadas com recursos no valor global de R$ 19.432.000,00."
            if "Edital-20-2026" in u
            else "Lista parcial de classificados"
        ),
    )

    bun = transport.extract_detail_bundle("https://www.fapema.br/edital-20-2026/", follow_subpages=False)
    assert bun["ok"] is True
    assert bun["deadline"] == "2026-09-30"
    assert transport.parse_money_text(bun["text"], "Brasil") == 19432000.0


def test_nsf_synopsis_skips_pappg_boilerplate_and_extracts_esa_value():
    from app.collectors.sources.us_federal import _extract_nsf_summary
    from app.collectors.transport import extract_page_summary, parse_money_text

    html = """
    <html><body><main>
      <p>All proposals must be submitted in accordance with the requirements specified in the funding opportunity and in the Proposal &amp; Award Policies &amp; Procedures Guide (PAPPG).</p>
      <div class="program__synopsis">Synopsis The NSF Quantum Information Science and Engineering program funds fault-tolerant quantum architectures and hybrid quantum algorithms.</div>
    </main></body></html>
    """
    summary = extract_page_summary(html)
    assert "PAPPG" not in summary
    assert "fault-tolerant quantum architectures" in summary

    nsf_sum = _extract_nsf_summary({"html": html, "summary": summary, "title": "NSF QISE"})
    assert "fault-tolerant quantum architectures" in nsf_sum

    esa_txt = "How much funding is available? Pilot Projects Activity cost Up to €600,000 (limited to eligible cost)."
    assert parse_money_text(esa_txt, "Europa") == 600000.0


def test_darpa_instrument_classification():
    from app.collectors.sources.us_federal import _classify_darpa_instrument

    assert _classify_darpa_instrument("RFI: Quantum Computing - Applications Workshops") == "SN/RFI"
    assert _classify_darpa_instrument("Future Announcement: Quantum Workshops", "Special Notice (SN)") == "SN/RFI"
    assert _classify_darpa_instrument("CODORD Disruption Opportunity (DARPA-PA-25-01)") == "DO (Disruption Opportunity)"
    assert _classify_darpa_instrument("Young Faculty Award (DARPA-RA-25-02) Research Announcement") == "RA (Research Announcement)"
    assert _classify_darpa_instrument("Quantum Benchmarking Initiative (QBI) 2026 Announcement") == "PA / Solicitation"
