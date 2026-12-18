"""Schema, catálogo das 45 fontes, migrações e seeds idempotentes."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.domain.adherence import CIMATEC_INSTITUTIONAL_AREAS, CIMATEC_INSTITUTIONAL_KEYWORDS
from app.domain.units import CAMPUS_SEARCH_QUERIES

SOURCE_CATALOG: list[dict[str, str]] = [
    {"id_fonte": "cnpq", "nome_fonte": "Conselho Nacional de Desenvolvimento Científico e Tecnológico", "sigla": "CNPq", "pais": "Brasil", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.gov.br/cnpq/pt-br", "url_oportunidades": "https://www.gov.br/cnpq/pt-br/chamadas/abertas-para-submissao", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Portal gov.br com chamadas abertas e links para detalhes."},
    {"id_fonte": "capes", "nome_fonte": "Coordenação de Aperfeiçoamento de Pessoal de Nível Superior", "sigla": "CAPES", "pais": "Brasil", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.gov.br/capes/pt-br", "url_oportunidades": "https://www.gov.br/capes/pt-br/assuntos/editais-e-resultados-capes", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Página de editais e resultados."},
    {"id_fonte": "finep", "nome_fonte": "Financiadora de Estudos e Projetos", "sigla": "FINEP", "pais": "Brasil", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.finep.gov.br/", "url_oportunidades": "https://www.finep.gov.br/o/c/chamadapublicas?sort=dataDePublicacao:desc&pageSize=250", "metodo_coleta": "api_json", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "API REST pública Liferay Headless Delivery."},
    {"id_fonte": "fapesb", "nome_fonte": "Fundação de Amparo à Pesquisa do Estado da Bahia", "sigla": "FAPESB", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://www.ba.gov.br/fapesb/", "url_oportunidades": "https://www.ba.gov.br/fapesb/editais/all/Abertos", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Editais e chamadas da FAPESB."},
    {"id_fonte": "secti_bahia", "nome_fonte": "Secretaria de Ciência, Tecnologia e Inovação do Estado da Bahia", "sigla": "SECTI-BA", "pais": "Brasil", "categoria": "secretaria estadual de CT&I", "tipo_financiador": "governo estadual", "url_principal": "https://www.ba.gov.br/secti/", "url_oportunidades": "https://www.ba.gov.br/secti/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Portal oficial Drupal da SECTI Bahia."},
    {"id_fonte": "horizon_europe", "nome_fonte": "Horizon Europe", "sigla": "HEU", "pais": "União Europeia", "categoria": "programa multilateral", "tipo_financiador": "união supranacional", "url_principal": "https://research-and-innovation.ec.europa.eu/", "url_oportunidades": "https://api.tech.ec.europa.eu/search-api/prod/rest/search?apiKey=SEDIA", "metodo_coleta": "api_json", "idioma": "en", "periodicidade_atualizacao": "diária", "observacoes": "API REST pública EU F&T Portal."},
    {"id_fonte": "erc", "nome_fonte": "European Research Council", "sigla": "ERC", "pais": "União Europeia", "categoria": "agência internacional", "tipo_financiador": "união supranacional", "url_principal": "https://erc.europa.eu/", "url_oportunidades": "https://api.tech.ec.europa.eu/search-api/prod/rest/search?apiKey=SEDIA&text=ERC", "metodo_coleta": "api_json", "idioma": "en", "periodicidade_atualizacao": "diária", "observacoes": "API REST pública EU F&T Portal."},
    {"id_fonte": "sigitec", "nome_fonte": "Petrobras SIGITEC - Conexões para Inovação (Cooperações Tecnológicas)", "sigla": "PETROBRAS", "pais": "Brasil", "categoria": "empresa estatal", "tipo_financiador": "empresa pública", "url_principal": "https://conexoes-inovacao.petrobras.com.br", "url_oportunidades": "https://conexoes-inovacao.petrobras.com.br/conexoesinovacao/s/cooperacoes-tecnologicas?language=pt_BR", "metodo_coleta": "api_json", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Portal Conexões para Inovação (Salesforce Aura + SIGITEC)."},
    {"id_fonte": "undp", "nome_fonte": "United Nations Development Programme - Brasil", "sigla": "UNDP", "pais": "Brasil", "categoria": "agência internacional", "tipo_financiador": "organização multilateral", "url_principal": "https://www.undp.org/pt/brazil", "url_oportunidades": "https://www.undp.org/pt/brazil/licitacoes", "metodo_coleta": "api_json", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "UNDP Procurement Notices Brasil."},
    {"id_fonte": "embrapii", "nome_fonte": "Empresa Brasileira de Pesquisa e Inovação Industrial", "sigla": "EMBRAPII", "pais": "Brasil", "categoria": "empresa estatal", "tipo_financiador": "empresa pública", "url_principal": "https://embrapii.org.br", "url_oportunidades": "https://embrapii.org.br/transparencia/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Chamadas públicas EMBRAPII."},
    {"id_fonte": "daad", "nome_fonte": "Deutscher Akademischer Austauschdienst - Brasil", "sigla": "DAAD", "pais": "Alemanha", "categoria": "agência internacional", "tipo_financiador": "organização internacional", "url_principal": "https://www.daad-brasil.org/pt/", "url_oportunidades": "https://www.daad-brasil.org/pt/bolsas/busca/", "metodo_coleta": "hybrid", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Bolsas DAAD Brasil (JSON + HTML detalhe)."},
    {"id_fonte": "quantum", "nome_fonte": "EU Quantum Technologies - Calls for Proposals", "sigla": "QUANTUM", "pais": "União Europeia", "categoria": "programa temático", "tipo_financiador": "união supranacional", "url_principal": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/", "url_oportunidades": "https://api.tech.ec.europa.eu/search-api/prod/rest/search?apiKey=SEDIA&text=quantum", "metodo_coleta": "api_json", "idioma": "en", "periodicidade_atualizacao": "diária", "observacoes": "API REST EU F&T Portal."},
    {"id_fonte": "humboldt", "nome_fonte": "Alexander von Humboldt Foundation", "sigla": "HUMBOLDT", "pais": "Alemanha", "categoria": "fundação privada", "tipo_financiador": "fundação", "url_principal": "https://www.humboldt-foundation.de/en/", "url_oportunidades": "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/programmes-a-to-z", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Bolsas e prêmios Alexander von Humboldt."},
    {"id_fonte": "grants_gov", "nome_fonte": "Grants.gov - U.S. Department of State", "sigla": "Grants.gov", "pais": "Estados Unidos", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.grants.gov/", "url_oportunidades": "https://simpler.grants.gov/search", "metodo_coleta": "hybrid", "idioma": "en", "periodicidade_atualizacao": "diária", "observacoes": "Simpler Grants.gov API + HTML."},
    {"id_fonte": "doe_ascr", "nome_fonte": "DOE Advanced Scientific Computing Research", "sigla": "DOE ASCR", "pais": "Estados Unidos", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://science.energy.gov/ascr/", "url_oportunidades": "https://science.osti.gov/ascr/Funding-Opportunities", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "semanal", "observacoes": "HPC, quantum computing, AI for Science."},
    {"id_fonte": "nsf_international", "nome_fonte": "NSF Office of International Science and Engineering", "sigla": "NSF OISE", "pais": "Estados Unidos", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.nsf.gov/oise", "url_oportunidades": "https://www.nsf.gov/oise/international-collaborations", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Colaboração internacional NSF."},
    {"id_fonte": "nsf_qise", "nome_fonte": "NSF QISE International Collaboration Supplements", "sigla": "NSF QISE", "pais": "Estados Unidos", "categoria": "programa temático", "tipo_financiador": "governo federal", "url_principal": "https://www.nsf.gov/", "url_oportunidades": "https://www.nsf.gov/funding/opportunities/dcl-international-collaboration-supplements-quantum-information", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Supplements NSF em Quantum Information Science & Engineering."},
    {"id_fonte": "nsf_cise", "nome_fonte": "NSF Directorate for Computer and Information Science and Engineering", "sigla": "NSF CISE", "pais": "Estados Unidos", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.nsf.gov/cise", "url_oportunidades": "https://www.nsf.gov/funding/find-by-directorate", "metodo_coleta": "hybrid", "idioma": "en", "periodicidade_atualizacao": "semanal", "observacoes": "Computação, AI, cybersecurity, HPC."},
    {"id_fonte": "doe_quantum_genesis", "nome_fonte": "DOE Quantum Genesis Initiative", "sigla": "DOE Quantum Genesis", "pais": "Estados Unidos", "categoria": "iniciativa estratégica", "tipo_financiador": "governo federal", "url_principal": "https://www.energy.gov/science", "url_oportunidades": "https://www.energy.gov/science/articles/energy-department-announces-initiative-create-and-deploy-worlds-first", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Iniciativa fault-tolerant quantum computer."},
    {"id_fonte": "doe_genesis", "nome_fonte": "DOE Genesis Mission", "sigla": "DOE Genesis", "pais": "Estados Unidos", "categoria": "iniciativa estratégica", "tipo_financiador": "governo federal", "url_principal": "https://www.energy.gov/genesis", "url_oportunidades": "https://www.energy.gov/genesis", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "AI + advanced computing + quantum."},
    {"id_fonte": "nsf_nqni", "nome_fonte": "NSF National Quantum Nanotechnology Infrastructure", "sigla": "NSF NQNI", "pais": "Estados Unidos", "categoria": "programa temático", "tipo_financiador": "governo federal", "url_principal": "https://www.nsf.gov/", "url_oportunidades": "https://www.nsf.gov/funding/opportunities/nqni-national-quantum-nanotechnology-infrastructure/nsf26-505/solicitation", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Rede nacional de infraestrutura quântica NSF."},
    {"id_fonte": "darpa_quantum_benchmarking", "nome_fonte": "DARPA Quantum Benchmarking Initiative", "sigla": "DARPA QBI", "pais": "Estados Unidos", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.darpa.mil/", "url_oportunidades": "https://www.darpa.mil/research/programs/quantum-benchmarking-initiative", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Benchmarking de arquiteturas quânticas DARPA."},
    {"id_fonte": "aeb", "nome_fonte": "Agência Espacial Brasileira", "sigla": "AEB", "pais": "Brasil", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.gov.br/aeb/pt-br", "url_oportunidades": "https://www.gov.br/aeb/pt-br/acesso-a-informacao/concurso-e-processos-seletivos", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Processos seletivos AEB."},
    {"id_fonte": "finep_aero", "nome_fonte": "FINEP Aeroespacial e Defesa", "sigla": "FINEP Aero", "pais": "Brasil", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.finep.gov.br/", "url_oportunidades": "https://www.finep.gov.br/oportunidades", "metodo_coleta": "api_json", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Subvenção FINEP Aeroespacial e Defesa."},
    {"id_fonte": "fab_dcta", "nome_fonte": "Departamento de Ciência e Tecnologia Aeroespacial - FAB", "sigla": "DCTA/FAB", "pais": "Brasil", "categoria": "agência de defesa", "tipo_financiador": "governo federal", "url_principal": "https://www.dcta.fab.mil.br/", "url_oportunidades": "https://ieav.dcta.mil.br/index.php/editais", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Chamadas públicas IEAv/DCTA."},
    {"id_fonte": "bnb_fundeci", "nome_fonte": "Banco do Nordeste - FUNDECI", "sigla": "BNB FUNDECI", "pais": "Brasil", "categoria": "banco de desenvolvimento", "tipo_financiador": "banco público", "url_principal": "https://www.bnb.gov.br/", "url_oportunidades": "https://www.bnb.gov.br/fundeci/editais", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais de seleção de projetos Fundeci."},
    {"id_fonte": "codevasf", "nome_fonte": "Companhia de Desenvolvimento dos Vales do São Francisco e do Parnaíba", "sigla": "CODEVASF", "pais": "Brasil", "categoria": "empresa pública federal", "tipo_financiador": "governo federal", "url_principal": "https://www.codevasf.gov.br/", "url_oportunidades": "https://www.codevasf.gov.br/acesso-a-informacao/licitacoes-e-editais", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "mensal", "observacoes": "Inovação agrícola, irrigação e bioeconomia."},
    {"id_fonte": "embrapa", "nome_fonte": "Empresa Brasileira de Pesquisa Agropecuária & MAPA", "sigla": "EMBRAPA/MAPA", "pais": "Brasil", "categoria": "empresa pública de pesquisa", "tipo_financiador": "governo federal", "url_principal": "https://www.embrapa.br/", "url_oportunidades": "https://www.embrapa.br/acessoainformacao/editais", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Editais EMBRAPA."},
    {"id_fonte": "sudene", "nome_fonte": "Superintendência do Desenvolvimento do Nordeste", "sigla": "SUDENE", "pais": "Brasil", "categoria": "agência de desenvolvimento regional", "tipo_financiador": "governo federal", "url_principal": "https://www.gov.br/sudene/pt-br", "url_oportunidades": "https://www.gov.br/sudene/pt-br/assuntos/prdne", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "mensal", "observacoes": "Chamadas PRDNE SUDENE."},
    {"id_fonte": "neh", "nome_fonte": "National Endowment for the Humanities", "sigla": "NEH", "pais": "Estados Unidos", "categoria": "agência pública nacional", "tipo_financiador": "governo federal", "url_principal": "https://www.neh.gov/", "url_oportunidades": "https://www.neh.gov/grants", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "semanal", "observacoes": "Humanidades digitais e inovação cultural."},
    {"id_fonte": "bndes", "nome_fonte": "Banco Nacional de Desenvolvimento Econômico e Social", "sigla": "BNDES", "pais": "Brasil", "categoria": "banco de desenvolvimento", "tipo_financiador": "banco público", "url_principal": "https://www.bndes.gov.br/", "url_oportunidades": "https://www.bndes.gov.br/wps/portal/site/home/transparencia/licitacoes-contratos/licitacoes/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Chamadas públicas CPSI BNDES."},
    {"id_fonte": "esa_solutions", "nome_fonte": "ESA Space Solutions - European Space Agency", "sigla": "ESA Solutions", "pais": "Europa", "categoria": "agência espacial internacional", "tipo_financiador": "organização multilateral", "url_principal": "https://business.esa.int/", "url_oportunidades": "https://business.esa.int/funding", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "semanal", "observacoes": "Chamadas abertas ESA Space Solutions."},
    {"id_fonte": "nasa_sbir", "nome_fonte": "NASA Small Business Innovation Research / STTR", "sigla": "NASA SBIR", "pais": "Estados Unidos", "categoria": "agência espacial", "tipo_financiador": "governo federal", "url_principal": "https://sbir.nasa.gov/", "url_oportunidades": "https://sbir.nasa.gov/solicitations", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "mensal", "observacoes": "Solicitations NASA SBIR/STTR."},
    {"id_fonte": "facepe", "nome_fonte": "Fundação de Amparo à Ciência e Tecnologia de Pernambuco", "sigla": "FACEPE", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://www.facepe.br/", "url_oportunidades": "https://www.facepe.br/editais/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais de P&D e inovação da FACEPE."},
    {"id_fonte": "funcap", "nome_fonte": "Fundação Cearense de Apoio ao Desenvolvimento Científico e Tecnológico", "sigla": "FUNCAP", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://www.ce.gov.br/funcap/", "url_oportunidades": "https://montenegro.funcap.ce.gov.br/sugba/editais-site-wordpress/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais FUNCAP Montenegro."},
    {"id_fonte": "fapeal", "nome_fonte": "Fundação de Amparo à Pesquisa do Estado de Alagoas", "sigla": "FAPEAL", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://fapeal.br/", "url_oportunidades": "https://fapeal.br/editais/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "mensal", "observacoes": "Editais FAPEAL."},
    {"id_fonte": "fapema", "nome_fonte": "Fundação de Amparo à Pesquisa e ao Desenvolvimento Científico e Tecnológico do Maranhão", "sigla": "FAPEMA", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://www.fapema.br/", "url_oportunidades": "https://www.fapema.br/editais/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "mensal", "observacoes": "Editais FAPEMA."},
    {"id_fonte": "transferegov", "nome_fonte": "Portal Transferegov.br - Convênios e Programas Federais", "sigla": "Transferegov", "pais": "Brasil", "categoria": "portal federal de convênios", "tipo_financiador": "governo federal", "url_principal": "https://www.gov.br/transferegov/pt-br", "url_oportunidades": "https://www.gov.br/transferegov/pt-br", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Portal federal Transferegov."},
    {"id_fonte": "bnb_hubine", "nome_fonte": "Banco do Nordeste - Hub de Inovação (Hubine)", "sigla": "Hubine BNB", "pais": "Brasil", "categoria": "hub de inovação bancário", "tipo_financiador": "banco público", "url_principal": "https://www.bnb.gov.br/hub-de-inovacao", "url_oportunidades": "https://www.bnb.gov.br/hub-de-inovacao", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "mensal", "observacoes": "Seleções do Hubine BNB."},
    {"id_fonte": "sebrae", "nome_fonte": "SEBRAE Inovação & Sebraetec", "sigla": "SEBRAE", "pais": "Brasil", "categoria": "serviço social autônomo", "tipo_financiador": "sistema s", "url_principal": "https://sebrae.com.br/", "url_oportunidades": "https://sebrae.com.br/sites/PortalSebrae/canais_adicionais/conheca_editais", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais Sebrae, Sebraetec e Catalisa."},
    {"id_fonte": "softex", "nome_fonte": "Associação SOFTEX - Programas Prioritários MCTI", "sigla": "SOFTEX", "pais": "Brasil", "categoria": "organização social de ti", "tipo_financiador": "associação civil", "url_principal": "https://softex.br/", "url_oportunidades": "https://softex.br/editais/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais SOFTEX / PPI MCTI."},
    {"id_fonte": "pncp_gov", "nome_fonte": "Governo Federal - PNCP & Ministérios (MCTI, MDIC, MPOR, Defesa, Marinha)", "sigla": "PNCP Gov", "pais": "Brasil", "categoria": "portal público federal", "tipo_financiador": "governo federal", "url_principal": "https://pncp.gov.br/", "url_oportunidades": "https://pncp.gov.br/api/search/?q=inovacao&tipos_documento=edital", "metodo_coleta": "api_json", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "API REST pública PNCP."},
    {"id_fonte": "fapesp", "nome_fonte": "Fundação de Amparo à Pesquisa do Estado de São Paulo", "sigla": "FAPESP", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://fapesp.br/", "url_oportunidades": "https://fapesp.br/chamadas", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Chamadas FAPESP e PIPE."},
    {"id_fonte": "faperj", "nome_fonte": "Fundação Carlos Chagas Filho de Amparo à Pesquisa do Estado do RJ", "sigla": "FAPERJ", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://www.faperj.br/", "url_oportunidades": "https://www.faperj.br/?id=28.5.7", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "Editais FAPERJ."},
    {"id_fonte": "fapemig", "nome_fonte": "Fundação de Amparo à Pesquisa do Estado de Minas Gerais", "sigla": "FAPEMIG", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://fapemig.br/", "url_oportunidades": "https://fapemig.br/oportunidades/chamadas-e-editais", "metodo_coleta": "api_json", "idioma": "pt", "periodicidade_atualizacao": "diária", "observacoes": "API pública WP REST Chamadas e Editais FAPEMIG."},
    {"id_fonte": "fapesc", "nome_fonte": "Fundação de Amparo à Pesquisa e Inovação do Estado de Santa Catarina", "sigla": "FAPESC", "pais": "Brasil", "categoria": "fundação estadual de amparo", "tipo_financiador": "fundação pública estadual", "url_principal": "https://fapesc.sc.gov.br/", "url_oportunidades": "https://fapesc.sc.gov.br/editais/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais FAPESC."},
    {"id_fonte": "uk_pact", "nome_fonte": "UK PACT - Partnering for Accelerated Climate Transitions (UKPACKET)", "sigla": "UK PACT", "pais": "Reino Unido", "categoria": "cooperação internacional climática", "tipo_financiador": "governo estrangeiro", "url_principal": "https://www.ukpact.co.uk/", "url_oportunidades": "https://www.ukpact.co.uk/apply-now", "metodo_coleta": "html", "idioma": "en", "periodicidade_atualizacao": "semanal", "observacoes": "Chamadas e fundos UK PACT / UKPACKET (transição energética, clima e descarbonização, incluindo Brazil-UK PACT)."},
    {"id_fonte": "ics", "nome_fonte": "Instituto Clima e Sociedade (iCS)", "sigla": "iCS", "pais": "Brasil", "categoria": "instituto filantrópico climático", "tipo_financiador": "instituto privado", "url_principal": "https://climaesociedade.org/", "url_oportunidades": "https://climaesociedade.org/editais/", "metodo_coleta": "html", "idioma": "pt", "periodicidade_atualizacao": "semanal", "observacoes": "Editais e chamadas do Instituto Clima e Sociedade (transição energética, economia sustentável, IA e clima)."},
]

SQLITE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fontes_financiamento (
  id_fonte TEXT PRIMARY KEY,
  nome_fonte TEXT,
  sigla TEXT,
  pais TEXT,
  categoria TEXT,
  tipo_financiador TEXT,
  url_principal TEXT,
  url_oportunidades TEXT,
  metodo_coleta TEXT,
  idioma TEXT,
  periodicidade_atualizacao TEXT,
  observacoes TEXT
);
CREATE TABLE IF NOT EXISTS oportunidades (
  id_registro TEXT PRIMARY KEY,
  entidade TEXT,
  pais_origem TEXT,
  titulo TEXT,
  subtitulo TEXT,
  descricao_resumida TEXT,
  descricao_completa TEXT,
  tipo_oportunidade TEXT,
  modalidade TEXT,
  area_tematica TEXT,
  palavras_chave TEXT,
  elegibilidade TEXT,
  publico_alvo TEXT,
  nivel_academico TEXT,
  instituicao_financiadora TEXT,
  valor_financiado REAL,
  moeda TEXT,
  data_publicacao TEXT,
  data_abertura TEXT,
  data_limite TEXT,
  data_encerramento TEXT,
  status_oportunidade TEXT,
  link_origem TEXT,
  link_detalhe TEXT,
  link_documento_pdf TEXT,
  idioma TEXT,
  localidade TEXT,
  observacoes TEXT,
  texto_bruto TEXT,
  pagina_coletada INTEGER,
  fonte_oficial TEXT REFERENCES fontes_financiamento(id_fonte) ON DELETE SET NULL,
  data_hora_coleta TEXT,
  hash_deduplicacao TEXT UNIQUE,
  campus TEXT,
  campos_inferidos_ia TEXT,
  enrichment_status TEXT DEFAULT 'pendente',
  enrichment_model TEXT,
  enrichment_at TEXT,
  enrichment_error TEXT,
  aderencia_naval_nivel TEXT,
  aderencia_naval_justificativa TEXT,
  ideia_projeto_consorcio TEXT,
  aderencia_sertao_nivel TEXT,
  aderencia_sertao_justificativa TEXT,
  ideia_projeto_sertao TEXT,
  aderencia_aero_nivel TEXT,
  aderencia_aero_justificativa TEXT,
  ideia_projeto_aero TEXT,
  aderencia_digital_nivel TEXT,
  aderencia_digital_justificativa TEXT,
  ideia_projeto_digital TEXT,
  aderencia_park_nivel TEXT,
  aderencia_park_justificativa TEXT,
  ideia_projeto_park TEXT,
  aderencia_startups_nivel TEXT,
  aderencia_startups_justificativa TEXT,
  ideia_projeto_startups TEXT,
  status_oficial TEXT,
  fluxo_continuo INTEGER,
  id_chamada TEXT,
  tipo_escopo TEXT,
  validacao_status TEXT,
  validacao_motivo TEXT,
  validacao_evidencia TEXT,
  validacao_versao TEXT,
  validacao_em TEXT,
  proveniencia_json TEXT,
  campus_justificativa TEXT,
  valor_teto_projeto REAL,
  data_vigencia_fim TEXT,
  prazo_tipo TEXT,
  proximo_corte TEXT,
  prazo_trecho TEXT
);
CREATE TABLE IF NOT EXISTS id_aliases (
  id_antigo TEXT PRIMARY KEY,
  id_novo TEXT,
  canonical_id TEXT,
  motivo TEXT,
  criado_em TEXT
);
CREATE TABLE IF NOT EXISTS saneamento_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id TEXT,
  id_registro TEXT,
  acao TEXT,
  justificativa TEXT,
  antes_json TEXT,
  depois_json TEXT,
  criado_em TEXT,
  revertido_em TEXT
);
CREATE TABLE IF NOT EXISTS migration_flags (
  flag TEXT PRIMARY KEY,
  applied_at TEXT
);
CREATE TABLE IF NOT EXISTS buscas_salvas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nome_busca TEXT,
  query_text TEXT,
  payload_avancado TEXT,
  alerta_ativo INTEGER DEFAULT 0,
  created_at TEXT,
  last_run_at TEXT
);
CREATE TABLE IF NOT EXISTS editais_rastreados (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  id_oportunidade TEXT UNIQUE REFERENCES oportunidades(id_registro) ON DELETE RESTRICT,
  status_usuario TEXT,
  observacoes TEXT,
  tracked_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS perfil_usuario (
  id INTEGER PRIMARY KEY,
  nome_usuario TEXT,
  instituicao TEXT,
  palavras_chave_preferidas TEXT,
  areas_preferidas TEXT,
  paises_preferidos TEXT,
  financiadores_preferidos TEXT,
  tipos_oportunidade_preferidos TEXT,
  elegibilidade_preferida TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS historico_buscas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  query_text TEXT,
  filtros_json TEXT,
  executed_at TEXT
);
CREATE TABLE IF NOT EXISTS colaboradores (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nome TEXT,
  instituicao TEXT,
  pais TEXT,
  area TEXT,
  palavras_chave TEXT,
  email TEXT
);
CREATE TABLE IF NOT EXISTS logs_coleta (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fonte TEXT,
  metodo_coleta TEXT,
  status_execucao TEXT,
  mensagem TEXT,
  n_paginas INTEGER,
  n_registros INTEGER,
  url TEXT,
  data_execucao TEXT
);
CREATE TABLE IF NOT EXISTS pesquisadores_vencedores (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nome TEXT,
  email TEXT,
  instituicao TEXT,
  expertise TEXT
);
CREATE TABLE IF NOT EXISTS projetos_aprovados (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  titulo_projeto TEXT,
  pesquisador_id INTEGER REFERENCES pesquisadores_vencedores(id),
  edital_titulo TEXT,
  ano INTEGER,
  palavras_chave TEXT
);
CREATE TABLE IF NOT EXISTS metrics_coleta (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fonte TEXT,
  timestamp TEXT,
  metric_type TEXT,
  metric_value REAL,
  context TEXT
);
CREATE TABLE IF NOT EXISTS user_access_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT,
  email TEXT,
  role TEXT,
  action TEXT,
  details TEXT,
  timestamp TEXT
);
CREATE TABLE IF NOT EXISTS user_permissions (
  email TEXT PRIMARY KEY,
  role TEXT DEFAULT 'usuario',
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS categorias_usuario (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tipo TEXT NOT NULL,
  nome TEXT NOT NULL,
  criado_por TEXT,
  criado_em TEXT
);
"""

