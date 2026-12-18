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


def test_liferay_pdf_uuid_and_finep_docs_extraction():
    from app.collectors.transport import extract_pdf_links, extract_best_summary, parse_money_text
    from app.collectors.sources.br_finep_bndes import _finep_extract_doc_links
    from app.domain.schedule import extract_submission_deadline_strict

    bnb_html = """
    <html><body>
      <a href="/documents/45887/10820144/Edital+FUNDECI+01_2026.pdf/2e7be3d1-bfce-fb48-8b86-fd5c74bd75fc?t=179692">Edital PDF</a>
    </body></html>
    """
    pdfs = extract_pdf_links(bnb_html, "https://www.bnb.gov.br/fundeci/editais")
    assert len(pdfs) == 1
    assert "Edital+FUNDECI+01_2026.pdf/2e7be3d1-bfce-fb48-8b86-fd5c74bd75fc" in pdfs[0]

    finep_docs = [
        {"legenda": "Resultado Final", "documentoProprietario": {"link": {"href": "/documents/20120/res.pdf/111?download=true"}, "name": "res.pdf"}},
        {"legenda": "Edital", "documentoProprietario": {"link": {"href": "/documents/20120/edital.pdf/222?download=true"}, "name": "edital.pdf"}},
    ]
    ranked = _finep_extract_doc_links(finep_docs)
    assert len(ranked) == 2
    assert "edital.pdf" in ranked[0][0]

    full_txt = (
        "Menu de Acessibilidade\nSeu navegador não consegue exibir corretamente.\n"
        "1. DO OBJETO\nTem por objeto selecionar projetos de bioeconomia no semiárido nordestino com foco em inovação sustentável.\n"
        "Período de inscrições: 01/02/2027 a 15/03/2027\n"
    )
    summary = extract_best_summary(full_txt, title="Edital BNB 01/2026")
    assert "bioeconomia no semiárido" in summary
    assert "Acessibilidade" not in summary

    assert extract_submission_deadline_strict(full_txt).isoformat() == "2027-03-15"
    assert parse_money_text("Bolsa mensal de 3 mil euros para pesquisa na Alemanha", "Alemanha") == 3000.0
    assert parse_money_text("The monthly fellowship amount is €3,000 plus benefits.", "Alemanha") == 3000.0


def test_events_upsert_and_helpers(tmp_path):
    from app.db.connection import Database
    from app.db.schema import init_database
    from app.db.repository import list_eventos, upsert_evento, upsert_tracked_eventos
    from app.collectors.events_collector import _extract_date_period, _extract_modality, _extract_participants

    assert "18 a 21/05/2027" in (_extract_date_period("Vitória/ES, 18 a 21/05/2027.") or "")
    assert _extract_modality("Evento Híbrido (Virtual e Presencial)") == "Híbrido (Virtual e Presencial)"
    assert "pesquisadores" in _extract_participants("Voltado a pesquisadores e docentes de inovação.", "Padrão").lower()

    db = init_database(Database(db_path=str(tmp_path / "ev_test.sqlite"), database_url=""))
    res = upsert_tracked_eventos(db, [{
        "nome": "XI ENEI 2027",
        "sigla": "XI ENEI",
        "area": "Economia Industrial",
        "assunto": "Inovação e CT&I",
        "participantes": "Pesquisadores e docentes",
        "modalidade": "Presencial",
        "instituicao_organizadora": "ABEIN / UFES",
        "data_evento": "18 a 21/05/2027",
        "prazo_submissao": "01/02/2027",
        "local_evento": "Vitória/ES",
        "url": "http://www.abein.org/pagina.php?slug=xi-enei-2027",
        "descricao": "Encontro Nacional de Economia Industrial e Inovação",
        "fonte_url": "http://www.abein.org/pagina.php?slug=xi-enei-2027",
    }])
    assert res["saved"] == 1
    items = list_eventos(db)
    assert len(items) == 1
    assert items[0]["assunto"] == "Inovação e CT&I"

    # Manual edit by developer is preserved on subsequent auto-collect
    upsert_evento(db, {
        "id": items[0]["id"],
        "nome": "XI ENEI 2027 (Editado)",
        "url": "http://www.abein.org/pagina.php?slug=xi-enei-2027",
        "fonte_url": "http://www.abein.org/pagina.php?slug=xi-enei-2027",
        "criado_por": "dev@cimatec.br",
    })
    res2 = upsert_tracked_eventos(db, [{
        "nome": "XI ENEI 2027",
        "fonte_url": "http://www.abein.org/pagina.php?slug=xi-enei-2027",
    }])
    assert res2["saved"] == 0
    assert list_eventos(db)[0]["nome"] == "XI ENEI 2027 (Editado)"


