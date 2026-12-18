"""Metadados visuais v12, classificação otimizada de unidades e gerador de SVG/HTML."""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from html import escape as html_escape
from typing import Any

from app.domain.status import (
    classify_abrangencia_nivel,
    classify_categoria_pesquisa,
    classify_tipo_oportunidade,
    clean_opportunity_text,
    deadline_band,
    deadline_days_remaining,
    derive_status_row,
    detect_contratacao_servico,
    detect_restricao_elegibilidade,
    format_br_number,
    format_date_ddmmyyyy,
    format_valor_display,
    parse_date_safe,
    standardize_funder_name,
    status_display_label,
    v12_adherence_level,
)
from app.domain.text_search import normalize_text, tokenize_boolean_query
from app.services.fx import convert_value_to_brl, get_fx_rates

AGAVE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><g fill="#2e9e44"><path d="M12 22 10.5 8 12 1.5 13.5 8z"/><path d="M12 22 7.2 9.8 4.8 3.8 9.6 9.4z"/><path d="M12 22 16.8 9.8 19.2 3.8 14.4 9.4z"/><path d="M12 22 4.6 14.2 1 10.6 6.6 12.6z"/><path d="M12 22 19.4 14.2 23 10.6 17.4 12.6z"/></g><rect x="5.5" y="21" width="13" height="2" rx="1" fill="#2e9e44"/></svg>'
ROCKET_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 1.5c3.1 2.3 4.7 5.8 4.7 9.9V16H7.3v-4.6C7.3 7.3 8.9 3.8 12 1.5z" fill="#E8710A"/><circle cx="12" cy="9.3" r="2.1" fill="#0047B6"/><path d="M7.3 12.4 4.2 15.6V19.4l3.1-2.1zM16.7 12.4l3.1 3.2v3.8l-3.1-2.1z" fill="#0047B6"/><path d="M9.6 17h4.8l-.9 3.1L12 22.4l-1.5-2.3z" fill="#E8710A" opacity=".85"/></svg>'

ECO_ORDER = ("QuIIN", "Mar", "Sertão", "Aeroespacial", "Digital", "Park", "Startups", "Universidade")

