"""Testes de cronograma, retificações e motor único de status operacional."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.domain.schedule import extract_labeled_events, extract_submission_deadline_strict, resolve_schedule
from app.domain.status import STATUS_TZ, classify_tipo_oportunidade, derive_status_row, resolve_submission_status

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