def test_value_extractor_embrapii_and_boilerplate_filters():
    from app.collectors.transport import (
        extract_best_summary,
        extract_meta_title,
        extract_structured_page_text,
        parse_money_text,
    )

    embrapii_txt = (
        "4. DOS RECURSOS FINANCEIROS\n"
        "A EMBRAPII disponibilizará inicialmente R$ 12 milhões em recursos não reembolsáveis "
        "para apoio a projetos de alta complexidade em Economia Circular."
    )
    assert parse_money_text(embrapii_txt, "Brasil") == 12000000.0

    noisy_html = """
    <html><head><title>.</title></head><body>
      <div class="usa-banner">An official website of the United States government Here's how you know</div>
      <main>
        <p>1. OBJETO DA CHAMADA .................................................... 4</p>
        <p>SELEÇÃO PÚBLICA MCTI/FINEP -&nbsp;Esta chamada visa selecionar propostas de PD&amp;I em IA.</p>
      </main>
    </body></html>
    """
    assert extract_meta_title(noisy_html) == ""
    clean_txt = extract_structured_page_text(noisy_html)
    assert "Official websites use" not in clean_txt
    assert "United States government" not in clean_txt
    assert "........" not in clean_txt
    assert "&nbsp;" not in clean_txt

    best = extract_best_summary(clean_txt, html_text=noisy_html, title="Chamada IA")
    assert "selecionar propostas de PD&I" in best
    assert "United States government" not in best


def test_cleanup_stale_and_duplicate_opportunities(tmp_path):
    from app.db.connection import Database
    from app.db.repository import cleanup_stale_and_duplicate_opportunities, track_opportunity, upsert_opportunities
    from app.db.schema import init_database

    db = init_database(Database(db_path=str(tmp_path / "cleanup.sqlite"), database_url=""))
    upsert_opportunities(db, [
        {"id_registro": "manual:keep1", "entidade": "AEB", "fonte_oficial": "aeb", "titulo": ".", "link_detalhe": "https://www.gov.br/aeb/manual", "descricao_resumida": "Item manual protegido"},
        {"id_registro": "aeb_dot", "entidade": "AEB", "fonte_oficial": "aeb", "titulo": ".", "link_detalhe": "https://www.gov.br/aeb/dot.pdf", "descricao_resumida": "Lixo ponto"},
        {"id_registro": "aeb_dec", "entidade": "AEB", "fonte_oficial": "aeb", "titulo": "Decreto nº 9.739", "link_detalhe": "https://www.planalto.gov.br/ccivil_03/decreto/d9739.htm"},
        {"id_registro": "embrapa_pe", "entidade": "Embrapa", "fonte_oficial": "embrapa", "titulo": "Pregão Eletrônico 05/2026 - Material de escritório"},
        {"id_registro": "fapesp_menu", "entidade": "FAPESP", "fonte_oficial": "fapesp", "titulo": "Para as Empresas"},
        {"id_registro": "darpa_rfi", "entidade": "DARPA (EUA)", "fonte_oficial": "darpa_quantum_benchmarking", "titulo": "RFI: Quantum Computing Workshops"},
        {"id_registro": "heu_zombie", "entidade": "Horizon Europe", "fonte_oficial": "horizon_europe", "titulo": "HORIZON-CL4-2023-HUMAN-01", "descricao_resumida": "Consulte o edital para o objeto de financiamento."},
        {"id_registro": "bndes_old", "entidade": "BNDES", "fonte_oficial": "bndes", "titulo": "CPSI nº 001/2026 – Desafio Saúde", "link_detalhe": "https://www.bndes.gov.br/wps/portal/site/home/!ut/p/z0/old", "ultima_atualizacao": "2026-12-17T10:00:00"},
        {"id_registro": "bndes_new", "entidade": "BNDES", "fonte_oficial": "bndes", "titulo": "CPSI nº 001/2026 - Desafio Saúde", "descricao_resumida": "Resumo completo da contratação inovadora.", "valor_financiado": 2500000.0, "data_limite": "2027-03-30", "link_detalhe": "https://www.bndes.gov.br/chamadas/cpsi-001", "ultima_atualizacao": "2026-12-18T10:00:00"},
    ])
    track_opportunity(db, "bndes_old", "acompanhando")

    stats = cleanup_stale_and_duplicate_opportunities(db)
    assert stats["deleted_junk"] == 6
    assert stats["deleted_duplicates"] == 1
    remaining = {r["id_registro"] for r in db.query("SELECT id_registro FROM oportunidades")}
    assert remaining == {"manual:keep1", "bndes_new"}
    tracked = {r["id_oportunidade"] for r in db.query("SELECT id_oportunidade FROM editais_rastreados")}
    assert tracked == {"bndes_new"}