UNIT_META: dict[str, dict[str, Any]] = {
    "QuIIN": {
        "short": "QuIIN",
        "full": "QuIIN · Instituto de Ciência e Tecnologia Quântica",
        "subtab": "QuIIN",
        "tone": "#6D28D9",
        "logo": "unit_logos/quiin.png",
        "eixo_label": "Eixo Temático Quântico",
        "table_title": "Oportunidades para o QuIIN (Tecnologias Quânticas)",
        "ideia": ("projeto de PD&I em computação, comunicação ou sensoriamento quântico", "QuIIN (SENAI CIMATEC) + grupo de pesquisa internacional + empresa parceira"),
        "eixos": {
            "Comunicação quântica": r"comunica[cç][aã]o qu[aâ]ntica|quantum communication|qkd|criptografia p[oó]s-qu[aâ]ntica",
            "Computação quântica": r"computa[cç][aã]o qu[aâ]ntica|quantum computing|qubit|qpu|quantum machine learning|algoritmo qu[aâ]ntico",
            "Sensores quânticos": r"sensor(?:es)? qu[aâ]ntic|quantum sensor|metrologia qu[aâ]ntica|magnet[oô]metro",
            "Tecnologias quânticas (geral)": r"qu[aâ]ntic|quantum|qise|nqni",
        },
    },
    "Mar": {
        "short": "CIMATEC Mar",
        "full": "CIMATEC Mar",
        "subtab": "CIMATEC Mar",
        "tone": "#1476FF",
        "logo": "unit_logos/mar.webp",
        "eixo_label": "Eixo Temático Naval/Offshore",
        "table_title": "Oportunidades do Setor Marítimo",
        "ideia": ("solução em engenharia naval, robótica submarina ou energia offshore", "CIMATEC Mar + empresa do setor marítimo ou offshore + ICT parceira"),
        "eixos": {
            "Defesa & Marinha do Brasil": r"defesa|marinha|naval research|navy",
            "Energia Marítima & Offshore": r"offshore|energia|descarboniz|hidrato|riser|flowline|eolica",
            "Engenharia Naval e Oceânica": r"naval|oceanograf|oceanic|maritim|navio|embarcac",
            "Infraestrutura de Ensaio": r"infraestrutura|ensaio|laborat|tanque",
            "Inteligência Artificial Marítima": r"inteligencia artificial|\bia\b|\bai\b",
            "Portos & Logística Marítima": r"porto|portuari|logistic|cabotag",
            "ROV / AUV / USV": r"rov|auv|usv|robotica submarina|subsea|pig|coiled",
        },
    },
    "Sertão": {
        "short": "CIMATEC Sertão",
        "full": "CIMATEC Sertão",
        "subtab": "CIMATEC Sertão",
        "tone": "#1A8BFF",
        "logo": "unit_logos/sertao.webp",
        "eixo_label": "Eixo temático",
        "table_title": "Oportunidades do Sertão",
        "ideia": ("tecnologia para convivência com o semiárido, água ou agricultura familiar", "CIMATEC Sertão + cooperativa ou associação de produtores + órgão estadual"),
        "eixos": {
            "Água e dessalinização": r"agua|water|dessaliniz|desalin|irriga|reuso|cisterna",
            "Agricultura e agroindústria": r"agric|agro|irriga|pecuaria|apicult|mandioca|silagem",
            "Convivência com o semiárido": r"semiarido|semi-arid|sertao|sao francisco|seca|caatinga|drought",
            "Energias renováveis": r"renovav|solar|eolic|fotovoltaic|biogas|biomassa|wind|energia",
        },
    },
    "Aeroespacial": {
        "short": "CIMATEC Aeroespacial",
        "full": "CIMATEC Aeroespacial",
        "subtab": "CIMATEC Aeroespacial",
        "tone": "#1E96FF",
        "logo": "unit_logos/aeroespacial.webp",
        "eixo_label": "Eixo temático",
        "table_title": "Oportunidades do Setor Aeroespacial",
        "ideia": ("aplicação em sistemas aeronáuticos, espaciais ou de defesa", "CIMATEC Aeroespacial + empresa do setor + instituto de pesquisa"),
        "eixos": {
            "Aeronáutica e aviação": r"aeronaut|aviac|aviation|aircraft|evtol|uav|vant|drone",
            "Defesa": r"defesa|defense|militar|dcta|fab|radar|guerra eletronica",
            "Espaço e satélites": r"espac|satelit|space|nasa|esa|orbital|lancador|foguete|aeb",
            "Materiais e manufatura avançada": r"materia|compost|manufatura|fibra de carbono|propuls",
        },
    },
    "Digital": {
        "short": "CIMATEC Digital e Criativo",
        "full": "CIMATEC Digital e Criativo",
        "subtab": "CIMATEC Digital e Criativo",
        "tone": "#22A6FF",
        "logo": "unit_logos/digital.webp",
        "eixo_label": "Eixo temático",
        "table_title": "Oportunidades do Setor Digital e Criativo",
        "ideia": ("aplicação de inteligência artificial, dados ou indústria 4.0", "CIMATEC Digital e Criativo + empresa demandante + ICT parceira"),
        "eixos": {
            "Dados e sistemas de informação": r"dados|sistemas de informac|data|cloud|nuvem|cibersegur|software|hpc",
            "Economia criativa": r"criativ|cultura|design|games|audiovisual",
            "Indústria 4.0": r"industria 4|robotica|automac|iot|gemeo digital|digital twin|5g|6g",
            "Inteligência artificial": r"inteligencia artificial|\bia\b|\bai\b|machine learning|deep learning|llm",
            "Tecnologias quânticas": r"quantic|quantum|qise|nqni",
        },
    },
    "Park": {
        "short": "CIMATEC Park",
        "full": "CIMATEC Park",
        "subtab": "CIMATEC Park",
        "tone": "#4AB6FF",
        "logo": "unit_logos/park.webp",
        "eixo_label": "Eixo temático",
        "table_title": "Oportunidades do CIMATEC Park",
        "ideia": ("projeto de desenvolvimento tecnológico com empresa residente", "CIMATEC Park + empresa âncora"),
        "eixos": {
            "Desenvolvimento tecnológico": r"desenvolvimento|tecnolog|inovac|prototip|planta piloto|pd&i",
            "Infraestrutura tecnológica": r"infraestrutura|laborat|ensaio|metrolog|calibrac",
            "Pesquisa aplicada": r"pesquisa aplicada|applied research|manufatura|materiais|hidrogenio|descarboniz|economia circular",
        },
    },
    "Startups": {
        "short": "CIMATEC Startups",
        "full": "CIMATEC Startups",
        "subtab": "CIMATEC Startups",
        "tone": "#70C7FF",
        "logo": "unit_logos/startups.webp",
        "eixo_label": "Eixo Temático Startups e Inovação Aberta",
        "table_title": "Oportunidades para Startups",
        "ideia": ("projeto de inovação com startup ou pequena empresa de base tecnológica", "Startup ou MPE proponente + CIMATEC como ICT parceira"),
        "eixos": {
            "Aceleração e incubação": r"aceler|incuba|catalisa|centelha|spin-off",
            "Inovação aberta": r"inovacao aberta|open innovation|desafio|parceria|matchmaking",
            "Subvenção econômica": r"subvencao|nao reembolsavel|pipe|tecnova|economica",
            "Venture capital e fundos": r"fundo|fip|invest|venture|seed|capital semente|anjo",
        },
    },
    "Universidade": {
        "short": "Universidade CIMATEC",
        "full": "Universidade CIMATEC",
        "subtab": "Universidade SENAI CIMATEC",
        "tone": "#9AD8FF",
        "logo": "unit_logos/universidade.webp",
        "eixo_label": "Nível de formação",
        "table_title": "Oportunidades para a Universidade",
        "ideia": ("projeto de pesquisa com formação de mestres e doutores", "Universidade SENAI CIMATEC + grupo de pesquisa + empresa parceira"),
        "eixos": {
            "Bolsas de pesquisa": r"bolsa|fellowship|scholarship|produtividade|pibic|pibiti|mobilidade",
            "Formação de mestres e doutores": r"mestr|doutor|phd|graduate|pos-doc|postdoc|pos-graduac",
            "Projetos de pesquisa": r"pesquisa|projeto|research|grant|chamada",
            "Transferência de tecnologia": r"transferencia|ict|incuba|cooperac|patente",
        },
    },
}

FUNDER_GROUPS = {
    "Governo federal": {"color": "#0047B6", "bg": "#e6eefb", "types": ("Agência federal", "Empresa pública federal", "Organização social federal")},
    "Fundações estaduais": {"color": "#0F9F8F", "bg": "#e3f5f2", "types": ("Fundação estadual de amparo à pesquisa", "Secretaria estadual")},
    "Empresas e Sistema S": {"color": "#7C5CC4", "bg": "#f0ebfb", "types": ("Empresa", "Sistema S")},
    "Internacionais": {"color": "#E8710A", "bg": "#fdf0e4", "types": ("Organismo multilateral", "Governo estrangeiro")},
}