_BR_EXTRA_COLS = {
    "status_oficial": "TEXT",
    "fluxo_continuo": "INTEGER",
    "id_chamada": "TEXT",
    "tipo_escopo": "TEXT",
    "validacao_status": "TEXT",
    "validacao_motivo": "TEXT",
    "validacao_evidencia": "TEXT",
    "validacao_versao": "TEXT",
    "validacao_em": "TEXT",
    "proveniencia_json": "TEXT",
    "campus_justificativa": "TEXT",
    "valor_teto_projeto": "DOUBLE PRECISION",
    "data_vigencia_fim": "TEXT",
    "prazo_tipo": "TEXT",
    "proximo_corte": "TEXT",
    "prazo_trecho": "TEXT",
}

_ENRICHMENT_EXTRA_COLS = [
    "aderencia_naval_nivel", "aderencia_naval_justificativa", "ideia_projeto_consorcio",
    "aderencia_sertao_nivel", "aderencia_sertao_justificativa", "ideia_projeto_sertao",
    "aderencia_aero_nivel", "aderencia_aero_justificativa", "ideia_projeto_aero",
    "aderencia_digital_nivel", "aderencia_digital_justificativa", "ideia_projeto_digital",
    "aderencia_park_nivel", "aderencia_park_justificativa", "ideia_projeto_park",
    "aderencia_startups_nivel", "aderencia_startups_justificativa", "ideia_projeto_startups",
    "enrichment_status", "enrichment_model", "enrichment_at", "enrichment_error",
]


