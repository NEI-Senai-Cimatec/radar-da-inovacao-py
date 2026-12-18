"""Testes de integração da API FastAPI e proteção RBAC das rotas."""
from fastapi.testclient import TestClient

import app as main_app
from app.routes.deps import get_current_user


def test_fastapi_routes_and_auth():
    client = TestClient(main_app.app)
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "QFUNDING" in r_home.text
    assert "Núcleo de" in r_home.text

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    # Sem sessão -> 401
    assert client.get("/api/bootstrap").status_code == 401

    # Com usuário Leitor -> acessa bootstrap/query, bloqueado em dev (403)
    main_app.app.dependency_overrides[get_current_user] = lambda: {
        "id": "u1",
        "email": "leitor@fieb.org.br",
        "cargo": "leitor",
        "role_label": "Leitor / Pesquisador",
        "is_dev_diretoria": False,
        "is_developer": False,
        "access_token": "tok",
    }
    try:
        r_boot = client.get("/api/bootstrap")
        assert r_boot.status_code == 200
        assert "overview" in r_boot.json()

        r_q = client.post("/api/opportunities/query", json={"filter_status": ""})
        assert r_q.status_code == 200
        q_json = r_q.json()
        assert "rows" in q_json
        assert "valor_total_display" in q_json["kpis"]

        assert client.get("/api/eventos").status_code == 200
        assert client.get("/api/dev/editais").status_code == 403
        assert client.get("/api/dev/eventos").status_code == 403

        # Com usuário Desenvolvedor -> CRUD de eventos
        main_app.app.dependency_overrides[get_current_user] = lambda: {
            "id": "dev1",
            "email": "dev@fbter.org.br",
            "cargo": "desenvolvedor",
            "role_label": "Desenvolvedores",
            "is_dev_diretoria": True,
            "is_developer": True,
            "access_token": "tok",
        }
        r_ev_create = client.post("/api/dev/eventos", json={"nome": "Congresso Teste", "sigla": "CT26"})
        assert r_ev_create.status_code == 200
        ev_id = r_ev_create.json()["id"]
        assert ev_id > 0
        assert any(e["id"] == ev_id for e in client.get("/api/dev/eventos").json()["items"])
        assert client.post("/api/dev/eventos", json={"id": ev_id, "nome": "Congresso Teste Editado"}).status_code == 200
        assert client.delete(f"/api/dev/eventos/{ev_id}").status_code == 200

        # Detail endpoint fallback via id_aliases and direct DB lookup
        r_det_test = client.post("/api/opportunities/query", json={"filter_status": ""}).json()["rows"]
        if r_det_test:
            target_id = r_det_test[0]["id_registro"]
            assert client.get(f"/api/detail/{target_id}").status_code == 200
            from app.db import get_db
            db = get_db()
            db.execute(
                "INSERT OR REPLACE INTO id_aliases (id_antigo, id_novo, canonical_id, motivo, criado_em) VALUES (?, ?, ?, ?, ?)",
                ["legacy_dup_id_test", target_id, target_id, "test", "2026-12-18"],
            )
            r_alias = client.get("/api/detail/legacy_dup_id_test")
            assert r_alias.status_code == 200
            assert r_alias.json()["id_registro"] == target_id
            db.execute("DELETE FROM id_aliases WHERE id_antigo = ?", ["legacy_dup_id_test"])
    finally:
        main_app.app.dependency_overrides.clear()