CAMPUS_SEARCH_QUERIES: dict[str, str] = {
    "QuIIN": '("comunicação quântica" OR "sensores quânticos" OR "computação quântica" OR "quantum communication" OR "quantum sensors" OR "quantum computing" OR quântica OR "tecnologia quântica" OR quantum)',
    "Sertão": '(semiárido OR "semi-arid" OR sertão OR seca OR drought OR sequía OR estiagem OR dessalinização OR desalination OR desalinización OR "reúso de água" OR "water reuse" OR cisternas OR irrigação OR irrigation OR gotejamento OR "drip irrigation" OR "agricultura familiar" OR "family farming" OR PRONAMP OR agroecologia OR agroecology OR caprino OR ovinocultura OR apicultura OR beekeeping OR mandioca OR cassava OR "palma forrageira" OR "convivência com o semiárido" OR "segurança alimentar" OR "energia solar" OR "solar energy" OR fotovoltaica OR photovoltaic OR "energia eólica" OR "wind energy" OR biomassa OR biomass OR biogás OR biogas OR "tecnologia social" OR "inclusão produtiva" OR desertificação OR caatinga OR fitoterapia OR "plantas medicinais" OR "cerâmica vermelha" OR "cooperativismo rural" OR "economia solidária" OR "saneamento rural" OR "adaptação climática" OR "resiliência hídrica" OR "barragem subterrânea" OR "captação de água de chuva" OR "poço artesiano" OR silagem OR "São Francisco")',
    "Aeroespacial": '(aeroespacial OR aerospace OR aviação OR aviation OR aeronáutica OR aeronautics OR propulsão OR propulsion OR foguete OR rocket OR lançador OR launcher OR satélite OR satellite OR orbital OR suborbital OR "compósitos aeroespaciais" OR "fibra de carbono" OR "carbon fiber" OR "manufatura aditiva aeroespacial" OR "impressão 3D metálica" OR aviónica OR avionics OR drone OR drones OR VANT OR UAV OR UAS OR RPAS OR fuselagem OR fuselage OR aerodinâmica OR aerodynamics OR aeroestruturas OR "turbina aeronáutica" OR "motor foguete" OR "ensaios não destrutivos" OR NDT OR "certificação aeronáutica" OR "navegação inercial" OR telemetria OR telemetry OR radar OR "guerra eletrônica" OR "electronic warfare" OR microgravidade OR microgravity OR "observação da Terra" OR "Earth observation" OR Alcântara OR AEB OR DCTA OR INPE OR GNSS OR payload OR "controle de voo")',
    "Mar": '(oceanografia OR oceanography OR "economia azul" OR "blue economy" OR aquicultura OR aquaculture OR maricultura OR "biotecnologia marinha" OR "marine biotechnology" OR "microalgas marinhas" OR manguezal OR mangrove OR "recifes de coral" OR "energia maremotriz" OR "eólica offshore" OR "offshore wind" OR "engenharia naval" OR "naval engineering" OR "construção naval" OR shipbuilding OR "plataforma offshore" OR ROV OR AUV OR "veículo subaquático" OR "underwater vehicle" OR "robótica submarina" OR "pré-sal" OR "pre-salt" OR subsea OR "dutos submarinos" OR risers OR "descomissionamento offshore" OR "sísmica marinha" OR hidrografia OR batimetria OR "monitoramento costeiro" OR "poluição marinha" OR "derramamento de óleo" OR "dessalinização de água do mar" OR "mineração submarina" OR "carbono azul" OR sonar OR "cabos submarinos" OR carcinicultura OR "terminal portuário" OR dragagem OR cabotagem OR FPSO OR FLNG OR "Amazônia Azul" OR CIRM OR PROMAR)',
    "Digital": '("transformação digital" OR "digital transformation" OR "indústria 4.0" OR "industry 4.0" OR "indústria 5.0" OR "IoT industrial" OR IIoT OR "inteligência artificial" OR "artificial intelligence" OR "machine learning" OR "aprendizado de máquina" OR "deep learning" OR "redes neurais artificiais" OR "visão computacional" OR "computer vision" OR "processamento de linguagem natural" OR NLP OR "ciência de dados" OR "data science" OR "big data" OR analytics OR "computação em nuvem" OR "cloud computing" OR "edge computing" OR "cibersegurança industrial" OR "segurança da informação" OR "information security" OR LGPD OR GDPR OR blockchain OR "automação industrial" OR RPA OR cobot OR "gêmeo digital" OR "digital twin" OR "realidade aumentada" OR "realidade virtual" OR "5G industrial" OR 6G OR "computação quântica" OR "quantum computing" OR semicondutores OR semiconductors OR microeletrônica OR FPGA OR "manufatura inteligente" OR "smart factory" OR "cidade inteligente" OR "smart city" OR SCADA OR MLOps OR "IA generativa" OR "generative AI" OR LLM OR "manutenção preditiva")',
    "SENAI CIMATEC (amplo)": '("pesquisa aplicada" OR "applied research" OR "desenvolvimento tecnológico" OR "technological development" OR PD&I OR R&D OR "manufatura avançada" OR "manufatura aditiva" OR "computação quântica" OR "comunicação quântica" OR "inteligência artificial" OR "ciência de dados" OR cibersegurança OR robótica OR supercomputação OR HPC OR "hidrogênio verde" OR descarbonização OR "economia circular" OR "economia azul" OR bioeconomia OR "veículos elétricos" OR petroquímica OR ESG OR BIM OR TRL OR "metrologia industrial" OR prototipagem OR "planta piloto" OR "transferência de tecnologia" OR patente OR cátedra OR "bolsa de pesquisa" OR "research grant" OR "iniciação científica" OR PIBIC OR "iniciação tecnológica" OR PIBITI OR graduação OR mestrado OR doutorado OR PhD OR "pós-doutorado" OR postdoc OR MBA OR especialização OR "cursos de línguas" OR "mobilidade acadêmica" OR "cooperação internacional" OR EMBRAPII OR FINEP OR CNPq OR FAPESB OR SECTI OR INOVATEC OR BNDES OR MCTI OR "subvenção econômica" OR "chamada pública" OR ICT OR aceleradora OR incubadora OR startup)',
    "Universidade": '(universidade OR university OR universidad OR "ensino superior" OR "higher education" OR cátedra OR "bolsa de pesquisa" OR "research grant" OR "research fellowship" OR "bolsa de estudo" OR scholarship OR fellowship OR stipend OR graduação OR undergraduate OR bachelor OR mestrado OR "master\'s degree" OR doutorado OR PhD OR doctorate OR doctoral OR "pós-doutorado" OR posdoc OR postdoc OR postdoctoral OR MBA OR MBI OR MTI OR especialização OR "pós-graduação" OR postgraduate OR "iniciação científica" OR PIBIC OR "iniciação tecnológica" OR PIBITI OR "cursos de línguas" OR "cursos de idiomas" OR "language course" OR "mobilidade acadêmica" OR "academic mobility" OR intercâmbio OR "student exchange" OR "visiting researcher" OR "cooperação internacional" OR "modelagem computacional" OR "computação quântica" OR "ciência de dados" OR "inteligência artificial" OR cibersegurança OR robótica OR "hidrogênio verde" OR descarbonização OR "economia circular" OR "economia azul")',
}


