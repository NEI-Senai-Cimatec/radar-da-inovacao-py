"""Validação de aquisição, escopo, identidade estável e filtro do universo público."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.domain.text_search import normalize_text

VALIDATOR_VERSION = "br-integrity-1.0"
VALIDATION_STATES = ("validado", "a_verificar", "rejeitado", "quarentena")

ACQUISITION_KINDS = (
    "conteudo", "tls_error", "browser_interstitial", "blocked", "login",
    "captcha", "maintenance", "spa_shell", "empty", "http_error", "network_error",
)

SOURCE_RESULT_STATES = (
    "sucesso", "vazio_confirmado", "parcial", "erro_rede", "erro_tls",
    "bloqueio", "erro_parser", "erro_persistencia",
)

SCOPE_DECISION = {
    "fomento": "validar",
    "bolsa": "validar",
    "aceleracao": "validar",
    "cpsi": "validar",
    "consultoria": "revisar",
    "evento": "revisar",
    "concurso_cargo": "rejeitar",
    "compra_comum": "rejeitar",
    "credito_generico": "rejeitar",
    "institucional": "rejeitar",
    "navegacao": "rejeitar",
    "intersticial": "rejeitar",
    "sintetico": "quarentena",
    "indeterminado": "revisar",
}

SYNTHETIC_TITLES = {
    "chamada p&d anp/shell - descarbonizacao e tecnologias submarinas (rov/auv)",
    "chamada publica uniespaco - pesquisa em satelites, vants e sensoriamento remoto",
    "edital dcta/fab - pesquisa em propulsao aeroespacial, radares e vants",
    "edital fundeci - inovacao para convivencia com o semiarido, agro 4.0 e hidrogenio verde",
    "chamada embrapa - bioeconomia, agrotech e inovacao para o sertao",
}

_NAV_TITLES = {
    "imprensa", "acessibilidade", "bndes data", "mapa do site", "busca", "para voce",
    "para empresas", "poder publico", "internet banking bnb", "onde atuamos", "conhecimento",
    "efetividade", "aviso", "destaques principais com rolagem de tela", "desenvolvimento sustentavel",
    "solicite seu financiamento", "pesquisa", "dados de pesquisa", "portfolios de projetos",
    "politica de inovacao", "cultura", "etene", "produtos e servicos", "sobre o banco",
    "fale conosco", "ouvidoria", "transparencia", "licitacoes", "consulta a operacoes do bndes",
    "moedas contratuais - bndes", "servicos e informacoes do brasil", "bndes 2026",
    "bndes - brazilian development bank", "bndes mpme - consulta de operacoes indiretas",
    "credenciamento de maquinas, equipamentos, sistemas e componentes",
}

_NAV_HOSTS = re.compile(r"(instagram|youtube|youtu\.be|facebook|twitter|x\.com|linkedin|flickr|tiktok|whatsapp|t\.me|spotify)\.")

_INTERSTITIAL_TITLES = {
    "sua conexao nao e particular", "your connection is not private", "privacy error",
    "attention required! | cloudflare", "just a moment...", "access denied",
    "403 forbidden", "404 not found", "pagina nao encontrada", "erro 404",
    "javascript is disabled", "sam.gov", "sam acquisition 360", "sign in", "login",
    "log in", "loading...", "please enable javascript",
}

_RE_JUNK_TITLE = re.compile(r"javascript (is )?(disabled|required)|enable javascript|^sam(\.gov| acquisition)|^(sign in|log ?in|loading\.*|carregando\.*)$")
_RE_INNOVATION = re.compile(r"pesquisa|desenvolvimento|inovac|inovador|\bp&d|\bpd&i|\bpdi\b|tecnolog|startup|projeto|solucao inovadora|ciencia|cientific|prototip|acelerac|research|development|innovat|science|scientific|technolog")
_RE_CPSI = re.compile(r"\bcpsi\b|contrato publico de solucao inovadora|contratacao de (teste de )?solucao inovadora|teste de solucao inovadora|desafio bndes|lei complementar n.? ?182")
_RE_CALL_MARKER = re.compile(r"\bedital\b|\bchamada\b|chamamento|selecao|processo seletivo|\bcpsi\b|\bdesafio\b|\bcall for\b|programa de aceleracao|subvencao|\bbolsas?\b|\bgrant\b|\bgrants\b|\bfunding\b|\bproposal\b|\bsolicitation\b|\bfellowship\b|\baward\b|\bprize\b|\bcompetition\b|\bfoa\b|\bnofo\b|\btopic\b|\bhorizon\b|\bproof of concept\b|\bpostdoctoral\b|\bcollaborat\w*\b")
_RE_BUY = re.compile(r"\bpregao\b|\blicitacao\b|dispensa de licitacao|tomada de precos|concorrencia|registro de precos|\bsrp\b|aquisicao de|contratacao de empresa|ar condicionado|material de consumo|servicos? de (limpeza|vigilancia|manutencao)")
_RE_CREDIT = re.compile(r"internet banking|microcredito|credito rural|credito pessoal|emprestimo|financiamento|cartao|crediamigo|agroamigo|\bfne\b|conta corrente|seguros?\b|investimentos?\b|consorcio")

_RE_NAV_TITLE = re.compile(
    r"^(how to apply( to .*)?|latest news|news|funding|getting started|about( .*)?|manage your award|"
    r"information for .*|office of .*|esa business ambassadors|growth projects|"
    r"inicio \| .*|home|pesquisa de pr[eê]mios|como tomamos decisoes.*|solicite uma alteracao.*|"
    r"enviando sua proposta|financiamento para .*|international collaboration opportunities|"
    r"comunicado|[0-9]{8} comunicado|fomento( - .*)?|valores vigentes|categoria [a-z]|"
    r"stage [a-z] selection|technology drives exploration|"
    r"cop\s*30|produtos digitais.*|premios|premio capes de tese|"
    r"preparing your proposal|grants\.gov|research\.gov|search funding opportunities|"
    r"cise (computing|software|center-scale|human-centered|cyber).*|"
    r"directorate for .*|advanced research and technology division|"
    r"strategic petroleum reserve.*|increase american energy.*|science and innovation program offices|"
    r"energy (reliability|exports|infrastructure|innovation|program offices)|"
    r"leadership (&|and) organization|affordable energy.*|independent offices|staff offices|"
    r"priorities|nuclear (energy|security)|powering today.*|subscribe( to .*)?|the genesis mission|"
    r"learn more about news.*|bolsistas|lei catarinense.*|qualificacao mpsbr|inclusao digital|"
    r"sobre o cimatec connect|organizacoes e apoiadores.*|oportunidades para startups|inteligencia e conexao.*|"
    r"senai cimatec - senai cimatec|editais e chamadas dos programas da softex|javascript is disabled|sam\.gov|sam acquisition 360|solicitation)$"
)
_RE_DOC_TITLE = re.compile(
    r"declaracao de reconhecimento|relacao das inscricoes|programas de pos-graduacao que aderiram|"
    r"notice of (court orders|equal employment)|resultado (final|preliminar)|"
    r"selecionam pesquisa|^special guidelines|^diretrizes especiais para envio|"
    r"travel services|vehicle rental|aluguel de veiculos|"
    r"funding-support|modelo de projeto|formulario de |planilha de |ato n[ºo°.]*\s*[0-9]+/|plano de assistencia medica"
)
_RE_NEWS_TITLE = re.compile(
    r"^(energy department|doe|nasa|darpa|nsf|embrapii|finep|cnpq) (announces|launches|awards|anuncia|lanca|seleciona)|"
    r"^nasa (astronaut|space grant)|crew reflects|expands quest|answer questions from|"
    r"^time best inventions|^new nasa seed funding primes|revista inovacao fapema"
)
_RE_NEWS_URL = re.compile(
    r"darpa\.mil/research/programs/|/news(-release)?/|/articles?/|/learning-resources/|/latest-news|"
    r"/centers-and-facilities/|/noticias?/|/blogs?/|/honors/|/program-news|"
    r"sbir_sttr/(?:program-news|taba|program-resources|phase-i/?$)|new-nasa-seed-funding|/space-technology-mission-directorate/?$|"
    r"revista\.fapema\.br|observatorio2\.fapeal\.br/bolsas|leis\.alesc\.sc\.gov\.br|"
    r"mpsbr\.softex\.br|lis\.softex\.br|softex\.br/editais/\?e-page-|"
    r"cimatec-connect\.onrender\.com/(sobre|index|organizacoes|oportunidades)\.html|^https?://senaicimatec\.com\.br/?$|"
    r"/centrais-de-conteudo/(cop-30|produtos-digitais)|/assuntos/premios/?$|"
    r"nsf\.gov/(funding/(preparing-proposal|merit-review)|policies/pappg|funding/opportunities/oise/?$|cise(?:/|$)|awardsearch)|research\.gov|grants\.gov/?$|"
    r"public\.govdelivery\.com|/grants/subscribe/?$|energy\.gov/(?:$|#|\?|topics/|independent-offices|staff-offices|leadership-organization|energy-program-offices|science-and-innovation-program-offices|undersecretaryforscience/genesis-mission/genesis-mission#)"
)
_RE_BROKEN_URL = re.compile(r"topicdetails/\.json$")

CAMPUS_RULES = {
    "Aeroespacial": re.compile(r"\b(aeroespaci\w*|aeronautic\w*|espaciais?|satelites?|vants?|drones?|propulsao|avionica|radares?|evtol|lancadores?|foguetes?|orbitas?|aerospace|hipersonic\w*|forca aerea|dcta|ieav|cta|iae|sensoriamento remoto)\b"),
    "Sertão": re.compile(r"\b(agricultura|agropecuari\w*|agronegocio|agroindustri\w*|agrotech|agro 4\.0|pecuaria|irrigacao|semiarido|caatinga|bioeconomia|recursos hidricos|hidrogenio verde|energia solar|energia eolica|biomassa|bacia do sao francisco|residuos solidos|convivencia com o semiarido)\b"),
    "Mar": re.compile(r"\b(maritim\w*|naval|navais|oceanic\w*|subaquatic\w*|offshore|submarin\w*|oceanos?|economia azul|portuari\w*|navios?|rov|auv)\b"),
    "Digital": re.compile(r"\b(inteligencia artificial|ciberseguranca|iot|internet das coisas|software|ciencia de dados|inteligencia de dados|analise de dados|computacao|cidades inteligentes|hpc|supercomputacao|hardware|machine learning|aprendizado de maquina|quantic\w*|blockchain|chatbot)\b"),
    "Sede e Park": re.compile(r"\b(manufatura|industria 4\.0|nanotecnologia|materiais avancados|novos materiais|petroquimica|automotiv\w*|eletromobilidade|processos industriais|embrapii|quimica verde)\b"),
    "Startups": re.compile(r"\b(startups?|spin-?off|incubac\w*|acelerac\w*|venture capital|capital semente|seed|mpe|mpos?|microempresa\w*|pequenas? empresas?|inovacao aberta|open innovation|catalisa|pipe|centelha|sinapse|pitch|angel|investidor-?anjo|tracionamento|deeptech|scale-?up)\b"),
    "Universidade": re.compile(r"\b(universidade|ensino superior|graduac\w*|mestrado|doutorado|pos-?doutor\w*|postdoc\w*|mba|mbi|especializac\w*|catedra|endowed chair|iniciacao cientifica|iniciacao tecnologica|pibic|pibiti|bolsa de pesquisa|research fellowship|beca de investigacion|cursos? de linguas|cursos? de idiomas|language course|mobilidade academica|academic mobility)\b"),
}
_CAMPUS_CS_DIGITAL = re.compile(r"\b(IA|AI)\b")

_URL_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid",
    "gclid", "mc_cid", "mc_eid", "_ga", "jsessionid", "redirect",
    "_com_liferay_asset_publisher_web_portlet_assetpublisherportlet_instance_l4rfxmc5nhcw_redirect",
}


def _visible_text_head(html_text: str, n: int = 4000) -> str:
    x = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html_text)
    x = re.sub(r"(?s)<!--.*?-->", " ", x)
    x = re.sub(r"<[^>]+>", " ", x)
    x = x.replace("&nbsp;", " ")
    x = re.sub(r"\s+", " ", x).strip()
    return x[:n]


def _html_title(html_text: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html_text)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def classify_acquisition(html_text: str | None = None, http_status: int | None = 200, error: str | None = None) -> dict[str, Any]:
    def mk(kind: str, reason: str) -> dict[str, Any]:
        return {"kind": kind, "ok": kind == "conteudo", "reason": reason}

    err = normalize_text(error or "")
    if err:
        if re.search(r"ssl|tls|certificate|certificado|cert_|handshake", err):
            return mk("tls_error", str(error))
        return mk("network_error", str(error))

    if http_status is not None and int(http_status) >= 400:
        kind = "blocked" if int(http_status) in {401, 403, 429} else "http_error"
        return mk(kind, f"HTTP {int(http_status)}")

    txt = html_text or ""
    if not txt.strip():
        return mk("empty", "corpo vazio")

    title = normalize_text(_html_title(txt))
    head_txt = normalize_text(_visible_text_head(txt, 1500))
    both = f"{title} {head_txt}"

    if re.search(r"sua conexao nao e particular|your connection is not private|privacy error|err_cert_|net::err|nao e possivel fazer uma conexao segura|certificate (?:has )?expired|certificado .* expirou", both):
        return mk("browser_interstitial", "intersticial de segurança/certificado do navegador")
    if re.search(r"attention required|just a moment|checking your browser|verificando seu navegador|access denied|acesso negado|request blocked|you have been blocked|forbidden", title) or re.search(
        r"checking your browser before accessing|ray id:|cf-challenge|enable javascript and cookies to continue", both
    ):
        return mk("blocked", "página de bloqueio/WAF")
    if re.search(r"captcha|recaptcha|hcaptcha|nao sou um robo|i am not a robot", both) and len(head_txt) < 1200:
        return mk("captcha", "desafio CAPTCHA")
    if re.search(r"em manutencao|site em manutencao|under maintenance|temporarily unavailable|servico indisponivel|service unavailable", f"{title} {head_txt[:400]}"):
        return mk("maintenance", "manutenção/indisponibilidade")
    if re.search(r"type=[\"']password[\"']", txt, re.IGNORECASE) and len(head_txt) < 800 and re.search(
        r"login|entrar|acesso restrito|sign in|faca login|autenticacao", both
    ):
        return mk("login", "página de login")
    if re.search(r"<div[^>]+id=[\"'](root|app|__next)[\"'][^>]*>\s*</div>", txt, re.IGNORECASE) and len(head_txt) < 120:
        return mk("spa_shell", "SPA sem conteúdo renderizado: requer render ou API")
    if len(head_txt) < 40:
        return mk("empty", "sem texto visível")
    return mk("conteudo", "ok")


def make_source_diagnostics(
    state: str,
    n_candidatos: int = 0,
    n_aceitos: int = 0,
    n_rejeitados: int = 0,
    motivos_rejeicao: list[str] | None = None,
    http_status: int | None = None,
    url_final: str | None = None,
    redirecionamentos: int = 0,
    latencia_s: float | None = None,
    mensagem: str | None = None,
    truncado: bool = False,
    paginas: int = 0,
    **extras: Any,
) -> dict[str, Any]:
    return {
        "state": state if state in SOURCE_RESULT_STATES else "erro_parser",
        "n_candidatos": int(n_candidatos),
        "n_aceitos": int(n_aceitos),
        "n_rejeitados": int(n_rejeitados),
        "motivos_rejeicao": dict(Counter(motivos_rejeicao or [])),
        "http_status": http_status,
        "url_final": url_final,
        "redirecionamentos": int(redirecionamentos),
        "latencia_s": latencia_s,
        "mensagem": mensagem,
        "truncado": bool(truncado),
        "paginas": int(paginas),
        **extras,
    }


def acquisition_to_state(kind: str) -> str:
    return {
        "tls_error": "erro_tls",
        "browser_interstitial": "erro_tls",
        "network_error": "erro_rede",
        "http_error": "erro_rede",
        "blocked": "bloqueio",
        "captcha": "bloqueio",
        "login": "bloqueio",
        "maintenance": "erro_rede",
        "spa_shell": "erro_parser",
        "empty": "erro_parser",
    }.get(kind, "sucesso")


def classify_scope_type(titulo: str = "", descricao: str = "", url: str = "", fonte_oficial: str = "") -> str:
    t = normalize_text(titulo)
    d = normalize_text(str(descricao or "")[:800])
    u = str(url or "").lower()
    td = f"{t} {d}"

    if len(re.sub(r"[^a-z0-9]", "", t)) < 4:
        return "sintetico"
    if t in SYNTHETIC_TITLES:
        return "sintetico"
    if t in _INTERSTITIAL_TITLES or "sua conexao nao e particular" in t or "privacy error" in t or _RE_JUNK_TITLE.search(t):
        return "intersticial"
    if u and _NAV_HOSTS.search(u) and "worldlabs" not in u:
        return "navegacao"
    if t in _NAV_TITLES:
        return "navegacao"
    if re.search(r"mapa do site|^busca\b|acessibilidade|internet banking|politica de privacidade", t):
        return "navegacao"

    is_cpsi = bool(_RE_CPSI.search(td))
    if re.search(r"concurso publico|provimento de cargo|cargo efetivo|concurso de cargo", t) and not is_cpsi:
        return "concurso_cargo"
    if is_cpsi:
        return "cpsi"
    has_innov = bool(_RE_INNOVATION.search(td))
    if re.search(r"consultor(?:ia)?\b.*pessoa fisica|pessoa fisica.*consultor|consultoria tecnica|contratacao de consultor", td):
        return "consultoria"
    if re.search(r"expositor|pavilhao|participacao em evento|congresso internacional|international astronautical", td):
        return "evento"
    if _RE_BUY.search(t) and not re.search(r"pesquisa e desenvolvimento|\bp&d|solucao inovadora|chamada publica de pesquisa", td):
        return "compra_comum"
    if re.search(r"aceleracao|acelera ", td) and "startup" in td and _RE_CALL_MARKER.search(td):
        return "aceleracao"
    if re.search(r"\bbolsas?\b", t):
        return "bolsa"
    if _RE_CREDIT.search(td) and not has_innov:
        return "credito_generico"
    if _RE_CALL_MARKER.search(td) and has_innov:
        return "fomento"
    if _RE_CALL_MARKER.search(t):
        return "indeterminado"
    if t and not _RE_CALL_MARKER.search(td):
        return "institucional"
    return "indeterminado"


def validate_opportunity(
    titulo: str = "",
    descricao: str = "",
    url: str = "",
    fonte_oficial: str = "",
    evidencia_chamada: bool = False,
    tipo_escopo: str | None = None,
    id_registro: str = "",
    now: datetime | None = None,
) -> dict[str, str]:
    tipo = tipo_escopo if tipo_escopo else classify_scope_type(titulo, descricao, url, fonte_oficial)
    if str(id_registro or "").startswith("anpshell_"):
        tipo = "sintetico"
    decisao = SCOPE_DECISION.get(tipo, "revisar")
    estado = {"validar": "validado", "revisar": "a_verificar", "rejeitar": "rejeitado", "quarentena": "quarentena"}.get(decisao, "a_verificar")
    motivo = f"tipo={tipo}"
    if estado == "validado" and not evidencia_chamada:
        estado = "a_verificar"
        motivo = f"tipo={tipo};sem_evidencia_estruturada_de_chamada"
    if estado == "validado" and not str(titulo or "").strip():
        estado = "a_verificar"
        motivo = "sem_titulo"
    if estado == "validado" and not str(url or "").strip():
        estado = "a_verificar"
        motivo = f"tipo={tipo};sem_fonte_verificavel"
    ts = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "validacao_status": estado,
        "validacao_motivo": motivo,
        "validacao_evidencia": f"{titulo or ''} | {url or ''}"[:400],
        "validacao_versao": VALIDATOR_VERSION,
        "validacao_em": ts,
        "tipo_escopo": tipo,
    }


def is_junk_title(titulo: Any) -> bool:
    t = normalize_text(titulo or "")
    return (t in _INTERSTITIAL_TITLES) or bool(_RE_JUNK_TITLE.search(t))


def is_not_a_call_row(row: dict[str, Any]) -> bool:
    t = normalize_text(row.get("titulo") or "")
    u = str(row.get("link_detalhe") or row.get("link_origem") or "").strip().lower()
    return bool(
        _RE_NAV_TITLE.search(t)
        or _RE_DOC_TITLE.search(t)
        or _RE_NEWS_TITLE.search(t)
        or _RE_NEWS_URL.search(u)
        or _RE_BROKEN_URL.search(u)
    )


def dedup_same_call(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) < 2:
        return rows
    indexed = sorted(
        enumerate(rows),
        key=lambda pair: str(pair[1].get("data_hora_coleta") or ""),
        reverse=True,
    )
    url_counts: Counter[tuple[str, str]] = Counter()
    row_urls: dict[int, tuple[str, str, bool]] = {}
    for idx, row in indexed:
        ent = str(row.get("entidade") or "").strip().lower()
        raw_u = str(row.get("link_detalhe") or "").strip().lower()
        u = re.sub(r"^https?://(?:www\.)?", "", raw_u).rstrip("/")
        specific = bool(u) and ("?" not in u) and ("#" not in u)
        row_urls[idx] = (ent, u, specific)
        if specific:
            url_counts[(ent, u)] += 1

    seen_titles: set[tuple[str, str]] = set()
    seen_urls: set[tuple[str, str]] = set()
    keep_flags: dict[int, bool] = {}

    for idx, row in indexed:
        ent = str(row.get("entidade") or "").strip().lower()
        tt = normalize_text(row.get("titulo") or "")
        tt = re.sub(r"^opportunity listing - ", "", tt)
        tit = re.sub(r"[^a-z0-9]", "", tt)
        drop = False
        if tit:
            t_key = (ent, tit)
            if t_key in seen_titles:
                drop = True
            seen_titles.add(t_key)
        e_u, u_norm, specific = row_urls[idx]
        if specific and url_counts[(e_u, u_norm)] <= 3:
            u_key = (e_u, u_norm)
            if u_key in seen_urls:
                drop = True
            seen_urls.add(u_key)
        keep_flags[idx] = not drop

    return [row for idx, row in enumerate(rows) if keep_flags.get(idx, True)]


def filter_validated(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = []
    for r in rows:
        vs = r.get("validacao_status")
        if vs is not None and vs != "" and vs != "validado":
            continue
        if is_junk_title(r.get("titulo")):
            continue
        if is_not_a_call_row(r):
            continue
        kept.append(r)
    return dedup_same_call(kept)


def infer_campus_candidates(titulo: str = "", descricao: str = "", area_tematica: str = "", palavras_chave: str = "") -> list[dict[str, str]]:
    orig = " ".join(str(x or "") for x in (titulo, descricao, area_tematica, palavras_chave))
    norm = normalize_text(orig)
    out: list[dict[str, str]] = []
    for cp, pat in CAMPUS_RULES.items():
        matches = list(dict.fromkeys(pat.findall(norm)))
        if cp == "Digital":
            cs_m = _CAMPUS_CS_DIGITAL.findall(orig)
            matches = list(dict.fromkeys(matches + cs_m))
        if matches:
            out.append({"campus": cp, "evidencias": "; ".join(matches)})
    return out


def canonical_url(url: str | None) -> str | None:
    u = str(url or "").strip()
    if not u:
        return None
    u = re.sub(r"#.*$", "", u)
    parts = urlsplit(u)
    scheme = "https" if parts.scheme.lower() in {"http", "https"} else parts.scheme.lower()
    netloc = re.sub(r"^www\.", "", parts.netloc.lower())
    path = parts.path.rstrip("/")
    base = urlunsplit((scheme, netloc, path, "", ""))
    if not parts.query:
        return base
    q_items = []
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        kl = k.lower()
        if kl in _URL_TRACKING_PARAMS or kl.endswith("redirect") or re.match(r"^(p_p_|_?p_r_p_(?!assetentryid))", kl):
            continue
        q_items.append((k, v))
    if not q_items:
        return base
    q_items.sort(key=lambda kv: (kv[0], kv[1]))
    return f"{base}?{urlencode(q_items)}"


def stable_opportunity_id(source_id: str, call_id: str | None = None, url: str | None = None, title: str | None = None) -> str:
    src = str(source_id or "").strip()
    if call_id and str(call_id).strip():
        key = f"call {normalize_text(call_id)}"
    else:
        cu = canonical_url(url)
        if cu:
            key = f"url {cu}"
        else:
            key = f"title {normalize_text(title)}"
    digest_hex = hashlib.blake2b(f"{src}||{key}".encode("utf-8"), digest_size=8).hexdigest()
    safe_src = re.sub(r"[^a-zA-Z0-9_]+", "_", src).strip("_").lower()
    return f"{safe_src}_{digest_hex}"


def extract_call_id(title: str | None) -> str | None:
    t = str(title or "").replace("\u00a0", " ")
    m = re.search(r"(?i)(cpsi|edital|chamada|preg[aã]o)[^0-9]{0,40}?([A-Za-z]*-?[A-Za-z]*[0-9]+)\s*/\s*(20[0-9]{2})", t)
    if not m:
        return None
    kind = normalize_text(m.group(1)).upper()
    return f"{kind}:{m.group(2).upper()}/{m.group(3)}"


def make_provenance(**field_sources: str) -> str:
    return json.dumps({k: v for k, v in field_sources.items() if v}, ensure_ascii=False)