def test_cleanup_entity_unification_and_eu_quantum_nsf_banner(tmp_path):
    from app.db.connection import Database
    from app.db.repository import cleanup_stale_and_duplicate_opportunities, upsert_opportunities
    from app.db.schema import init_database
    from app.collectors.sources.us_federal import _parse_grants_num

    assert _parse_grants_num("500000") == 500000.0
    assert _parse_grants_num("none") is None

    db = init_database(Database(db_path=str(tmp_path / "cleanup2.sqlite"), database_url=""))
    upsert_opportunities(db, [
        {"id_registro": "q_empty", "entidade": "EU Quantum Technologies", "fonte_oficial": "quantum", "titulo": "HORIZON-CL4-2023-HUMAN-01", "descricao_resumida": ""},
        {"id_registro": "q_code", "entidade": "EU Quantum Technologies", "fonte_oficial": "quantum", "titulo": "HORIZON-JU-SNS-2024", "descricao_resumida": "HORIZONTE-JU-SNS-2024"},
        {"id_registro": "nsf_banner", "entidade": "NSF CISE", "fonte_oficial": "nsf_cise", "titulo": "Robotics", "descricao_resumida": "An official website of the United States government Here's how you know Official websites use .gov"},
        {"id_registro": "fapesp_nav", "entidade": "FAPESP", "fonte_oficial": "fapesp", "titulo": "Consulta aos Dados da Instituição", "descricao_resumida": "Consulta aos Dados da Instituição"},
        {"id_registro": "sebrae_old_ent", "entidade": "SEBRAE / SENAI", "fonte_oficial": "sebrae", "titulo": "Edital de Inovação para a Indústria", "valor_financiado": 400000.0, "descricao_resumida": "Chamada contínua de P&D+i."},
    ])
    stats = cleanup_stale_and_duplicate_opportunities(db)
    assert stats["deleted_junk"] == 4
    rows = db.query("SELECT id_registro, entidade FROM oportunidades")
    assert len(rows) == 1
    assert rows[0]["id_registro"] == "sebrae_old_ent"
    assert rows[0]["entidade"] == "Sebrae e SENAI"


