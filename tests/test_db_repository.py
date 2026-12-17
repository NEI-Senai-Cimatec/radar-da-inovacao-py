"""Testes de banco SQLite: init, seeds, categorias, upsert e delete."""
from pathlib import Path

from app.db.connection import Database, prepare_pg_sql
from app.db.repository import add_user_category, delete_opportunity_by_id, delete_user_category, get_user_categories, read_app_data, upsert_opportunities
from app.db.schema import init_database


def test_sqlite_lifecycle_and_crud(tmp_path: Path):
    db = Database(db_path=str(tmp_path / "test.sqlite"), database_url="")
    init_database(db)
    data = read_app_data(db)
    assert len(data["sources"]) >= 40
    assert len(data["saved_searches"]) >= 2

    res = upsert_opportunities(db, [{
        "id_registro": "manual_test_1",
        "entidade": "CNPq",
        "pais_origem": "Brasil",
        "titulo": "Chamada Teste Quântica",
        "validacao_status": "validado",
        "validacao_motivo": "manual:test",
        "link_detalhe": "https://www.gov.br/cnpq",
    }])
    assert res["inserted"] == 1
    assert delete_opportunity_by_id(db, "manual_test_1") is True

    assert add_user_category(db, "oportunidade", "Subvenção Teste", criado_por="dev@fieb.org.br") is True
    assert any(c["nome"] == "Subvenção Teste" for c in get_user_categories(db))
    assert delete_user_category(db, "oportunidade", "Subvenção Teste") is True


def test_prepare_pg_sql_escapes_percent_in_literals():
    sql = "SELECT * FROM oportunidades WHERE validacao_motivo LIKE 'manual:%' AND id_registro = :id_registro"
    pg_sql, _ = prepare_pg_sql(sql)
    assert "'manual:%%'" in pg_sql
    assert "%(id_registro)s" in pg_sql