@lru_cache(maxsize=16)
def compile_campus_union_regex(campus_key: str) -> re.Pattern[str] | None:
    """Compila todas as palavras-chave do campus em uma única regex O(1) para busca ultra-rápida."""
    query = CAMPUS_SEARCH_QUERIES.get(campus_key)
    if not query:
        return None
    tokens = tokenize_boolean_query(query)
    terms: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        if tok in {"AND", "OR", "NOT", "(", ")"}:
            continue
        nt = normalize_text(tok.strip('"'))
        if nt and nt not in seen:
            seen.add(nt)
            terms.append(nt)
    if not terms:
        return None
    # Ordena do mais longo para o mais curto para melhor match alternado
    terms.sort(key=len, reverse=True)
    body = "|".join(re.escape(t) for t in terms)
    return re.compile(rf"(?<![a-z0-9])(?:{body})(?![a-z0-9])")


_RE_STARTUP_FALLBACK = re.compile(r"startup|incubad|acelerac|subvencao economica|pipe|tecnova|catalisa")


def campus_match_mask(rows: list[dict[str, Any]], sel_campi: list[str], search_texts: list[str] | None = None) -> list[bool]:
    n = len(rows)
    if n == 0 or not sel_campi:
        return [True] * n

    if search_texts is None:
        search_texts = [
            normalize_text(
                " ".join(
                    str(r.get(c) or "")
                    for c in ("titulo", "subtitulo", "descricao_resumida", "palavras_chave", "area_tematica")
                )
            )
            for r in rows
        ]

    tag_lists = [{t.strip() for t in re.split(r"[;,]", str(r.get("campus") or "")) if t.strip()} for r in rows]
    mask = [False] * n
    for sc in sel_campi:
        rx = compile_campus_union_regex(sc)
        for i in range(n):
            if mask[i]:
                continue
            if sc in tag_lists[i]:
                mask[i] = True
            elif rx is not None and rx.search(search_texts[i]):
                mask[i] = True
    return mask


def compute_row_eco_units(rows: list[dict[str, Any]], search_texts: list[str] | None = None) -> list[list[str]]:
    n = len(rows)
    if n == 0:
        return []
    if search_texts is None:
        search_texts = [
            normalize_text(
                " ".join(
                    str(r.get(c) or "")
                    for c in ("titulo", "subtitulo", "descricao_resumida", "palavras_chave", "area_tematica")
                )
            )
            for r in rows
        ]

    masks: dict[str, list[bool]] = {}
    for u in ECO_ORDER:
        if u == "Park":
            masks[u] = campus_match_mask(rows, ["Park", "Sede e Park"], search_texts)
        elif u == "Startups":
            m = campus_match_mask(rows, ["Startups"], search_texts)
            for i in range(n):
                if not m[i]:
                    tp_norm = normalize_text(rows[i].get("tipo_oportunidade") or "")
                    if _RE_STARTUP_FALLBACK.search(f"{search_texts[i]} {tp_norm}"):
                        m[i] = True
            masks[u] = m
        else:
            masks[u] = campus_match_mask(rows, [u], search_texts)

    return [[u for u in ECO_ORDER if masks[u][i]] for i in range(n)]


def unit_icon_html(u: str) -> str:
    if u == "Sertão":
        return f'<span class="ci">{AGAVE_SVG}</span>'
    if u == "Startups":
        return f'<span class="ci">{ROCKET_SVG}</span>'
    cls = {
        "QuIIN": "fa-atom",
        "Mar": "fa-anchor",
        "Aeroespacial": "fa-plane",
        "Digital": "fa-lightbulb",
        "Park": "fa-industry",
        "Universidade": "fa-graduation-cap",
    }.get(u, "fa-layer-group")
    return f'<i class="fa-solid {cls}" style="color:#0047B6"></i>'


def unit_display_name(u: str, for_subtab: bool = False) -> str:
    meta = UNIT_META.get(u)
    if not meta:
        return str(u)
    return meta["subtab"] if for_subtab else meta["full"]


def infer_funder_type(entidade_std: str, pais: str = "Brasil") -> str:
    el = normalize_text(entidade_std)
    pl = normalize_text(pais)
    if el in {"fapesb", "faperj", "fapesp", "fapemig", "fapesc", "fapema", "fapeal", "facepe", "funcap"}:
        return "Fundação estadual de amparo à pesquisa"
    if "secti" in el:
        return "Secretaria estadual"
    if el in {"embrapii", "softex"}:
        return "Organização social federal"
    if el in {"codevasf", "bndes", "bnb", "embrapa", "sudene"}:
        return "Empresa pública federal"
    if el == "petrobras":
        return "Empresa"
    if "sebrae" in el or "senai" in el:
        return "Sistema S"
    if el in {"pnud", "horizon europe", "erc (ue)", "esa (ue)", "uk pact"}:
        return "Organismo multilateral" if el != "uk pact" else "Governo estrangeiro"
    if el == "ics":
        return "Empresa"
    if "(eua)" in el or "alemanha" in el or "reino unido" in pl or ("brasil" not in pl and "brazil" not in pl):
        return "Governo estrangeiro"
    return "Agência federal"