def test_rich_schedule_ai_fallback_and_suspect_collection(tmp_path, monkeypatch):
    from datetime import date
    import json
    from app.domain.schedule import infer_schedule_metadata
    from app.services import ai_client
    from app.db.connection import Database
    from app.db.schema import init_database
    from app.db.repository import upsert_opportunities
    from app.collectors import registry

    # 1. Rich schedule inference (continuo + proximo_corte + prazo_trecho)
    meta = infer_schedule_metadata({
        "titulo": "Chamada Fluxo Contínuo",
        "fluxo_continuo": 1,
        "texto_bruto": "Submissões em fluxo contínuo. Próxima data limite de corte: 30/06/2027.",
    }, today=date(2026, 12, 18))
    assert meta["prazo_tipo"] == "continuo"
    assert meta["proximo_corte"] == "2027-06-30"
    assert meta["prazo_trecho"] and "30/06/2027" in meta["prazo_trecho"]

    # 2. Hybrid AI fallback recovers grounded values and rejects hallucinated ones
    monkeypatch.setattr(ai_client, "ai_available", lambda: True)
    monkeypatch.setattr(
        ai_client,
        "ai_request_with_fallback",
        lambda prompt, system_prompt="": (json.dumps({
            "valor_global": 25000000.0,
            "moeda": "BRL",
            "data_limite": "2027-03-15",
            "prazo_tipo": "prazo",
            "proximo_corte": None,
            "prazo_trecho": "Inscrições até 15/03/2027.",
            "resumo_objeto": "Apoio a projetos cooperativos de PD&I em inteligência artificial industrial.",
        }), "groq"),
    )
    enriched = ai_client.extract_missing_fields_with_ai({
        "titulo": "Chamada IA Industrial",
        "pais_origem": "Brasil",
        "descricao_resumida": "Chamada IA Industrial",
        "texto_bruto": "O programa destina R$ 25 milhões no total para projetos em IA. Inscrições até 15/03/2027.",
    })
    assert enriched["valor_financiado"] == 25000000.0
    assert enriched["data_limite"] == "2027-03-15"
    assert "inteligência artificial" in enriched["descricao_resumida"]
    assert "valor_ia" in enriched["campos_inferidos_ia"]

    # Hallucinated figure without grounding in source text is rejected
    monkeypatch.setattr(
        ai_client,
        "ai_request_with_fallback",
        lambda prompt, system_prompt="": (json.dumps({"valor_global": 99999999.0}), "groq"),
    )
    rejected = ai_client.extract_missing_fields_with_ai({
        "titulo": "Sem valor no edital",
        "descricao_resumida": "Descrição suficientemente longa para não precisar de novo resumo detalhado.",
        "texto_bruto": "Chamada pública de seleção sem orçamento definido previamente para os participantes.",
    })
    assert rejected.get("valor_financiado") is None

    # 3. Suspicious drop to 0 when source had active rows previously
    db = init_database(Database(db_path=str(tmp_path / "suspect.sqlite"), database_url=""))
    upsert_opportunities(db, [{
        "id_registro": "fapeg_old",
        "entidade": "FAPEG",
        "fonte_oficial": "fapeg",
        "titulo": "Edital FAPEG 01/2026",
        "status_oportunidade": "aberto",
        "data_limite": "2027-05-01",
    }])
    db.execute(
        "INSERT OR IGNORE INTO fontes_financiamento (id_fonte, nome_fonte, sigla, pais) VALUES (?, ?, ?, ?)",
        ["fapeg", "FAPEG", "FAPEG", "Brasil"],
    )
    monkeypatch.setattr(
        registry,
        "collect_source",
        lambda src, max_pages=5, max_records=20, use_ai=False: {
            "source_id": src["id_fonte"],
            "records": [],
            "paginas": 1,
            "latency": 0.1,
            "diagnostics": {"state": "vazio_confirmado"},
        },
    )
    res_col = registry.collect_all_sources(db, source_ids=["fapeg"])
    assert len(res_col["suspect_sources"]) == 1
    logs = db.query("SELECT status_execucao, mensagem FROM logs_coleta WHERE fonte = 'fapeg' ORDER BY id DESC LIMIT 1")
    assert logs and logs[0]["status_execucao"] == "suspeito"
    assert "havia 1 ativos anteriormente" in logs[0]["mensagem"]