def seed_sources(db: Any) -> None:
    sql = (
        "INSERT INTO fontes_financiamento (id_fonte, nome_fonte, sigla, pais, categoria, tipo_financiador, "
        "url_principal, url_oportunidades, metodo_coleta, idioma, periodicidade_atualizacao, observacoes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id_fonte) DO UPDATE SET nome_fonte=excluded.nome_fonte, sigla=excluded.sigla, pais=excluded.pais, "
        "categoria=excluded.categoria, tipo_financiador=excluded.tipo_financiador, url_principal=excluded.url_principal, "
        "url_oportunidades=excluded.url_oportunidades, metodo_coleta=excluded.metodo_coleta, idioma=excluded.idioma, "
        "periodicidade_atualizacao=excluded.periodicidade_atualizacao, observacoes=excluded.observacoes"
    )
    with db.connect() as conn:
        cur = conn.cursor()
        for src in SOURCE_CATALOG:
            db._run_sql(
                cur,
                sql,
                [
                    src["id_fonte"], src["nome_fonte"], src["sigla"], src["pais"], src["categoria"],
                    src["tipo_financiador"], src["url_principal"], src["url_oportunidades"], src["metodo_coleta"],
                    src["idioma"], src["periodicidade_atualizacao"], src["observacoes"],
                ],
            )


