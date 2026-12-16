# Radar da Inovação (Python / FastAPI)

Plataforma piloto de prospecção de oportunidades de financiamento de atividades acadêmicas e de colaboração internacional em projetos de pesquisa para o ecossistema **SENAI CIMATEC** — desenvolvida pelo **Núcleo de Economia Industrial (NEI)**.

Esta versão é a migração integral e modularizada em **Python + FastAPI + Jinja2** do portal originalmente construído em R/Shiny.

## Arquitetura Modular

- `app.py`: entrypoint fino da aplicação ASGI (`uvicorn app:app`).
- `app/config.py`: variáveis de ambiente (`.env`) e caminhos centrais.
- `app/db/`: conexão unificada **SQLite + PostgreSQL (`DATABASE_URL`)**, catálogo das 45 fontes e repositório CRUD.
- `app/auth/`: cliente REST Supabase GoTrue/PostgREST e controle de acesso RBAC (`diretoria`, `superintendencia`, `desenvolvedor`, `leitor`).
- `app/domain/`: parser booleano AST, cronogramas/retificações, motor único de status operacional, validação de escopo, saneamento e pontuação de aderência por núcleo com cache/regex unificada.
- `app/services/`: cliente de IA multi-provedor com circuit breaker, pipeline de enriquecimento v3, geração de relatórios (`DOCX`/`PDF` institucional, `XLSX`, `CSV`), boletins v12 e agendador semanal automático.
- `app/collectors/`: camada compartilhada de transporte (`httpx`, `curl_cffi`, `Playwright`, `PyMuPDF`) e coletores separados por origem em `app/collectors/sources/`.
- `app/routes/` & `app/templates/components/`: rotas REST separadas por domínio e componentes HTML parciais integrados à interface v12 (`static/radar_ui.css`, `static/radar_ui.js`, `static/radar_api_bridge.js`).

## Execução Local

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8765
```

## Testes

```bash
pytest -q
```
