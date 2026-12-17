"""Motor único de status operacional, datas, valores e classificações de oportunidades."""
from __future__ import annotations

import re
from datetime import date, datetime, time
from html import escape as html_escape
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from app.config import STATUS_TZ_NAME
from app.domain.schedule import extract_submission_deadline_strict, parse_br_date_token
from app.domain.text_search import normalize_text

STATUS_TZ = ZoneInfo(STATUS_TZ_NAME)
STATUS_URGENT_DAYS = 14
STATUS_ENUM = (
    "aberto",
    "encerrando",
    "em_breve",
    "encerrado",
    "em_julgamento",
    "suspenso",
    "cancelado",
    "desconhecido",
)

TIPOS_OPORTUNIDADE = (
    "Bolsas",
    "Fomento à pesquisa",
    "Fomento a eventos",
    "Financiamento",
    "Subvenção econômica",
    "Prêmio",
    "Licitação",
    "Incentivos fiscais à PD&I",
    "Capital de risco",
    "Outros",
)

REGION_CHOICES = ("Todas", "Brasileiras", "Europeias", "Demais regiões")
EUROPEAN_COUNTRIES = {
    "uniao europeia", "europa", "alemanha", "franca", "espanha", "portugal", "italia",
    "reino unido", "holanda", "paises baixos", "belgica", "suica", "austria", "irlanda",
    "noruega", "suecia", "finlandia", "dinamarca", "islandia", "polonia", "republica tcheca",
    "tchequia", "hungria", "grecia", "romenia", "bulgaria", "croacia", "eslovenia",
    "eslovaquia", "estonia", "letonia", "lituania", "luxemburgo", "malta", "chipre",
    "european union", "germany", "europe",
}

_RE_FLUXO_TEXT = re.compile(
    r"\b(fluxo cont[ií]nuo|submiss[aã]o cont[ií]nua|inscri[cç][oõ]es cont[ií]nuas|continuous submission|"
    r"open continuously|accepted at any time|submit(?:ted)? at any time|rolling basis|sem prazo limite|permanente|ao longo do ano)\b",
    re.IGNORECASE,
)


def status_now() -> datetime:
    return datetime.now(STATUS_TZ)


def status_today() -> date:
    return status_now().date()


def parse_date_safe(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s or s.lower() in {"na", "none", "null", "nan", "nat", "-"}:
        return None

    # ISO prefix YYYY-MM-DD
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass

    # BR DMY DD/MM/YYYY or DD-MM-YYYY
    m_dmy = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", s)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += 2000
        try:
            return date(y, m, d)
        except ValueError:
            # Try MDY fallback if day/month swapped
            try:
                return date(y, d, m)
            except ValueError:
                pass

    return parse_br_date_token(s)


def parse_status_instant(value: Any, default_hour: int = 23, default_min: int = 59, default_sec: int = 59) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=STATUS_TZ)
    if isinstance(value, date):
        return datetime.combine(value, time(default_hour, default_min, default_sec), tzinfo=STATUS_TZ)
    s = str(value).strip()
    if not s or s.lower() in {"na", "none", "null", "nan", "nat"}:
        return None

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s[:19], fmt).replace(tzinfo=STATUS_TZ)
        except ValueError:
            continue

    d = parse_date_safe(s)
    if d is None:
        return None
    return datetime.combine(d, time(default_hour, default_min, default_sec), tzinfo=STATUS_TZ)


def parse_deadline_instant(value: Any) -> datetime | None:
    return parse_status_instant(value, 23, 59, 59)


def parse_opening_instant(value: Any) -> datetime | None:
    return parse_status_instant(value, 0, 0, 0)


def normalize_status_oficial(val: Any) -> str | None:
    if val is None:
        return None
    x = normalize_text(val).replace(" ", "_").replace("-", "_")
    if not x:
        return None
    if re.match(r"^(cancelad|revogad|anulad)", x):
        return "cancelado"
    if re.match(r"^(suspens|suspend)", x):
        return "suspenso"
    if re.match(r"^(encerrad|inscricoes_encerradas|fechad|closed|concluid|finalizad|expirad)", x):
        return "encerrado"
    if re.match(r"^(em_julgamento|julgamento|em_avaliacao|resultado)", x):
        return "em_julgamento"
    if re.match(r"^(em_breve|futur|upcoming|previst)", x):
        return "em_breve"
    if re.match(r"^(aberto|aberta|open|inscricoes_abertas|em_andamento_inscricoes)", x):
        return "aberto"
    return None