def seed_profile(db: Any) -> None:
    rows = db.query("SELECT id FROM perfil_usuario WHERE id = 1")
    if rows:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute(
        "INSERT INTO perfil_usuario (id, nome_usuario, instituicao, palavras_chave_preferidas, areas_preferidas, paises_preferidos, financiadores_preferidos, tipos_oportunidade_preferidos, elegibilidade_preferida, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            1,
            "Usuário",
            "SENAI CIMATEC",
            "; ".join(CIMATEC_INSTITUTIONAL_KEYWORDS),
            "; ".join(CIMATEC_INSTITUTIONAL_AREAS),
            "Brasil; União Europeia; Estados Unidos; Canadá",
            "CNPq; CAPES; FINEP; FAPESB; SECTI-BA; Horizon Europe; ERC",
            "grant; edital; fellowship; scholarship",
            "ICTs; universidades; pesquisadores; empresas",
            now,
        ],
    )


def seed_saved_searches(db: Any) -> None:
    cnt = db.query("SELECT COUNT(*) AS n FROM buscas_salvas")
    if cnt and cnt[0]["n"] > 0:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute(
        "INSERT INTO buscas_salvas (nome_busca, query_text, payload_avancado, alerta_ativo, created_at, last_run_at) VALUES (?, ?, ?, ?, ?, ?)",
        ["QuIIN · Quantum Industrial Innovation", CAMPUS_SEARCH_QUERIES["QuIIN"], "{}", True if db.is_postgres else 1, now, now],
    )


