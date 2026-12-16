"""Testes unitários para normalização, busca booleana AST e trim para IA."""
from app.domain.text_search import (
    apply_boolean_search,
    build_advanced_query,
    evaluate_boolean_ast,
    normalize_text,
    parse_boolean_query,
    trim_for_ai,
)


def test_normalize_and_boolean_ast():
    assert normalize_text("Inovação & Quântica") == "inovacao & quantica"
    ast = parse_boolean_query('(aeroespacial OR "satelite") AND NOT licitacao')
    assert evaluate_boolean_ast(ast, normalize_text("Chamada aeroespacial de pesquisa"))
    assert not evaluate_boolean_ast(ast, normalize_text("Licitacao aeroespacial"))


def test_apply_boolean_search_and_advanced_query():
    rows = [
        {"titulo": "Edital de Computação Quântica", "descricao_resumida": "CNPq", "palavras_chave": ""},
        {"titulo": "Pregão de Material de Limpeza", "descricao_resumida": "Geral", "palavras_chave": ""},
    ]
    hits = apply_boolean_search(rows, '("computacao quantica" OR quantum) AND edital')
    assert len(hits) == 1
    assert "computacao quantica" in hits[0]["matched_terms"]

    q = build_advanced_query(required_terms="edital", optional_terms="mar;naval", exclude_terms="pregao")
    assert "AND" in q and "OR" in q and "NOT pregao" in q


def test_trim_for_ai_keeps_tail_deadline():
    long_txt = ("A" * 5000) + " prazo limite submissao 2026-12-31 " + ("B" * 6000)
    trimmed = trim_for_ai(long_txt, max_chars=7000)
    assert len(trimmed) <= 7000
    assert "2026-12-31" in trimmed
