"""Testes de integração da API FastAPI e proteção RBAC das rotas."""
from fastapi.testclient import TestClient

import app as main_app
from app.routes.deps import get_current_user


def test_fastapi_routes_and_auth():
    client = TestClient(main_app.app)
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "RADAR DA INOVAÇÃO" in r_home.text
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
        assert "rows" in r_q.json()

        assert client.get("/api/dev/editais").status_code == 403
    finally:
        main_app.app.dependency_overrides.clear()