def ensure_campus_saved_searches(db: Any) -> None:
    # Remove as duas buscas quânticas antigas separadas e unifica na busca do QuIIN
    for legacy_name in ("Tecnologias quânticas", "Comunicação, sensores e computação quântica", "Campus QuIIN", "QuIIN · Tecnologias Quânticas"):
        db.execute("DELETE FROM buscas_salvas WHERE nome_busca = ?", [legacy_name])

    existing = {r["nome_busca"]: r["query_text"] for r in db.query("SELECT nome_busca, query_text FROM buscas_salvas")}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for nm, q_new in CAMPUS_SEARCH_QUERIES.items():
        if nm == "QuIIN":
            nome = "QuIIN · Quantum Industrial Innovation"
        elif nm.startswith("SENAI"):
            nome = nm
        elif nm == "Universidade":
            nome = "Universidade SENAI CIMATEC"
        else:
            nome = f"Campus {nm}"
        if nome not in existing:
            db.execute(
                "INSERT INTO buscas_salvas (nome_busca, query_text, payload_avancado, alerta_ativo, created_at, last_run_at) VALUES (?, ?, ?, ?, ?, ?)",
                [nome, q_new, "{}", True if db.is_postgres else 1, now, now],
            )
        elif nm in {"QuIIN", "SENAI CIMATEC (amplo)", "Universidade"} and existing[nome] != q_new:
            db.execute("UPDATE buscas_salvas SET query_text = ? WHERE nome_busca = ?", [q_new, nome])