def _resolve_now(today: date | None = None, now: datetime | None = None) -> datetime:
    if now is not None:
        return now.astimezone(STATUS_TZ) if now.tzinfo else now.replace(tzinfo=STATUS_TZ)
    if today is not None:
        return datetime.combine(today, time(0, 0, 0), tzinfo=STATUS_TZ)
    return status_now()


def resolve_submission_status(
    data_limite: Any = None,
    data_abertura: Any = None,
    status_oficial: Any = None,
    fluxo_continuo: Any = False,
    today: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    nw = _resolve_now(today, now)
    off = normalize_status_oficial(status_oficial)
    dl = parse_deadline_instant(data_limite)
    ab = parse_opening_instant(data_abertura)
    fc = bool(fluxo_continuo) if fluxo_continuo is not None else False

    def mk(st: str, motivo: str, conflito: bool = False) -> dict[str, Any]:
        return {"status": st, "conflito": conflito, "motivo": motivo}

    if off in {"cancelado", "suspenso"}:
        return mk(off, "oficial")
    if off == "encerrado":
        conf = dl is not None and dl > nw
        return mk("encerrado", "oficial_prevalece_sobre_prazo_futuro" if conf else "oficial", conf)
    if off == "em_julgamento":
        return mk("em_julgamento", "oficial")
    if ab is not None and ab > nw:
        return mk("em_breve", "abertura_futura")
    if off == "em_breve" and (dl is None or dl > nw) and ab is None:
        return mk("em_breve", "oficial")
    if dl is not None:
        if dl < nw:
            conf = off == "aberto"
            return mk("encerrado", "prazo_vencido_prevalece_sobre_oficial" if conf else "prazo_vencido", conf)
        dias = (dl.astimezone(STATUS_TZ).date() - nw.astimezone(STATUS_TZ).date()).days
        if dias <= STATUS_URGENT_DAYS:
            return mk("encerrando", "janela_de_encerramento")
        return mk("aberto", "prazo_futuro")
    if fc:
        return mk("aberto", "fluxo_continuo")
    if off in {"aberto", "encerrando"}:
        return mk("aberto", "oficial")
    if off == "em_breve":
        return mk("em_breve", "oficial")
    if off == "encerrado":
        return mk("encerrado", "oficial")
    return mk("desconhecido", "sem_evidencia")


def derive_status_row(row: dict[str, Any], today: date | None = None, now: datetime | None = None) -> tuple[str, Any]:
    so_raw = row.get("status_oficial") or row.get("status_oportunidade")
    comb = " ".join(
        str(row.get(k) or "")
        for k in ("titulo", "descricao_resumida", "observacoes", "texto_bruto")
    )
    fc_raw = row.get("fluxo_continuo")
    if fc_raw is None or fc_raw == "":
        fc = bool(_RE_FLUXO_TEXT.search(comb))
    elif isinstance(fc_raw, (int, float)):
        fc = bool(int(fc_raw))
    elif isinstance(fc_raw, str):
        fc = fc_raw.strip().lower() in {"1", "true", "sim", "yes"}
    else:
        fc = bool(fc_raw)

    dl_val = row.get("data_limite")
    if (dl_val is None or str(dl_val).strip() == "") and not fc and comb.strip():
        extracted = extract_submission_deadline_strict(comb)
        if extracted is not None:
            dl_val = extracted.isoformat()

    res = resolve_submission_status(
        data_limite=dl_val,
        data_abertura=row.get("data_abertura"),
        status_oficial=so_raw,
        fluxo_continuo=fc,
        today=today,
        now=now,
    )
    return res["status"], dl_val


def status_display_label(status: str | None) -> str:
    labels = {
        "aberto": "Aberto",
        "encerrando": "Encerrando",
        "em_breve": "Em breve",
        "encerrado": "Encerrado",
        "em_julgamento": "Em julgamento",
        "suspenso": "Suspenso",
        "cancelado": "Cancelado",
        "desconhecido": "Desconhecido",
    }
    key = (status or "desconhecido").strip().lower()
    return labels.get(key, key.title())


def status_sort_rank(status: str | None) -> int:
    s = (status or "desconhecido").strip().lower()
    if s == "aberto":
        return 10
    if s == "encerrando":
        return 11
    if s in {"em_breve", "em breve"}:
        return 20
    if s in {"desconhecido", "a verificar", "a_verificar"}:
        return 30
    if s == "encerrado":
        return 40
    return 50


def format_br_number(val: Any, digits: int = 0) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "Não informado"
    if num != num:  # NaN
        return "Não informado"
    formatted = f"{num:,.{digits}f}"
    return formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def format_date_ddmmyyyy(val: Any) -> str:
    d = parse_date_safe(val)
    return d.strftime("%d/%m/%Y") if d else "Não informado"


def format_valor_display(valor: Any = None, valor_texto: Any = None, moeda: str = "BRL") -> str:
    vt = str(valor_texto or "").strip()
    if vt and vt.lower() not in {"na", "nao informado", "não informado", "-", "none"}:
        return vt
    try:
        num = float(valor)
    except (TypeError, ValueError):
        return "Não informado"
    if num <= 0 or num != num:
        return "Não informado"
    m = (moeda or "BRL").strip().upper()
    sym = "US$ " if m == "USD" else ("€ " if m == "EUR" else "R$ ")
    return sym + format_br_number(num, digits=2)


def deadline_days_remaining(data_limite: Any, today: date | None = None) -> int | None:
    d = parse_date_safe(data_limite)
    if d is None:
        return None
    ref = today if today is not None else status_today()
    return (d - ref).days


def deadline_band(data_limite: Any, derived_status: str | None = None, today: date | None = None) -> str:
    dias = deadline_days_remaining(data_limite, today=today)
    if derived_status is not None and derived_status.lower() not in {"aberto", "encerrando"}:
        return "x"
    if dias is None or dias < 0:
        return "x"
    if dias < 15:
        return "u"
    if dias <= 45:
        return "m"
    return "l"


def v12_adherence_level(score: Any = None, stored_level: Any = None) -> str:
    try:
        sc = float(score)
        if sc == sc:
            if sc >= 75:
                return "Muito alta"
            if sc >= 55:
                return "Alta"
            if sc >= 30:
                return "Média"
            return "Baixa"
    except (TypeError, ValueError):
        pass
    lv = normalize_text(stored_level)
    if not lv:
        return "Não calculada"
    if "muito" in lv:
        return "Muito alta"
    if lv.startswith("alt"):
        return "Alta"
    if lv.startswith("med"):
        return "Média"
    if lv.startswith("baix"):
        return "Baixa"
    return "Não calculada"


def standardize_funder_name(entidade: Any, fonte_oficial: Any = "", titulo: Any = "") -> str:
    ent = str(entidade or "").strip()
    fid = str(fonte_oficial or "").strip().lower()
    tit = normalize_text(titulo)
    ent_l = normalize_text(ent)

    rules = [
        (lambda: fid == "cnpq" or bool(re.search(r"\bcnpq\b|conselho nacional de desenvolvimento", ent_l)), "CNPq"),
        (lambda: fid == "capes" or bool(re.search(r"\bcapes\b|coordenacao de aperfeicoamento", ent_l)), "CAPES"),
        (lambda: fid == "codevasf" or "codevasf" in ent_l, "Codevasf"),
        (lambda: fid.startswith("doe_") or bool(re.search(r"department of energy|\bdoe\b", ent_l)), "DOE (EUA)"),
        (lambda: fid == "embrapii" or "embrapii" in ent_l, "Embrapii"),
        (lambda: fid == "faperj" or "faperj" in ent_l, "FAPERJ"),
        (lambda: fid == "fapesb" or "fapesb" in ent_l, "FAPESB"),
        (lambda: fid == "fapesp" or "fapesp" in ent_l, "FAPESP"),
        (lambda: fid == "fapemig" or "fapemig" in ent_l, "FAPEMIG"),
        (lambda: fid == "fapesc" or "fapesc" in ent_l, "FAPESC"),
        (lambda: fid == "fapema" or "fapema" in ent_l, "FAPEMA"),
        (lambda: fid == "fapeal" or "fapeal" in ent_l, "FAPEAL"),
        (lambda: fid == "facepe" or "facepe" in ent_l, "FACEPE"),
        (lambda: fid == "funcap" or "funcap" in ent_l, "FUNCAP"),
        (lambda: fid in {"finep", "finep_aero"} or bool(re.search(r"\bfinep\b", ent_l)), "Finep"),
        (lambda: fid == "nasa_sbir" or bool(re.search(r"\bnasa\b", ent_l)), "NASA (EUA)"),
        (lambda: bool(re.search(r"office of naval research|\bonr\b", f"{ent_l} {tit}")), "ONR (EUA)"),
        (lambda: fid == "sigitec" or "petrobras" in ent_l or "sigitec" in ent_l, "Petrobras"),
        (lambda: fid == "undp" or bool(re.search(r"\bpnud\b|\bundp\b|united nations development", ent_l)), "PNUD"),
        (lambda: fid == "sebrae" or "sebrae" in ent_l, "Sebrae e SENAI"),
        (lambda: fid == "secti_bahia" or "secti" in ent_l, "SECTI-BA"),
        (lambda: fid in {"nsf_international", "nsf_qise", "nsf_cise", "nsf_nqni"} or bool(re.search(r"\bnsf\b|national science foundation", ent_l)), "NSF (EUA)"),
        (lambda: fid == "darpa_quantum_benchmarking" or bool(re.search(r"\bdarpa\b", ent_l)), "DARPA (EUA)"),
        (lambda: fid == "neh" or bool(re.search(r"national endowment for the humanities|\bneh\b", ent_l)), "NEH (EUA)"),
        (lambda: fid in {"horizon_europe", "quantum"} or "horizon" in ent_l or "european commission" in ent_l, "Horizon Europe"),
        (lambda: fid == "erc" or "european research council" in ent_l, "ERC (UE)"),
        (lambda: fid == "esa_solutions" or "esa space" in ent_l or "european space agency" in ent_l, "ESA (UE)"),
        (lambda: fid == "daad" or "daad" in ent_l, "DAAD Brasil"),
        (lambda: fid == "humboldt" or "humboldt" in ent_l, "Humboldt (Alemanha)"),
        (lambda: fid == "bndes" or bool(re.search(r"\bbndes\b", ent_l)), "BNDES"),
        (lambda: fid in {"bnb_fundeci", "bnb_hubine"} or bool(re.search(r"banco do nordeste|\bbnb\b|fundeci", ent_l)), "BNB"),
        (lambda: fid == "fab_dcta" or "dcta" in ent_l or "fab" in ent_l or "comando da aeronautica" in ent_l, "DCTA/FAB"),
        (lambda: fid == "aeb" or "agencia espacial brasileira" in ent_l or bool(re.search(r"\baeb\b", ent_l)), "AEB"),
        (lambda: fid == "embrapa" or "embrapa" in ent_l, "Embrapa"),
        (lambda: fid == "sudene" or "sudene" in ent_l, "SUDENE"),
        (lambda: fid == "softex" or "softex" in ent_l, "Softex"),
        (lambda: fid == "uk_pact" or "uk pact" in ent_l or "ukpacket" in ent_l, "UK PACT"),
        (lambda: fid == "ics" or ent_l == "ics" or "clima e sociedade" in ent_l, "iCS"),
    ]
    out = ent
    for cond, label in rules:
        if cond():
            out = label
    if fid == "grants_gov" and out == ent and "office of naval research" not in tit:
        out = "Grants.gov (EUA)"
    return out or "Não informado"


_BR_ENTITIES = {
    "cnpq", "capes", "finep", "embrapii", "codevasf", "petrobras", "sebrae e senai",
    "faperj", "fapesp", "fapemig", "fapesc", "fapema", "fapeal", "facepe", "funcap",
    "bndes", "bnb", "aeb", "dcta/fab", "embrapa", "sudene", "softex",
}


def classify_abrangencia_nivel(pais_origem: Any, localidade: Any = "", titulo: Any = "", entidade: Any = "") -> str:
    p = normalize_text(pais_origem)
    comb = " ".join(filter(None, [p, normalize_text(localidade), normalize_text(titulo), normalize_text(entidade)]))
    if re.search(r"\bfapesb\b|\bsecti[- ]?ba\b|\bbahia\b|\bsalvador\b", comb):
        return "Bahia"
    if re.search(r"brasil|brazil", p) or normalize_text(entidade) in _BR_ENTITIES:
        return "Brasil"
    return "Internacional"


def detect_contratacao_servico(titulo: Any = "", tipo_oportunidade: Any = "", entidade: Any = "", fonte_oficial: Any = "") -> bool:
    tit = normalize_text(titulo)
    tp = normalize_text(tipo_oportunidade)
    ent = normalize_text(entidade)
    fid = str(fonte_oficial or "").strip().lower()
    is_pnud = fid == "undp" or bool(re.search(r"\bpnud\b|\bundp\b", ent))
    is_petro_op = "petrobras" in ent and bool(re.match(r"^op\d{3,4}\b", tit))
    has_svc_kw = bool(
        re.search(
            r"contratacao de (empresa|servico)|aquisicao de licenca|pregao|tomada de preco|"
            r"cotacao eletr|rfp|request for proposal|procurement notice|consultoria individual|\bic\b.*avaliacao",
            tit,
        )
    )
    return (tp == "contratacao de servico") or is_pnud or is_petro_op or has_svc_kw


def detect_restricao_elegibilidade(
    titulo: Any = "",
    entidade: Any = "",
    elegibilidade: Any = "",
    texto_bruto: Any = "",
    tipo_oportunidade: Any = "",
    fonte_oficial: Any = "",
) -> tuple[bool, str | None]:
    tit = normalize_text(titulo)
    ent = normalize_text(entidade)
    elg = normalize_text(elegibilidade)
    tp = normalize_text(tipo_oportunidade)
    fid = str(fonte_oficial or "").strip().lower()

    if (fid == "nasa_sbir" or re.search(r"\bnasa\b", ent)) and re.search(r"\bsbir\b|\bsttr\b", f"{tit} {tp}"):
        return False, "Restrita a pequenas empresas dos EUA"

    if re.search(r"\bfip\b|selecao de gestor de fundo|gestor(?:es)? de fundo", f"{tit} {tp}") or re.search(
        r"gestores de fundos registrados na cvm|administradores de carteiras registrados na cvm", elg
    ):
        return False, "Destinada a gestores de fundos registrados na CVM"

    return True, None


def classify_categoria_pesquisa(tipo_contratacao_servico: bool, abrangencia_nivel: str, titulo: Any = "") -> str:
    if tipo_contratacao_servico:
        return "Contratação de serviço"
    tit = normalize_text(titulo)
    if abrangencia_nivel == "Internacional" or re.search(
        r"colaboracao internacional|cooperacao internacional|bilateral|international collaboration", tit
    ):
        return "Colaboração internacional em projetos de pesquisa"
    return "Financiamento de atividades acadêmicas"


def classify_tipo_oportunidade(tipo: Any, texto: Any = "", titulo: Any = "", entidade: Any = "") -> str:
    t = normalize_text(str(tipo or "").replace("_", " "))
    x = normalize_text(str(texto or "").replace("_", " "))
    ttl = normalize_text(str(titulo or texto or "").replace("_", " "))
    ent = normalize_text(str(entidade or "").replace("_", " "))

    canon_map = {normalize_text(v): v for v in TIPOS_OPORTUNIDADE}
    if t in canon_map:
        return canon_map[t]

    if re.search(r"licita|pregao|cpsi|encomenda tecnologica|compra publica|procurement|tender", t):
        return "Licitação"
    if re.search(r"premi|award|prize|recogni", t):
        return "Prêmio"
    if re.search(r"lei do bem|incentivo fiscal|tax", t):
        return "Incentivos fiscais à PD&I"
    if re.search(r"capital de risco|venture|equity|investimento", t):
        return "Capital de risco"
    if re.search(r"^subven|subvencao economica", t):
        return "Subvenção econômica"
    if re.search(r"bolsa|beca|fellowship|scholarship|msca|doctoral|estagio|pos-?doutor", t):
        return "Bolsas"
    if re.search(r"^financiamento|reembolsavel$", t) and "nao reembolsavel" not in t:
        return "Financiamento"

    if re.search(r"\b(licitacao|pregao eletronico|pregao|tomada de precos|concorrencia publica|dispensa de licitacao|cpsi|contrato publico para solucao inovadora|encomenda tecnologica)\b", x):
        return "Licitação"
    if re.search(r"\b(premio|premiacao|prize)\b", x) or (re.search(r"\baward\b", ttl) and "manage your award" not in ttl):
        return "Prêmio"
    if re.search(r"\b(lei do bem|incentivos? fisca[li]s?|rota 2030|programa mover|beneficio fiscal|deducao fiscal)\b", x):
        return "Incentivos fiscais à PD&I"
    if re.search(r"^fip\b|\bfip ", ttl) or re.search(r"\b(capital de risco|venture capital|corporate venture|capital semente|seed capital|fundo de investimento|investimento em startups?|equity)\b", x):
        return "Capital de risco"
    if re.search(r"\b(apoio|promocao|realizacao|organizacao|participacao)( (a|de|em|para))? (eventos?|congressos?|seminarios?|simposios?|workshops?|conferencias?|feiras?|olimpiadas?|reunioes cientificas)\b|\b(paep|arc)\b|support for (conferences?|workshops?|events?)|conference support|travel grants?", ttl):
        return "Fomento a eventos"
    if re.search(r"\b(bolsas?|fellowships?|scholarships?|becas?|pos-?doutorado|postdoc(?:toral)?|doutorado sanduiche|mestrado|iniciacao cientifica|marie sklodowska|msca|estagio)\b", x):
        return "Bolsas"
    if re.search(r"\b(subvencao|subvencao economica|tecnova|centelha|catalisa|mais inovacao|pipe)\b", x):
        return "Subvenção econômica"
    if re.search(r"\b(financiamento reembolsavel|linha de credito|credito|emprestimo|reembolsavel|bndes (mais inovacao|fundo clima)|finame|loan)\b", x) and not re.search(r"nao reembolsavel|non-?reimbursable", x):
        return "Financiamento"

    if re.search(r"^(edital|chamada|chamada publica|grant|grants|apoio institucional|nao reembolsavel|cooperacao|research)", t) or re.search(r"fomento|pesquisa|desenvolvimento|cientific", t):
        return "Fomento à pesquisa"
    if re.search(r"\b(chamada|edital|grant|funding opportunity|call for proposals|nofo|horizon|pesquisa|research|p&d|pd&i|inovacao)\b", x):
        return "Fomento à pesquisa"
    if re.search(r"horizon|european commission|comissao europeia|\berc\b|\beic\b|cnpq|capes|\bfap|finep|\bnsf\b|\\bdoe\\b|darpa|embrapii|grants\.gov|daad|humboldt|undp|sigitec", ent):
        return "Fomento à pesquisa"

    return "Outros"


def region_matches(pais: Any, region: str | None) -> bool:
    reg = (region or "Todas").strip()
    p = str(pais or "").strip()
    p_l = normalize_text(p)
    is_br = p in {"Brasil", "Brazil"}
    is_eu = p_l in EUROPEAN_COUNTRIES
    if reg == "Brasileiras":
        return is_br
    if reg == "Europeias":
        return is_eu
    if reg == "Demais regiões":
        return (not is_br) and (not is_eu)
    if reg == "Internacionais":
        return not is_br
    return True


_RE_BROKEN_ATTR_FRAG = re.compile(
    r'\b(?:a|span|div|i|button|img)\s+class=["\'][^"\']*["\']\s*/?>?',
    re.IGNORECASE,
)
_RE_SHARE_NOISE = re.compile(
    r"Compartilhe\s*:.*?(?:Copiar para [aá]rea de transfer[eê]ncia)|"
    r"Compartilhe\s+por\s+(?:Facebook|Twitter|LinkedIn|WhatsApp|E-?mail)|"
    r"Compartilhe\s*:",
    re.IGNORECASE,
)
_RE_PLONE_NOISE = re.compile(
    r"TODO\s*:\s*Fazer esta compara[çc][ãa]o de uma forma melhor|"
    r"(?:Publicado|Atualizado)\s+em\s+\d{2}/\d{2}/\d{4}(?:\s+\d{1,2}h\d{2})?|"
    r"link para Copiar para [aá]rea de transfer[eê]ncia",
    re.IGNORECASE,
)


def clean_opportunity_text(descricao: Any, titulo: Any = "") -> str:
    txt = str(descricao or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = _RE_BROKEN_ATTR_FRAG.sub(" ", txt)
    txt = re.sub(r"</?(?:a|span|div)\b", " ", txt, flags=re.IGNORECASE)
    txt = _RE_SHARE_NOISE.sub(" ", txt)
    txt = _RE_PLONE_NOISE.sub(" ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    tit = re.sub(r"\s+", " ", str(titulo or "")).strip()
    if tit and txt.lower().startswith(tit.lower()):
        rest = txt[len(tit):].lstrip(" :-–—|.,")
        if len(rest) >= 25:
            txt = rest
    return txt


def objeto_financiamento_curto(descricao: Any, max_chars: int = 220) -> str:
    txt = clean_opportunity_text(descricao)
    if not txt or txt.lower() in {"na", "resumo não disponível.", "resumo não disponível", "resumo nao disponivel"}:
        return "Consulte o edital para o objeto de financiamento."
    if len(txt) > max_chars:
        txt = txt[: max_chars - 3] + "..."
    return html_escape(txt)
