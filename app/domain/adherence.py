"""Motor de aderência por núcleo, score institucional CIMATEC e recomendações."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from app.domain.text_search import normalize_text, safe_split

CIMATEC_INSTITUTIONAL_KEYWORDS = (
    "inteligencia artificial", "ciencia de dados", "computacao quantica",
    "comunicacao quantica", "ciberseguranca", "supercomputacao",
    "industria 4.0", "manufatura avancada", "manufatura aditiva",
    "robotica", "automacao industrial", "hidrogenio verde",
    "descarbonizacao", "economia circular", "economia azul",
    "energias renovaveis", "veiculos eletricos", "bioeconomia",
    "aeroespacial", "offshore", "subsea", "semiarido",
    "modelagem computacional", "pesquisa aplicada", "desenvolvimento tecnologico",
    "transferencia de tecnologia", "subvencao economica", "trl",
    "catedra", "bolsa de pesquisa", "iniciacao cientifica",
    "iniciacao tecnologica", "pibic", "pibiti", "graduacao",
    "mestrado", "doutorado", "pos-doutorado", "postdoctoral",
    "mba", "especializacao", "curso de idiomas", "cursos de linguas",
    "language course", "mobilidade academica", "cooperacao internacional",
    "research grant", "beca de investigacion", "startup",
)

CIMATEC_INSTITUTIONAL_AREAS = (
    "Inteligência Artificial e Ciência de Dados",
    "Tecnologias Quânticas e Supercomputação",
    "Manufatura Avançada, Robótica e Indústria 4.0",
    "Energias Renováveis, Hidrogênio Verde e Descarbonização",
    "Economia Azul, Naval e Offshore",
    "Aeroespacial e Defesa",
    "Bioeconomia, Agro e Semiárido",
    "Ensino Superior, Bolsas, Cátedras e Pós-Graduação",
    "Startups e Inovação Aberta",
)

ADHERENCE_LEVEL_CUTS = {"media": 30, "alta": 55, "muito_alta": 75}
NUCLEUS_CAMPUS_MAP = {
    "naval": "Mar",
    "sertao": "Sertão",
    "aero": "Aeroespacial",
    "digital": "Digital",
    "park": "Sede e Park",
    "startups": "Startups",
}
CAMPUS_MIN_LEVEL = {"Média", "Alta", "Muito alta"}

ADHERENCE_HEURISTIC_PATTERN = re.compile(
    r"^(Oportunidade com menção isolada|Oportunidade com forte aderência direta|"
    r"Oportunidade relevante|Oportunidade tangencial|Oportunidade sem conexão|"
    r"Forte aderência direta|Oportunidade com aderência|Oportunidade com potencial)"
)


@lru_cache(maxsize=512)
def _compile_kw_pair(kw: str) -> tuple[str, re.Pattern[str]]:
    norm = normalize_text(kw)
    if not norm:
        return "", re.compile(r"(?!)")
    return norm, re.compile(rf"(?<![a-z0-9]){re.escape(norm)}")


def _compile_kw(kw: str) -> re.Pattern[str]:
    return _compile_kw_pair(kw)[1]


def adherence_kw_matches(kws: tuple[str, ...] | list[str], norm_text: str) -> list[str]:
    out: list[str] = []
    for k in kws:
        norm, pat = _compile_kw_pair(k)
        if norm and norm in norm_text and pat.search(norm_text):
            out.append(k)
    return out


def adherence_kw_hits(kws: tuple[str, ...] | list[str], norm_text: str) -> int:
    return len(adherence_kw_matches(kws, norm_text))


def adherence_level_from_score(score: int | float) -> str:
    if score >= ADHERENCE_LEVEL_CUTS["muito_alta"]:
        return "Muito alta"
    if score >= ADHERENCE_LEVEL_CUTS["alta"]:
        return "Alta"
    if score >= ADHERENCE_LEVEL_CUTS["media"]:
        return "Média"
    return "Baixa"


def adherence_score_from_kws(
    groups: list[tuple[str, ...] | list[str]],
    norm_text: str,
    titulo: str = "",
    combo: bool = False,
    title_norm: str | None = None,
) -> dict[str, Any]:
    per_group = [adherence_kw_matches(g, norm_text) for g in groups]
    raw_terms = [t for m in per_group for t in m]
    terms: list[str] = []
    for t in sorted(raw_terms, key=len):
        if not any(t.startswith(kept) for kept in terms):
            terms.append(t)
    n_terms = len(terms)
    n_groups = sum(1 for m in per_group if m)
    tnorm = title_norm if title_norm is not None else normalize_text(titulo)
    in_title = False
    if terms and tnorm:
        for t in terms:
            tn, tp = _compile_kw_pair(t)
            if tn and tn in tnorm and tp.search(tnorm):
                in_title = True
                break
    score = (
        15 * min(n_terms, 4)
        + 15 * min(max(n_groups - 1, 0), 2)
        + (20 if in_title else 0)
        + (10 if combo and n_groups >= 2 else 0)
    )
    score = min(100, score)
    return {
        "score": score,
        "nivel": adherence_level_from_score(score),
        "termos": terms,
        "n_terms": n_terms,
        "n_groups": n_groups,
        "in_title": in_title,
    }


NUCLEUS_SPECS: dict[str, dict[str, Any]] = {
    "naval": {
        "ideia_col": "ideia_projeto_consorcio",
        "groups": [
            ("ROV/AUV/USV", ("rov", "auv", "usv", "submarino", "subaquatic", "veiculo autonomo", "subsea", "robotica submarina", "drone maritimo")),
            ("Engenharia Naval e Oceânica", ("naval", "oceanic", "oceanograf", "embarcac", "embarcação", "casco", "estabilidade naval", "hidrodinamica", "maritim", "propulsao")),
            ("Energia Marítima & Offshore", ("offshore", "petroleo", "gas", "eolica offshore", "wind offshore", "ondas", "mares", "descarbonizacao", "hidrogenio verde", "riser", "fpso")),
            ("Portos & Logística Marítima", ("porto", "portuar", "dragagem", "calado", "terminal maritim", "logistica maritim")),
            ("Inteligência Artificial Marítima", ("inteligencia artificial", "visao computacional", "gemeo digital", "digital twin", "navegacao autonoma", "manutencao preditiva")),
            ("Defesa & Marinha do Brasil", ("marinha", "amazonia azul", "defesa maritima", "sisgaaz", "prosub", "vigilancia maritim", "dupla finalidade", "dual-use")),
            ("Infraestrutura de Ensaio", ("tanque de provas", "bacia de ondas", "tunel de cavitacao", "ensaio", "laboratorio de qualificacao", "bancada de testes")),
        ],
        "combo": lambda h: bool(h[0] and h[2]),
        "msgs": {
            "Muito alta": ("Oportunidade com forte aderência direta ao Núcleo Naval & Offshore nas áreas: {areas}.", "Projeto: Desenvolver solução avançada em {area1}. Consórcio Recomendado: Núcleo Naval CIMATEC + Petrobras/Shell + Unidade EMBRAPII + Marinha do Brasil."),
            "Alta": ("Oportunidade relevante conectando-se a temas estratégicos navais: {areas}.", "Projeto: Aplicação tecnológica em {area1}. Consórcio Recomendado: ICT parceira + Empresa do setor Marítimo/Offshore + SENAI CIMATEC."),
            "Média": ("Oportunidade tangencial com interface potencial na área de {area1}.", None),
            "Baixa_hit": ("Oportunidade com menção isolada a {area1} ({terms}), insuficiente para aderência ao núcleo.", None),
            "Baixa_none": ("Oportunidade sem conexão direta identificada com o ecossistema de PD&I Naval e Offshore.", None),
        },
    },
    "sertao": {
        "ideia_col": "ideia_projeto_sertao",
        "groups": [
            ("Agricultura de Precisão & Agrotech", ("agricultur", "agronegoc", "agrotech", "lavoura", "safra", "colheita", "solo", "semeadura", "cultivo", "precisao agricola", "fazenda")),
            ("Recursos Hídricos & Irrigação", ("hidric", "agua", "irrigacao", "irrigad", "dessalinizacao", "poco", "bacia hidrografica", "seca", "semiarido", "semi-arido", "escassez hidrica")),
            ("Energias Renováveis no Semiárido", ("solar", "fotovoltaic", "eolica", "renovavel", "hidrogenio verde", "h2v", "biomassa", "geracao distribuida", "transicao energetica")),
            ("Bioeconomia da Caatinga", ("caatinga", "bioeconomia", "biotecnologia agricola", "biofertilizante", "biopesticida", "flora nativa", "semente crioula")),
            ("Pecuária Conectada", ("pecuaria", "caprino", "ovino", "gado", "rebanho", "sanidade animal", "pastagem", "zootecnia", "leite")),
            ("Agroindústria & Cadeias Regionais", ("agroindustria", "processamento de alimentos", "cadeia produtiva", "beneficiamento de frutas", "cooperativa agricola", "agrifood")),
        ],
        "combo": lambda h: bool((h[0] and h[1]) or (h[1] and h[2])),
        "msgs": {
            "Muito alta": ("Forte aderência direta às prioridades do CIMATEC Sertão nas áreas: {areas}.", "Projeto: Solução tecnológica integrada em {area1}. Consórcio Recomendado: CIMATEC Sertão + EMBRAPA / CODEVASF + Produtores Locais / Empresas do Semiárido + Unidade EMBRAPII."),
            "Alta": ("Oportunidade relevante alinhada aos eixos temáticos do Sertão: {areas}.", "Projeto: Desenvolvimento aplicado em {area1}. Consórcio Recomendado: CIMATEC Sertão + Cooperativa Agrícola / Empresa Regional + Agência de Fomento."),
            "Média": ("Oportunidade com aderência tangencial em {area1}.", None),
            "Baixa_hit": ("Oportunidade com menção isolada a {area1} ({terms}), insuficiente para aderência ao núcleo.", None),
            "Baixa_none": ("Oportunidade sem conexão direta identificada com as áreas focais do CIMATEC Sertão.", None),
        },
    },
    "aero": {
        "ideia_col": "ideia_projeto_aero",
        "groups": [
            ("VANTs & Drones", ("vant", "drone", "rpas", "aeronave nao tripulada", "uav", "voo autonomo", "enxame de drones")),
            ("Satélites & Espaço", ("satelite", "cubesat", "nanossatelite", "espacial", "carga util", "payload", "orbita", "astronom", "astrofisic", "alcantara", "inpe", "aeb")),
            ("Propulsão Aeroespacial", ("propulsao", "foguete", "lancador", "motor aeronautico", "combustao", "empuxo")),
            ("Aviônica & Radares", ("avionica", "radar", "sensor embarcado", "telemetria", "navegacao aerea", "guerra eletronica", "optronica")),
            ("eVTOL & Aviação Avançada", ("evtol", "mobilidade aerea", "aeroespacial", "aeronautic", "aeronave", "aviao", "helicoptero", "asa fixa", "rotativo")),
            ("Materiais Aeronáuticos", ("compostos aeronauticos", "fibra de carbono", "aeroestrutura", "aerodinamica", "fuselagem", "ensaio em voo")),
            ("Defesa & Forças Armadas", ("defesa", "forca aerea", "fab", "dcta", "militar", "forcas armadas", "soberania aeroespacial", "dual-use")),
        ],
        "combo": lambda h: bool((h[0] and h[6]) or (h[1] and h[2])),
        "msgs": {
            "Muito alta": ("Forte aderência direta às competências do CIMATEC Aeroespacial nas áreas: {areas}.", "Projeto: Solução de ponta em {area1}. Consórcio Recomendado: CIMATEC Aeroespacial + Indústria Aeroespacial/Defesa + Força Aérea (FAB/DCTA) + Unidade EMBRAPII."),
            "Alta": ("Oportunidade relevante alinhada a temas aeroespaciais: {areas}.", "Projeto: Desenvolvimento de tecnologia aplicada em {area1}. Consórcio Recomendado: CIMATEC Aeroespacial + Empresa de Base Tecnológica + Agência Espacial/Setorial."),
            "Média": ("Oportunidade com potencial aderência em {area1}.", None),
            "Baixa_hit": ("Oportunidade com menção isolada a {area1} ({terms}), insuficiente para aderência ao núcleo.", None),
            "Baixa_none": ("Oportunidade sem conexão direta identificada com o setor Aeroespacial e de Defesa.", None),
        },
    },
    "digital": {
        "ideia_col": "ideia_projeto_digital",
        "groups": [
            ("Inteligência Artificial & ML", ("inteligencia artificial", "machine learning", "deep learning", "aprendizado de maquina", "redes neurais", "visao computacional", "processamento de linguagem natural", "llm", "ia generativa")),
            ("Cibersegurança & Defesa Cibernética", ("ciberseguranca", "cyber", "seguranca da informacao", "criptografia", "defesa cibernetica", "vulnerabilidade", "malware", "lgpd", "privacidade de dados")),
            ("HPC & Supercomputação", ("supercomput", "hpc", "alto desempenho", "cluster", "gpu", "processamento paralelo", "computacao em nuvem", "cloud computing", "ogbon")),
            ("Tecnologias Quânticas", ("quantica", "quantum", "pos-quantica", "algoritmo quantico", "computacao quantica")),
            ("IoT & Conectividade 5G/6G", ("iot", "internet das coisas", "sensores inteligentes", "5g", "6g", "conectividade avancada", "telemetria digital")),
            ("Software & Gêmeos Digitais", ("software", "banco de dados", "big data", "analytics", "gemeo digital", "digital twin", "plataforma digital", "transformacao digital", "ti", "tic")),
        ],
        "combo": lambda h: bool((h[0] and h[2]) or (h[0] and h[1])),
        "msgs": {
            "Muito alta": ("Forte aderência direta ao ecossistema do CIMATEC Digital nas áreas: {areas}.", "Projeto: Plataforma avançada de {area1}. Consórcio Recomendado: CIMATEC Digital (Supercomputador Ogbon) + Empresa de Tecnologia / Telecom + Unidade EMBRAPII."),
            "Alta": ("Oportunidade relevante alinhada aos eixos de TIC e inovação digital: {areas}.", "Projeto: Solução tecnológica em {area1}. Consórcio Recomendado: CIMATEC Digital + Startup / Empresa Usuária + Fomento à Inovação Tecnológica."),
            "Média": ("Oportunidade com aderência digital pontual em {area1}.", None),
            "Baixa_hit": ("Oportunidade com menção isolada a {area1} ({terms}), insuficiente para aderência ao núcleo.", None),
            "Baixa_none": ("Oportunidade sem conexão direta identificada com temas de TIC e tecnologia digital.", None),
        },
    },
    "park": {
        "ideia_col": "ideia_projeto_park",
        "groups": [
            ("Manufatura Avançada & Robótica", ("manufatura", "robotica", "automacao industrial", "usinagem", "conformacao", "fabrica inteligente", "industria 4.0", "mecatronica", "soldagem")),
            ("Materiais Avançados & Nanotecnologia", ("nanomateriais", "polimeros", "compositos", "grafeno", "metalurgia", "ligas metalicas", "materiais avancados", "caracterizacao de materiais")),
            ("Eletromobilidade & Automotivo", ("automotivo", "veiculo eletrico", "eletromobilidade", "bateria", "powertrain", "combustao", "celula de combustivel", "veicular")),
            ("Química Verde & Biocombustíveis", ("quimica verde", "petroquimica", "biocombustivel", "catalisador", "biorrefinaria", "etanol", "biodiesel", "quimica fina")),
            ("Saúde 4.0 & Dispositivos Médicos", ("dispositivo medico", "equipamentos medicos", "farmaceutic", "saude 4.0", "protese", "biomedic", "ensaio clinico")),
            ("Mineração & Siderurgia Sustentável", ("mineracao", "rejeitos", "siderurgia", "metalurgic", "aco verde", "beneficiamento mineral")),
            ("Eficiência Energética Industrial", ("descarbonizacao industrial", "eficiencia energetica", "transicao industrial", "captura de carbono", "ccus", "calor residual")),
        ],
        "combo": lambda h: bool((h[0] and h[1]) or (h[2] and h[1])),
        "msgs": {
            "Muito alta": ("Forte aderência direta à infraestrutura de ponta do CIMATEC Park & Sede nas áreas: {areas}.", "Projeto: Planta piloto ou protótipo industrial em {area1}. Consórcio Recomendado: CIMATEC Park + Indústria Âncora do Polo + EMBRAPII + Finep/BNDES."),
            "Alta": ("Oportunidade relevante alinhada à matriz industrial e laboratórios do Park: {areas}.", "Projeto: Desenvolvimento de processo/produto em {area1}. Consórcio Recomendado: CIMATEC Park + Empresa Parceira + Linha de Fomento Industrial."),
            "Média": ("Oportunidade com potencial sinergia em {area1}.", None),
            "Baixa_hit": ("Oportunidade com menção isolada a {area1} ({terms}), insuficiente para aderência ao núcleo.", None),
            "Baixa_none": ("Oportunidade sem conexão direta identificada com as linhas industriais do CIMATEC Park & Sede.", None),
        },
    },
    "startups": {
        "ideia_col": "ideia_projeto_startups",
        "groups": [
            ("Startups de Base Tecnológica & Deep Techs", ("deeptech", "deep tech", "base tecnologica", "spin-off", "spinoff", "patente", "hardtech", "transferencia de tecnologia", "propriedade intelectual")),
            ("Aceleração, Incubação & Escalonamento", ("startup", "startups", "aceleracao", "incubacao", "incubadora", "aceleradora", "scale-up", "scaleup", "tracionamento", "mentoria", "pitch", "demoday", "demo day")),
            ("Inovação Aberta & Desafios Corporativos", ("inovacao aberta", "open innovation", "desafio corporativo", "corporate venture", "cvc", "matchmaking", "co-criacao", "desafios de inovacao")),
            ("Venture Capital & Investimento Anjo", ("venture capital", "capital semente", "seed", "investimento anjo", "investidor anjo", "equity", "rodada de investimento", "fundo de investimento", "anjo")),
            ("MPEs Inovadoras & Spin-offs", ("mpe", "mpe inovadora", "microempresa", "pequeno porte", "pequena empresa", "catalisa", "pipe", "centelha", "sinapse", "tecnova", "sebrae", "finep startup")),
            ("Prototipagem Ágil & Validação de Mercado (PoC/MVP)", ("mvp", "prototipagem", "living lab", "sandbox", "poc", "prova de conceito", "validacao de mercado", "ambiente de teste")),
            ("Internacionalização de Startups", ("internacionalizacao", "soft landing", "missao internacional", "expansao global", "mercado global")),
        ],
        "combo": lambda h: bool((h[1] and (h[4] or h[2])) or (h[0] and h[1])),
        "msgs": {
            "Muito alta": ("Forte aderência direta a programas de aceleração, venture e apoio a Startups/MPEs nas áreas: {areas}.", "Projeto: Programa de aceleração tecnológica ou PoC em {area1}. Consórcio Recomendado: Startup Inovadora + SENAI CIMATEC + Grande Empresa Parceira + Fomento Sebrae/Finep."),
            "Alta": ("Oportunidade relevante para o ecossistema de Startups e empresas emergentes: {areas}.", "Projeto: Desenvolvimento de MVP/solução inovadora em {area1}. Consórcio Recomendado: Startup de Base Tecnológica + SENAI CIMATEC + Linha de Subvenção."),
            "Média": ("Oportunidade com potencial sinergia para Startups em {area1}.", None),
            "Baixa_hit": ("Oportunidade com menção isolada a {area1} ({terms}), insuficiente para aderência ao núcleo.", None),
            "Baixa_none": ("Oportunidade sem conexão direta identificada com fomento a Startups ou inovação aberta.", None),
        },
    },
}


def evaluate_nucleus_heuristic(
    nucleus: str,
    titulo: str = "",
    descricao: str = "",
    *,
    norm_text: str | None = None,
    title_norm: str | None = None,
) -> dict[str, Any]:
    spec = NUCLEUS_SPECS[nucleus]
    nt = norm_text if norm_text is not None else normalize_text(f"{titulo or ''} {descricao or ''}")
    groups_meta = spec["groups"]
    kw_lists = [g[1] for g in groups_meta]
    hits = [adherence_kw_hits(g[1], nt) for g in groups_meta]
    found_areas = [groups_meta[idx][0] for idx, cnt in enumerate(hits) if cnt > 0]
    adh = adherence_score_from_kws(kw_lists, nt, titulo=titulo, combo=spec["combo"](hits), title_norm=title_norm)
    nivel = adh["nivel"]
    msgs = spec["msgs"]
    area1 = found_areas[0] if found_areas else ""
    areas_txt = ", ".join(found_areas)
    terms_txt = ", ".join(adh["termos"])

    if nivel in {"Muito alta", "Alta", "Média"}:
        just_tpl, idea_tpl = msgs[nivel]
    elif found_areas:
        just_tpl, idea_tpl = msgs["Baixa_hit"]
    else:
        just_tpl, idea_tpl = msgs["Baixa_none"]

    return {
        f"aderencia_{nucleus}_nivel": nivel,
        f"aderencia_{nucleus}_score": adh["score"],
        f"aderencia_{nucleus}_justificativa": just_tpl.format(areas=areas_txt, area1=area1, terms=terms_txt),
        spec["ideia_col"]: idea_tpl.format(areas=areas_txt, area1=area1, terms=terms_txt) if idea_tpl else None,
    }


def ensure_nucleus_levels(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for r in rows:
        tit = str(r.get("titulo") or "")
        desc = str(r.get("descricao_resumida") or "")
        title_norm: str | None = None
        body_norm: str | None = None
        for nuc, spec in NUCLEUS_SPECS.items():
            lv_k = f"aderencia_{nuc}_nivel"
            js_k = f"aderencia_{nuc}_justificativa"
            sc_k = f"aderencia_{nuc}_score"
            id_k = spec["ideia_col"]
            lv_val = str(r.get(lv_k) or "").strip()
            js_val = str(r.get(js_k) or "")
            if (not lv_val) or ADHERENCE_HEURISTIC_PATTERN.search(js_val):
                if title_norm is None:
                    title_norm = normalize_text(tit)
                    desc_norm = normalize_text(desc)
                    body_norm = f"{title_norm} {desc_norm}".strip()
                res = evaluate_nucleus_heuristic(nuc, tit, desc, norm_text=body_norm, title_norm=title_norm)
                r[lv_k] = res[lv_k]
                r[js_k] = res[js_k]
                r[sc_k] = res[sc_k]
                r[id_k] = res[id_k]
    return rows


def derive_campus_from_levels(row: dict[str, Any]) -> str | None:
    cps = [
        campus
        for nuc, campus in NUCLEUS_CAMPUS_MAP.items()
        if str(row.get(f"aderencia_{nuc}_nivel") or "") in CAMPUS_MIN_LEVEL
    ]
    return "; ".join(cps) if cps else None


_BANNED_MATCH_TOKENS = {
    "a", "as", "o", "os", "e", "ou", "de", "da", "do", "das", "dos", "em", "na", "no",
    "nas", "nos", "para", "por", "com", "sem", "um", "uma", "uns", "umas", "ao", "aos",
    "à", "às", "and", "or", "for", "the", "of", "in", "on", "to", "with", "by", "from",
}


def is_semantic_token(token: str) -> bool:
    t = normalize_text(token)
    return bool(t) and len(t) >= 3 and (t not in _BANNED_MATCH_TOKENS) and not t.isdigit()


def _profile_to_lists(profile: dict[str, Any] | None) -> dict[str, list[str]]:
    if not profile:
        return {"keywords": [], "areas": [], "countries": [], "funders": [], "types": [], "eligibility": []}
    return {
        "keywords": safe_split(profile.get("palavras_chave_preferidas")),
        "areas": safe_split(profile.get("areas_preferidas")),
        "countries": safe_split(profile.get("paises_preferidos")),
        "funders": safe_split(profile.get("financiadores_preferidos")),
        "types": safe_split(profile.get("tipos_oportunidade_preferidos")),
        "eligibility": safe_split(profile.get("elegibilidade_preferida")),
    }


def collect_interest_signature(
    profile: dict[str, Any] | None,
    history_rows: list[dict[str, Any]] | None = None,
    current_query: str = "",
) -> dict[str, list[str]]:
    pref = _profile_to_lists(profile)
    hist_terms = [normalize_text(r.get("query_text")) for r in (history_rows or [])[:10] if r.get("query_text")]

    is_legacy = (len(pref["keywords"]) <= 6) and all("quant" in normalize_text(k) for k in pref["keywords"])
    base_kws = list(CIMATEC_INSTITUTIONAL_KEYWORDS) if (not pref["keywords"] or is_legacy) else pref["keywords"]
    base_areas = list(CIMATEC_INSTITUTIONAL_AREAS) if (not pref["areas"] or is_legacy) else pref["areas"]

    all_kws = []
    seen = set()
    for term in [*base_kws, *hist_terms, current_query]:
        nt = normalize_text(term)
        if nt and is_semantic_token(nt) and nt not in seen:
            seen.add(nt)
            all_kws.append(nt)

    return {
        "keywords": all_kws,
        "areas": [normalize_text(a) for a in base_areas if normalize_text(a)],
        "countries": [normalize_text(c) for c in pref["countries"] if normalize_text(c)],
        "funders": [normalize_text(f) for f in pref["funders"] if normalize_text(f)],
        "eligibility": [normalize_text(e) for e in pref["eligibility"] if normalize_text(e)],
    }


def compute_adherence_scores(
    rows: list[dict[str, Any]],
    profile: dict[str, Any] | None = None,
    history_rows: list[dict[str, Any]] | None = None,
    current_query: str = "",
) -> list[dict[str, Any]]:
    if not rows:
        return []
    sig = collect_interest_signature(profile, history_rows, current_query)
    kw_pats = [(k, *_compile_kw_pair(k)) for k in sig["keywords"] if is_semantic_token(k)]
    area_pats = [_compile_kw_pair(a) for a in sig["areas"] if is_semantic_token(a)]
    elig_pats = [_compile_kw_pair(e) for e in sig["eligibility"] if is_semantic_token(e)]
    funder_set = set(sig["funders"])
    country_set = set(sig["countries"])
    kw_denom = min(3, len(kw_pats)) if kw_pats else 1

    for r in rows:
        text_idx = r.get("_search_text") or normalize_text(
            " ".join(str(r.get(c) or "") for c in ("titulo", "subtitulo", "descricao_resumida", "descricao_completa", "palavras_chave", "area_tematica", "elegibilidade"))
        )
        theme_idx = normalize_text(f"{r.get('area_tematica') or ''} {r.get('palavras_chave') or ''}")
        elig_idx = normalize_text(r.get("elegibilidade") or "")

        matched = [k for k, norm, pat in kw_pats if norm and norm in text_idx and pat.search(text_idx)]
        kw_score = 100.0 * min(1.0, len(matched) / kw_denom) if kw_pats else 0.0
        theme_hits = sum(1 for norm, p in area_pats if norm and norm in theme_idx and p.search(theme_idx))
        theme_score = 100.0 * min(1.0, theme_hits) if area_pats else 0.0
        elig_hits = sum(1 for norm, p in elig_pats if norm and norm in elig_idx and p.search(elig_idx))
        elig_score = 100.0 * min(1.0, elig_hits) if elig_pats else 0.0

        funder_score = 100.0 if normalize_text(r.get("entidade")) in funder_set else 0.0
        country_score = 100.0 if (country_set and normalize_text(r.get("pais_origem")) in country_set) else 0.0

        thematic = 0.40 * kw_score + 0.20 * theme_score + 0.15 * elig_score
        context = 0.15 * funder_score + 0.10 * country_score
        score = round(thematic + (context if thematic > 0 else 0.0))

        reasons = []
        if matched:
            reasons.append(f"Termos: {', '.join(matched[:4])}")
        if theme_hits > 0:
            reasons.append("Área temática alinhada")
        if funder_score > 0:
            reasons.append("Financiador prioritário")
        if country_score > 0:
            reasons.append("País prioritário")
        if elig_hits > 0:
            reasons.append("Elegibilidade compatível")

        r["score_aderencia"] = score
        r["score_explicacao"] = " | ".join(reasons) if reasons else "Baixa aderência ao perfil"
        r["aderencia_justificativa"] = r["score_explicacao"]
    return rows


def keyword_overlap_score(target_text: str, terms: list[str]) -> float:
    clean_terms = [t for t in dict.fromkeys(normalize_text(x) for x in terms) if t]
    if not clean_terms:
        return 0.0
    norm_target = normalize_text(target_text)
    hits = sum(1 for t in clean_terms if _compile_kw(t).search(norm_target))
    return round(100.0 * hits / len(clean_terms), 1)