def seed_auxiliary_tables(db: Any) -> None:
    now = datetime.now()
    if db.query("SELECT COUNT(*) AS n FROM historico_buscas")[0]["n"] == 0:
        db.execute("INSERT INTO historico_buscas (query_text, filtros_json, executed_at) VALUES (?, ?, ?)", ["quântica OR tecnologia quântica", "{}", (now - timedelta(days=5)).strftime("%Y-%m-%d %H:%M:%S")])
        db.execute("INSERT INTO historico_buscas (query_text, filtros_json, executed_at) VALUES (?, ?, ?)", ["comunicação quântica OR sensores quânticos OR computação quântica", "{}", (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")])

    if db.query("SELECT COUNT(*) AS n FROM colaboradores")[0]["n"] == 0:
        for row in [
            ("Ana Martins", "UFES", "Brasil", "Saúde", "health innovation; medical devices; digital health", "ana.martins@example.org"),
            ("Henrik Vogel", "TU Berlin", "Alemanha", "Transição Energética", "hydrogen; storage; energy systems; decarbonization", "henrik.vogel@example.org"),
            ("Sofia Almeida", "USP", "Brasil", "Mudanças Climáticas", "agriculture; adaptation; climate risk", "sofia.almeida@example.org"),
        ]:
            db.execute("INSERT INTO colaboradores (nome, instituicao, pais, area, palavras_chave, email) VALUES (?, ?, ?, ?, ?, ?)", list(row))

    if db.query("SELECT COUNT(*) AS n FROM pesquisadores_vencedores")[0]["n"] == 0:
        for row in [
            ("Dr. Marcos Santos", "marcos.santos@cimatec.org.br", "SENAI CIMATEC", "computação quântica; qubits; supercondutores; hardware; tecnologia quântica"),
            ("Dra. Julia Costa", "julia.costa@cimatec.org.br", "SENAI CIMATEC", "comunicação quântica; criptografia pós-quântica; qkd; segurança quântica; tecnologia quântica"),
            ("Dr. Roberto Silva", "roberto.silva@cimatec.org.br", "SENAI CIMATEC", "computação quântica; otimização; algoritmos quânticos; annealer; tecnologia quântica"),
            ("Dra. Sandra Souza", "sandra.souza@cimatec.org.br", "SENAI CIMATEC", "saúde; dispositivos médicos; biotecnologia; diagnóstico precoce; inovação médica"),
            ("Dr. André Oliveira", "andre.oliveira@cimatec.org.br", "SENAI CIMATEC", "transição energética; hidrogênio verde; descarbonização; células de combustível"),
        ]:
            db.execute("INSERT INTO pesquisadores_vencedores (nome, email, instituicao, expertise) VALUES (?, ?, ?, ?)", list(row))


def ensure_missing_columns(db: Any) -> None:
    cols = set(db.list_columns("oportunidades"))
    missing_br = [(col, ctype) for col, ctype in _BR_EXTRA_COLS.items() if col not in cols]
    missing_enr = [col for col in _ENRICHMENT_EXTRA_COLS if col not in cols]
    if not missing_br and not missing_enr:
        return
    if_not_exists = "IF NOT EXISTS " if db.is_postgres else ""
    for col, ctype in missing_br:
        sql_t = "REAL" if (not db.is_postgres and ctype == "DOUBLE PRECISION") else ctype
        db.execute(f"ALTER TABLE oportunidades ADD COLUMN {if_not_exists}{col} {sql_t}")
    for col in missing_enr:
        db.execute(f"ALTER TABLE oportunidades ADD COLUMN {if_not_exists}{col} TEXT")


def create_user_categories_table(db: Any) -> None:
    id_col = "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(f"CREATE TABLE IF NOT EXISTS categorias_usuario (id {id_col}, tipo TEXT NOT NULL, nome TEXT NOT NULL, criado_por TEXT, criado_em TEXT)")


def create_eventos_table(db: Any) -> None:
    id_col = "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"CREATE TABLE IF NOT EXISTS eventos_universidade ("
        f"id {id_col}, nome TEXT NOT NULL, sigla TEXT, area TEXT, assunto TEXT, "
        f"participantes TEXT, modalidade TEXT, instituicao_organizadora TEXT, "
        f"data_evento TEXT, prazo_submissao TEXT, local_evento TEXT, url TEXT, "
        f"descricao TEXT, fonte_url TEXT, criado_por TEXT, atualizado_em TEXT)"
    )
    for col in ("assunto", "participantes", "modalidade", "instituicao_organizadora", "fonte_url"):
        try:
            if db.is_postgres:
                db.execute(f"ALTER TABLE eventos_universidade ADD COLUMN IF NOT EXISTS {col} TEXT")
            else:
                cols = {str(r.get("name") or "") for r in db.query("PRAGMA table_info(eventos_universidade)")}
                if col not in cols:
                    db.execute(f"ALTER TABLE eventos_universidade ADD COLUMN {col} TEXT")
        except Exception:
            pass


def ensure_auth_tables(db: Any) -> None:
    id_col = "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(f"CREATE TABLE IF NOT EXISTS user_access_logs (id {id_col}, user_id TEXT, email TEXT, role TEXT, action TEXT, details TEXT, timestamp TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS user_permissions (email TEXT PRIMARY KEY, role TEXT DEFAULT 'usuario', updated_at TEXT)")


def _postgres_schema_sql() -> str:
    return (
        SQLITE_SCHEMA_SQL
        .replace("INTEGER PRIMARY KEY AUTOINCREMENT", "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
        .replace("alerta_ativo INTEGER DEFAULT 0", "alerta_ativo BOOLEAN DEFAULT FALSE")
        .replace(" REAL,", " DOUBLE PRECISION,")
        .replace(" REAL\n", " DOUBLE PRECISION\n")
    )


_REQUIRED_PG_TABLES = {
    "fontes_financiamento",
    "oportunidades",
    "id_aliases",
    "saneamento_log",
    "migration_flags",
    "buscas_salvas",
    "editais_rastreados",
    "perfil_usuario",
    "historico_buscas",
    "colaboradores",
    "logs_coleta",
    "pesquisadores_vencedores",
    "projetos_aprovados",
    "metrics_coleta",
    "user_access_logs",
    "user_permissions",
    "categorias_usuario",
    "eventos_universidade",
}


def init_database(db: Any) -> Any:
    if db.is_postgres:
        existing_tables = {
            r["table_name"]
            for r in db.query(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            )
        }
        already_ready = _REQUIRED_PG_TABLES.issubset(existing_tables)
        if not already_ready:
            with db.connect() as conn:
                cur = conn.cursor()
                cur.execute("SELECT pg_advisory_xact_lock(73421901)")
                for stmt in _postgres_schema_sql().split(";"):
                    s = stmt.strip()
                    if s:
                        cur.execute(s)
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS eventos_universidade ("
                    "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, "
                    "nome TEXT NOT NULL, sigla TEXT, area TEXT, data_evento TEXT, "
                    "prazo_submissao TEXT, local_evento TEXT, url TEXT, descricao TEXT, "
                    "criado_por TEXT, atualizado_em TEXT)"
                )
            ensure_missing_columns(db)
        else:
            ensure_missing_columns(db)
        src_cnt = db.query("SELECT COUNT(*) AS n FROM fontes_financiamento")
        has_sources = bool(src_cnt and src_cnt[0]["n"] >= len(SOURCE_CATALOG))
        if not has_sources:
            seed_sources(db)
        if already_ready and has_sources:
            has_quiin = db.query("SELECT 1 AS ok FROM buscas_salvas WHERE nome_busca = 'QuIIN · Quantum Industrial Innovation' LIMIT 1")
            if has_quiin:
                return db
    else:
        db.executescript(SQLITE_SCHEMA_SQL)
        ensure_missing_columns(db)
        create_user_categories_table(db)
        create_eventos_table(db)
        ensure_auth_tables(db)
        seed_sources(db)
    seed_profile(db)
    seed_saved_searches(db)
    ensure_campus_saved_searches(db)
    seed_auxiliary_tables(db)
    return db