def funder_group_from_type(tp: str) -> dict[str, str]:
    for gn, meta in FUNDER_GROUPS.items():
        if tp in meta["types"]:
            return {"group": gn, "color": meta["color"], "bg": meta["bg"]}
    return {"group": "Governo federal", "color": "#0047B6", "bg": "#e6eefb"}


def enrich_opportunities_v12(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enriquece oportunidades uma única vez por leitura (status, funder, escopo, unidades, valores)."""
    if not rows:
        return []
    fx = get_fx_rates()
    search_texts: list[str] = []
    enriched: list[dict[str, Any]] = []

    for row in rows:
        r = dict(row)
        derived_status, effective_dl = derive_status_row(r)
        r["derived_status"] = derived_status
        if effective_dl and not r.get("data_limite"):
            r["data_limite"] = effective_dl
        if str(r.get("fonte_oficial") or "") == "quantum" and str(r.get("tipo_oportunidade") or "").strip() in {"", "Outros"}:
            r["tipo_oportunidade"] = "Fomento à pesquisa"

        ent_std = standardize_funder_name(r.get("entidade"), r.get("fonte_oficial"), r.get("titulo"))
        r["entidade_std"] = ent_std
        r["abrangencia_nivel"] = classify_abrangencia_nivel(r.get("pais_origem"), r.get("localidade"), r.get("titulo"), ent_std)
        pais_raw = str(r.get("pais_origem") or "").strip()
        r["abrangencia_display"] = "Brasil · Bahia" if r["abrangencia_nivel"] == "Bahia" else (pais_raw or r["abrangencia_nivel"])

        r["tipo_contratacao_servico"] = detect_contratacao_servico(r.get("titulo"), r.get("tipo_oportunidade"), ent_std, r.get("fonte_oficial"))
        elegivel, motivo_inel = detect_restricao_elegibilidade(
            r.get("titulo"), ent_std, r.get("elegibilidade"), r.get("texto_bruto"), r.get("tipo_oportunidade"), r.get("fonte_oficial")
        )
        r["elegivel"] = elegivel
        r["motivo_inelegibilidade"] = motivo_inel
        r["categoria_pesquisa"] = classify_categoria_pesquisa(r["tipo_contratacao_servico"], r["abrangencia_nivel"], r.get("titulo"))
        r["tipo_oportunidade_fonte"] = r.get("tipo_oportunidade_fonte") or r.get("tipo_oportunidade")
        r["tipo_oportunidade"] = classify_tipo_oportunidade(
            r["tipo_oportunidade_fonte"],
            f"{r.get('titulo') or ''} {r.get('descricao_resumida') or ''}",
            titulo=r.get("titulo") or "",
            entidade=f"{r.get('entidade') or ''} {r.get('fonte_oficial') or ''}",
        )

        val_num = (
            r.get("valor")
            if "valor" in r and r.get("valor") is not None
            else (r.get("valor_financiado") if r.get("valor_financiado") is not None else r.get("valor_teto_projeto"))
        )
        r["valor_num"] = val_num
        fx_res = convert_value_to_brl(val_num, r.get("moeda") or "BRL", r.get("valor_texto"), fx_payload=fx)
        r["valor_brl"] = fx_res["valor_brl"]
        r["valor_display"] = fx_res["valor_brl_display"]
        r["valor_original_display"] = fx_res["valor_original_display"]
        r["moeda_original"] = fx_res["moeda_original"]
        r["fx_rate"] = fx_res["fx_rate"]
        r["fx_date"] = fx_res["fx_date"]

        desc_raw = str(r.get("descricao_resumida") or r.get("descricao_completa") or "").strip()
        desc_clean = clean_opportunity_text(desc_raw, titulo=r.get("titulo") or "")
        if desc_clean.lower() in {"", "na", "none", "resumo não disponível.", "resumo não disponível"}:
            desc_clean = ""
        r["objeto_display"] = desc_clean
        r["objeto_extraido"] = bool(desc_clean)

        elg_raw = str(r.get("elegibilidade") or "").strip()
        if not elegivel and motivo_inel:
            r["condicao_participacao"] = motivo_inel
        elif elg_raw and len(elg_raw) <= 180:
            r["condicao_participacao"] = elg_raw
        else:
            r["condicao_participacao"] = None

        base_norm = normalize_text(
            " ".join(
                str(r.get(c) or "")
                for c in ("titulo", "subtitulo", "descricao_resumida", "palavras_chave", "area_tematica")
            )
        )
        extra_norm = normalize_text(f"{r.get('descricao_completa') or ''} {r.get('elegibilidade') or ''}")
        r["_search_text"] = f"{base_norm} {extra_norm}".strip()
        search_texts.append(base_norm)
        enriched.append(r)

    eco_units_list = compute_row_eco_units(enriched, search_texts=search_texts)
    for r, units in zip(enriched, eco_units_list):
        r["eco_units"] = units
    return enriched


def _radar_frac(d: int) -> float:
    d = max(0, d)
    if d <= 14:
        return 0.10 + 0.22 * d / 14.0
    if d <= 30:
        return 0.32 + 0.23 * (d - 14) / 16.0
    if d <= 60:
        return 0.55 + 0.23 * (d - 30) / 30.0
    return 0.78 + 0.17 * min(1.0, (d - 60) / 120.0)


def _radar_marker_svg(abr_nivel: str, x: float, y: float, r: float, col: str) -> str:
    if abr_nivel == "Bahia":
        return f'<path class="core" d="M{x:.2f} {y - r * 1.25:.2f} L{x + r * 1.15:.2f} {y + r * 0.85:.2f} L{x - r * 1.15:.2f} {y + r * 0.85:.2f}Z" fill="{col}"/>'
    if abr_nivel == "Brasil":
        return f'<circle class="core" cx="{x:.2f}" cy="{y:.2f}" r="{r:.1f}" fill="{col}"/>'
    return f'<rect class="core" x="{x - r * 0.9:.2f}" y="{y - r * 0.9:.2f}" width="{r * 1.8:.2f}" height="{r * 1.8:.2f}" fill="{col}"/>'


def build_svg_radar_html(open_elig_rows: list[dict[str, Any]], vf_band: str = "", vf_abr: str = "") -> str:
    C, R = 300, 205
    N = len(ECO_ORDER)
    SP = 360.0 / N
    T_sec = 13.33

    def pt(a: float) -> tuple[float, float]:
        rad = math.radians(a)
        return C + R * math.sin(rad), C - R * math.cos(rad)

    rings = []
    for f in (0.32, 0.55, 0.78, 1.0):
        is_outer = f == 1.0
        dash = "" if is_outer else 'stroke-dasharray="3 4"'
        rings.append(
            f'<circle cx="{C}" cy="{C}" r="{R * f:.1f}" fill="none" stroke="rgba(255,255,255,{0.35 if is_outer else 0.16:.2f})" stroke-width="1" {dash}/>'
        )
    spokes = []
    for i in range(N):
        xy = pt(i * SP)
        spokes.append(f'<line x1="{C}" y1="{C}" x2="{xy[0]:.2f}" y2="{xy[1]:.2f}" stroke="rgba(255,255,255,.14)"/>')

    ring_labels = "".join([
        f'<text x="{C + 4}" y="{C - R * 0.32 + 12:.1f}" fill="rgba(255,255,255,.55)" font-size="10" font-family="Arial">14 d</text>',
        f'<text x="{C + 4}" y="{C - R * 0.55 + 12:.1f}" fill="rgba(255,255,255,.55)" font-size="10" font-family="Arial">30 d</text>',
        f'<text x="{C + 4}" y="{C - R * 0.78 + 12:.1f}" fill="rgba(255,255,255,.55)" font-size="10" font-family="Arial">60 d</text>',
        f'<text x="{C}" y="{C + 4}" text-anchor="middle" fill="rgba(255,255,255,.7)" font-size="9.5" font-weight="700" font-family="Arial" letter-spacing="1">HOJE</text>',
    ])

    sweep_paths = []
    for k in range(12):
        p1 = pt(-k * 4)
        p2 = pt(-(k + 1) * 4)
        sweep_paths.append(
            f'<path d="M{C},{C} L{p1[0]:.2f},{p1[1]:.2f} A{R},{R} 0 0 0 {p2[0]:.2f},{p2[1]:.2f} Z" fill="rgba(42,168,242,{0.30 * (1 - k / 12):.3f})"/>'
        )
    sweep_svg = f'<g class="sweep">{"".join(sweep_paths)}<line x1="{C}" y1="{C}" x2="{C}" y2="{C - R}" stroke="#7fd0ff" stroke-width="2"/></g>'

    eligible_pts = []
    for row in open_elig_rows:
        dias = deadline_days_remaining(row.get("data_limite"))
        band = deadline_band(row.get("data_limite"), row.get("derived_status"))
        abr_nivel = row.get("abrangencia_nivel") or "Brasil"
        abr_code = "BA" if abr_nivel == "Bahia" else ("BR" if abr_nivel == "Brasil" else "INT")
        if dias is not None and dias >= 0 and band in {"u", "m", "l"}:
            if (not vf_band or band == vf_band) and (not vf_abr or abr_code == vf_abr):
                eligible_pts.append((row, dias, band, abr_code))

    blips = []
    counts = {u: 0 for u in ECO_ORDER}
    for i, u in enumerate(ECO_ORDER, start=1):
        items_u = [item for item in eligible_pts if u in (item[0].get("eco_units") or [])]
        counts[u] = len(items_u)
        if items_u:
            items_u.sort(key=lambda it: it[1])
            m_u = len(items_u)
            for k, (row, d, b_code, a_code) in enumerate(items_u, start=1):
                ang = (i - 1) * SP + SP * k / (m_u + 1) + (2.5 if k % 2 == 1 else -2.5)
                r_px = R * _radar_frac(d)
                x = C + r_px * math.sin(math.radians(ang))
                y = C - r_px * math.cos(math.radians(ang))
                col = "#ff9f43" if d < 15 else ("#2aa8f2" if d <= 45 else "#3ecf8e")
                delay = f"{-(T_sec - ang / 360.0 * T_sec):.2f}"
                id_reg = html_escape(str(row.get("id_registro") or ""))
                tit_esc = html_escape(str(row.get("titulo") or ""))
                fin_esc = html_escape(str(row.get("entidade_std") or ""))
                abr_esc = html_escape(str(row.get("abrangencia_display") or ""))
                prazo_str = format_date_ddmmyyyy(row.get("data_limite"))
                dias_lbl = "vence hoje" if d == 0 else ("1 dia" if d == 1 else f"{d} dias")
                val_esc = html_escape(str(row.get("valor_display") or "Não informado"))
                sc = row.get("score_aderencia")
                ad_str = f"{sc:.0f}%" if isinstance(sc, (int, float)) else "Não calculada"
                blips.append(
                    f'<g class="bl" data-b="{b_code}" data-a="{a_code}" data-blip="{id_reg}" data-open-id="{id_reg}" '
                    f'data-c="{html_escape(u)}" data-tip-title="{tit_esc}" data-tip-fin="{fin_esc}" '
                    f'data-tip-unit="{html_escape(unit_display_name(u))}" data-tip-abr="{abr_esc}" '
                    f'data-tip-prazo="{prazo_str} ({dias_lbl})" data-tip-val="{val_esc}" data-tip-ad="{ad_str}" '
                    f'style="--d:{delay}s"><circle class="halo" cx="{x:.2f}" cy="{y:.2f}" r="6.5" fill="{col}"/>'
                    f'{_radar_marker_svg(row.get("abrangencia_nivel") or "Brasil", x, y, 6.5, col)}</g>'
                )

    labels_html = []
    for i, u in enumerate(ECO_ORDER, start=1):
        a = (i - 0.5) * SP
        rad = math.radians(a)
        rl = R + 44
        x = C + rl * math.sin(rad)
        y = C - rl * math.cos(rad)
        # Evita sobreposição horizontal de rótulos largos próximos ao topo (0°) e à base (180°)
        if abs(math.cos(rad)) > 0.82:
            x += 36 if math.sin(rad) >= 0 else -36
        cnt = counts[u]
        labels_html.append(
            f'<div class="rlab {"" if cnt > 0 else "z"}" data-radar-unit="{html_escape(u)}" style="left:{x / 6:.2f}%;top:{y / 6:.2f}%" '
            f'title="{html_escape(unit_display_name(u))}: {cnt} oportunidade(s) aberta(s) aderente(s)">'
            f'{unit_icon_html(u)}{html_escape(UNIT_META[u]["short"])}<b>{format_br_number(cnt)}</b></div>'
        )

    return (
        f'<svg viewBox="0 0 600 600" role="img" aria-label="Qfunding de oportunidades abertas por campus e prazo">'
        f'<defs><radialGradient id="rbg" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="#0b3f8f"/><stop offset="1" stop-color="#062456"/></radialGradient></defs>'
        f'<circle cx="{C}" cy="{C}" r="{R}" fill="url(#rbg)"/>'
        f'{"".join(rings)}{"".join(spokes)}{ring_labels}{sweep_svg}{"".join(blips)}</svg>{"".join(labels_html)}'
    )


def build_chamadas_abertas_html(open_elig_rows: list[dict[str, Any]], vf_band: str = "", vf_abr: str = "") -> str:
    bands = [
        {"k": "u", "label": "Urgente · menos de 15 dias", "color": "#ff9f43"},
        {"k": "m", "label": "Próximo · 15 a 45 dias", "color": "#2aa8f2"},
        {"k": "l", "label": "Planejável · mais de 45 dias", "color": "#3ecf8e"},
    ]
    if vf_band:
        bands = [b for b in bands if b["k"] == vf_band]

    eligible = []
    for row in open_elig_rows:
        dias = deadline_days_remaining(row.get("data_limite"))
        band = deadline_band(row.get("data_limite"), row.get("derived_status"))
        abr_nivel = row.get("abrangencia_nivel") or "Brasil"
        abr_code = "BA" if abr_nivel == "Bahia" else ("BR" if abr_nivel == "Brasil" else "INT")
        if dias is not None and dias >= 0 and band in {"u", "m", "l"}:
            if (not vf_band or band == vf_band) and (not vf_abr or abr_code == vf_abr):
                eligible.append((row, dias, band))

    parts = []
    for b in bands:
        items = [it for it in eligible if it[2] == b["k"]]
        items.sort(key=lambda it: it[1])
        is_open = (b["k"] == "u") or bool(vf_band)
        if not items:
            rows_html = '<div class="em">Nenhuma chamada nesta faixa com os filtros atuais.</div>'
        else:
            row_chunks = []
            for row, d, _ in items:
                id_reg = html_escape(str(row.get("id_registro") or ""))
                tit_esc = html_escape(str(row.get("titulo") or ""))
                fin_esc = html_escape(str(row.get("entidade_std") or ""))
                prazo_str = format_date_ddmmyyyy(row.get("data_limite"))
                val_str = html_escape(str(row.get("valor_display") or "Não informado"))
                dd_cls = "dd u" if d < 15 else "dd"
                dd_txt = "hoje" if d == 0 else f"{d} d"
                row_chunks.append(
                    f'<div class="pz" data-open-id="{id_reg}" data-pz="{id_reg}">'
                    f'<div><div class="tt">{tit_esc}</div><div class="ms">{fin_esc} · prazo {prazo_str} · {val_str}</div></div>'
                    f'<div class="rt"><span class="{dd_cls}">{dd_txt}</span><button type="button" class="cons" data-open-id="{id_reg}">Consultar</button></div></div>'
                )
            rows_html = "".join(row_chunks)
        parts.append(
            f'<div class="pg2 {"op" if is_open else ""}"><button type="button" data-pg-toggle="{b["k"]}">'
            f'<span><i class="d" style="background:{b["color"]}"></i>{b["label"]} ({format_br_number(len(items))})</span>'
            f'<i class="fa-solid fa-chevron-down cv"></i></button><div class="bd">{rows_html}</div></div>'
        )
    return "".join(parts)


def build_detail_drawer_html(row: dict[str, Any] | None, is_tracked: bool = False) -> str:
    if not row:
        return "<p>Oportunidade não encontrada.</p>"
    st = row.get("derived_status") or "desconhecido"
    st_lbl = status_display_label(st)
    st_cls = "ab" if st in {"aberto", "encerrando"} else ("en" if st == "encerrado" else "n")

    sc = row.get("score_aderencia")
    niv = v12_adherence_level(sc, row.get("aderencia_nivel"))
    tg_c = {"Muito alta": "ma", "Alta": "a", "Média": "m", "Baixa": "b"}.get(niv, "n")
    bar_col = {"Muito alta": "#0b2a5b", "Alta": "#0b2a5b", "Média": "#2f5fb3"}.get(niv, "#9ca3af")
    if isinstance(sc, (int, float)):
        pct = min(100, max(0, float(sc)))
        ader_html = f'<div class="abar"><b>{pct:.0f}%</b><div class="t"><i style="width:{pct:.0f}%;background:{bar_col}"></i></div><span class="tg {tg_c}">{niv.upper()}</span></div>'
    else:
        ader_html = f'<span class="tg {tg_c}">{niv.upper()}</span>'

    inel_badge = '<span class="tg" style="background:#fde8e8;color:#991b1b">Não elegível</span>' if not row.get("elegivel", True) else ""
    units = row.get("eco_units") or []
    if units:
        campi_html = '<div class="camp">' + "".join(f'<span>{unit_icon_html(u)}{html_escape(unit_display_name(u))}</span>' for u in units) + "</div>"
    else:
        campi_html = '<div class="v na">Nenhum campus identificado pela busca de aderência</div>'

    cond = str(row.get("condicao_participacao") or "").strip()
    cond_html = f'<div style="grid-column:1/3"><div class="k">Condição de participação</div><div class="v">{html_escape(cond)}</div></div>' if cond else ""

    obj = str(row.get("objeto_display") or "").strip()
    if obj:
        obj_html = f'<div class="k" style="font-size:10px;font-weight:700;color:#6b7280;margin-top:10px">OBJETO DE FINANCIAMENTO</div><p style="margin:4px 0 14px;line-height:1.5;color:#1f2937">{html_escape(obj)}</p>'
    else:
        obj_html = '<div class="k" style="font-size:10px;font-weight:700;color:#6b7280;margin-top:10px">OBJETO DE FINANCIAMENTO</div><p class="na" style="margin:4px 0 14px">Não informado</p>'

    eff_url = str(row.get("link_detalhe") or row.get("link_origem") or "").strip()
    if str(row.get("validacao_motivo") or "").strip() == "link_indisponivel":
        open_btn = '<button type="button" class="b" disabled title="Link oficial indisponível ou fora do ar"><i class="fa-solid fa-link-slash"></i> Link indisponível</button>'
    elif re.match(r"^https?://", eff_url, re.IGNORECASE):
        open_btn = f'<a class="b p" href="{html_escape(eff_url)}" target="_blank" rel="noopener" style="text-decoration:none"><i class="fa-solid fa-arrow-up-right-from-square"></i>Abrir edital</a>'
    else:
        open_btn = '<button type="button" class="b" disabled>Link indisponível</button>'

    id_reg = html_escape(str(row.get("id_registro") or ""))
    star_btn = f'<button type="button" class="b {"on" if is_tracked else ""}" data-toggle-star="{id_reg}">{"★ Acompanhando" if is_tracked else "☆ Acompanhar"}</button>'
    prazo_dl = parse_date_safe(row.get("data_limite"))
    prazo_tipo = str(row.get("prazo_tipo") or "").strip().lower()
    is_fc = prazo_tipo == "continuo" or bool(row.get("fluxo_continuo"))
    prox_corte_fmt = format_date_ddmmyyyy(row.get("proximo_corte")) if row.get("proximo_corte") else ""
    if prazo_dl is not None:
        prazo_txt = format_date_ddmmyyyy(row.get("data_limite"))
    elif is_fc:
        prazo_txt = f"Fluxo contínuo (próx. corte: {prox_corte_fmt})" if prox_corte_fmt and prox_corte_fmt != "Não informado" else "Fluxo contínuo"
    else:
        prazo_txt = "Não informado"
    prazo_trecho = str(row.get("prazo_trecho") or "").strip()
    prazo_sub = f'<div class="small text-muted" style="margin-top:2px">Trecho: “{html_escape(prazo_trecho[:180])}”</div>' if prazo_trecho else ""

    ai_flags_raw = row.get("campos_inferidos_ia")
    ai_note = ""
    if ai_flags_raw:
        try:
            ai_d = json.loads(ai_flags_raw) if isinstance(ai_flags_raw, str) else (ai_flags_raw if isinstance(ai_flags_raw, dict) else {})
            if any(ai_d.get(k) for k in ("valor_ia", "resumo_ia", "prazo_ia")):
                ai_note = '<div class="small text-muted" style="margin-top:6px"><i class="fa-solid fa-wand-magic-sparkles"></i> Campos complementares extraídos com apoio de IA a partir do documento oficial.</div>'
        except Exception:
            pass

    tipo_txt = str(row.get("tipo_oportunidade") or "").strip() or "Não informado"
    val_disp = str(row.get("valor_display") or "Não informado")
    val_orig = str(row.get("valor_original_display") or "").strip()
    fx_d = format_date_ddmmyyyy(row.get("fx_date")) if row.get("fx_date") else ""
    val_sub = f'<div class="small text-muted">Original: {html_escape(val_orig)}' + (f" · câmbio {fx_d}" if fx_d and fx_d != "Não informado" else "") + "</div>" if val_orig else ""

    return (
        f'<h3>{html_escape(str(row.get("titulo") or ""))}</h3>'
        f'<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:8px 0 12px"><span class="tg {st_cls}">{html_escape(st_lbl)}</span>{ader_html}{inel_badge}</div>'
        f'<div class="dg">'
        f'<div><div class="k">Instituição financiadora</div><div class="v">{html_escape(str(row.get("entidade_std") or ""))}</div></div>'
        f'<div><div class="k">Tipo de oportunidade</div><div class="v">{html_escape(tipo_txt)}</div></div>'
        f'<div><div class="k">Abrangência</div><div class="v">{html_escape(str(row.get("abrangencia_display") or ""))}</div></div>'
        f'<div><div class="k">Prazo de inscrição</div><div class="v">{html_escape(prazo_txt)}{prazo_sub}</div></div>'
        f'<div><div class="k">Valor</div><div class="v {"na" if val_disp == "Não informado" else ""}">{html_escape(val_disp)}{val_sub}</div></div>'
        f'<div><div class="k">Categoria de pesquisa</div><div class="v">{html_escape(str(row.get("categoria_pesquisa") or ""))}</div></div>'
        f'<div style="grid-column:1/3"><div class="k">Campi aderentes à chamada</div>{campi_html}</div>'
        f'{cond_html}</div>{obj_html}{ai_note}'
        f'<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">{star_btn}{open_btn}</div>'
    )
