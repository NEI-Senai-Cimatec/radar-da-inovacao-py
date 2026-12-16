"""Testes de RBAC e normalização de cargos."""
from app.auth.rbac import canonical_role, resolve_user_role, role_display_name, role_has_full_access, role_is_developer


def test_rbac_roles():
    assert canonical_role("Superintendência") == "superintendencia"
    assert canonical_role("Desenvolvedores") == "desenvolvedor"
    assert canonical_role("Diretor") == "diretoria"
    assert canonical_role("Pesquisador") == "leitor"

    assert role_has_full_access("superintendencia") is True
    assert role_is_developer("superintendencia") is False
    assert role_is_developer("desenvolvedor") is True
    assert role_display_name("diretoria") == "Diretoria"

    u = {"email": "alguem@fieb.org.br", "cargo": "desenvolvedor"}
    assert resolve_user_role(u) == "desenvolvedor"
