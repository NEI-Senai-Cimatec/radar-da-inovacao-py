"""Testes de cronograma, retificações e motor único de status operacional."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.domain.schedule import extract_labeled_events, extract_submission_deadline_strict, resolve_schedule
from app.domain.status import STATUS_TZ, classify_tipo_oportunidade, clean_opportunity_text, derive_status_row, resolve_submission_status

TZ = ZoneInfo(STATUS_TZ.key)


def test_schedule_retification_overrides_original():
    orig_txt = "Submissão das propostas: 01/03/2026 a 15/03/2026\nResultado final: 10/04/2026"
    retif_txt = "Envio das propostas: até 25/03/2026"
    sched = resolve_schedule([
        {"events": extract_labeled_events(orig_txt), "retificado": False, "nome": "edital.pdf", "ordem": 1},
        {"events": extract_labeled_events(retif_txt), "retificado": True, "nome": "retificacao.pdf", "ordem": 2},
    ])
    assert sched["retificacao_aplicada"] is True
    assert sched["data_limite"] == "2026-03-25"
    assert extract_submission_deadline_strict("Submissão de propostas até 30/11/2026") == date(2026, 11, 30)


def test_status_precedence():
    nw = datetime(2026, 6, 10, 12, 0, tzinfo=TZ)
    assert resolve_submission_status(data_limite="2026-06-15", now=nw)["status"] == "encerrando"
    assert resolve_submission_status(data_limite="2026-08-15", now=nw)["status"] == "aberto"
    assert resolve_submission_status(data_limite="2026-05-01", status_oficial="aberto", now=nw)["status"] == "encerrado"
    assert resolve_submission_status(fluxo_continuo=True, now=nw)["status"] == "aberto"

    st, _ = derive_status_row({"titulo": "Edital permanente em fluxo contínuo"}, now=nw)
    assert st == "aberto"
    assert classify_tipo_oportunidade("edital", "Bolsas de doutorado sanduíche CAPES") == "Bolsas"


def test_clean_opportunity_text_strips_govbr_plone_noise():
    dirty = (
        'Chamada Pública MCTI/CNPq/ANR N° 32/2026 Compartilhe: Compartilhe por Facebook '
        'Compartilhe por Twitter link para Copiar para área de transferência '
        'a class="toggle-social-links"> <span class="fas fa-share-alt"></span> </a '
        'Publicado em 03/09/2026 08h00 TODO: Fazer esta comparação de uma forma melhor '
        'Atualizado em 04/09/2026 11h26 Chamada Pública entre o CNPq e a ANR.'
    )
    cleaned = clean_opportunity_text(dirty, titulo="Chamada Pública MCTI/CNPq/ANR N° 32/2026")
    assert "Compartilhe" not in cleaned
    assert "toggle-social-links" not in cleaned
    assert "TODO:" not in cleaned
    assert "Publicado em" not in cleaned
    assert cleaned == "Chamada Pública entre o CNPq e a ANR."
