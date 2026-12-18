/* Radar da Inovacao - Ponte REST para FastAPI mantendo 100% compatibilidade com auth.js e radar_ui.js */
(function () {
  "use strict";

  var HANDLERS = {};
  var STATE = {
    session: null,
    bootstrap: null,
    main: "vg",
    sub: "vg",
    activeUnit: "Mar",
    univSubTab: "opps",
    radarBand: "",
    radarAbr: "",
    finView: "b",
    finGrp: "",
    onlyTracked: false,
    advPayload: null,
    lastRows: [],
    lastUnitRows: [],
    devEditais: [],
    devEventos: [],
    allOpportunities: [],
    unitMetas: {},
    collectSources: [],
    oppAbort: null,
    unitAbort: null,
    oppSeq: 0,
    unitSeq: 0,
    tableSort: {
      results_table: { col: "", dir: "desc" },
      v12_unit_table: { col: "", dir: "desc" }
    }
  };

  function el(id) {
    return document.getElementById(id);
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function emit(name, payload) {
    if (typeof HANDLERS[name] === "function") {
      HANDLERS[name](payload);
    }
  }

  function setBusy(on, text) {
    if (document.body) {
      document.body.classList.toggle("radar-busy", !!on);
    }
    var pill = el("radar_loading_pill");
    if (!pill) return;
    var lbl = pill.querySelector(".radar-loading-text");
    if (lbl && text) lbl.textContent = text;
    pill.classList.toggle("on", !!on);
    pill.setAttribute("aria-hidden", on ? "false" : "true");
  }

  async function apiFetch(url, opts) {
    var headers = Object.assign({ "Content-Type": "application/json" }, (opts && opts.headers) || {});
    if (STATE.session && STATE.session.access_token) {
      headers["Authorization"] = "Bearer " + STATE.session.access_token;
    }
    var resp = await fetch(url, Object.assign({}, opts || {}, { headers: headers, credentials: "same-origin" }));
    if (!resp.ok) {
      var errTxt = "";
      try {
        var rawTxt = await resp.text();
        try {
          var j = JSON.parse(rawTxt);
          errTxt = j.detail || j.message || "";
        } catch (_je) {
          errTxt = rawTxt ? rawTxt.slice(0, 180) : "";
        }
      } catch (_e) {
        errTxt = resp.statusText;
      }
      throw new Error(errTxt || ("HTTP " + resp.status));
    }
    return await resp.json();
  }

  function collectFilterPayload(recordHistory) {
    return {
      search_query: el("search_query") ? el("search_query").value : "",
      filter_campus: el("filter_campus") ? el("filter_campus").value : "",
      filter_funder: el("filter_funder") ? el("filter_funder").value : "",
      filter_status: el("filter_status") ? el("filter_status").value : "aberto",
      filter_type: el("filter_type") ? el("filter_type").value : "",
      filter_cat_pesq: el("filter_cat_pesq") ? el("filter_cat_pesq").value : "",
      region_filter: el("region_filter") ? el("region_filter").value : "",
      filter_period_month: el("filter_period_month") ? el("filter_period_month").value : "todos",
      filter_period_year: el("filter_period_year") ? el("filter_period_year").value : "todos",
      only_tracked: !!STATE.onlyTracked,
      adv_payload: STATE.advPayload,
      record_history: !!recordHistory
    };
  }

  function renderUserBadge(u) {
    var box = el("v12_user_badge_ui");
    if (!box || !u) return;
    box.innerHTML =
      '<span class="uinfo"><i class="fa-solid fa-user-circle"></i><span>' + esc(u.email || "") + '</span>' +
      '<span class="urole">' + esc(u.role_label || u.cargo || "Leitor") + "</span></span>";
  }

  function populateFilterOptions(filters) {
    if (!filters) return;
    var fillSel = function (id, firstLabel, items) {
      var s = el(id);
      if (!s) return;
      var cur = s.value;
      s.innerHTML = '<option value="">' + esc(firstLabel) + "</option>" +
        (items || []).map(function (v) { return '<option value="' + esc(v) + '">' + esc(v) + "</option>"; }).join("");
      if (cur && Array.from(s.options).some(function (o) { return o.value === cur; })) s.value = cur;
    };
    fillSel("filter_funder", "Todas as instituições", filters.funders);
    fillSel("filter_type", "Todas as categorias", filters.tipos);
    fillSel("filter_cat_pesq", "Todas", filters.cat_pesq);
    var yrSel = el("filter_period_year");
    if (yrSel && filters.years) {
      yrSel.innerHTML = '<option value="todos">Ano</option>' +
        filters.years.map(function (y) { return '<option value="' + esc(y) + '">' + esc(y) + "</option>"; }).join("");
    }
  }

  function renderOverview(ov) {
    if (!ov) return;
    var k = ov.kpis || {};
    var hk = el("v12_hero_kpis");
    if (hk) {
      var valHtml = (k.valor_total_count || 0) > 0
        ? '<div class="n" style="font-size:28px;line-height:40px">' + esc(k.valor_total_display || "Não informado") + "</div>"
        : '<div class="n na">Não informado</div>';
      var valSub = (k.valor_total_count || 0) > 0 ? "Soma dos editais com valor informado" : "Campo a coletar";
      hk.innerHTML =
        '<div><div class="n">' + esc(k.abertas || 0) + '</div><div class="l">Oportunidades abertas</div><div class="s">Com prazo ativo para submissão</div></div>' +
        '<div class="w"><div class="n">' + esc(k.urgentes || 0) + '</div><div class="l">Vencem em 14 dias</div><div class="s">Chamadas com prazo imediato</div></div>' +
        '<div><div class="n">' + esc(k.fontes || 0) + '</div><div class="l">Agências monitoradas</div><div class="s">Fundações, governo federal e internacionais</div></div>' +
        '<div>' + valHtml + '<div class="l">Valor disponível</div><div class="s">' + valSub + "</div></div>";
    }
    var tk = el("v12_ticker_ui");
    if (tk && ov.ticker_items) {
      var innerHtml;
      if (!ov.ticker_items.length) {
        innerHtml = "<span>Nenhuma chamada aberta elegível no momento</span>";
      } else {
        var spans = ov.ticker_items.map(function (it) {
          var pzShort = it.prazo_short || "a definir";
          return '<span data-open-id="' + esc(it.id) + '">' + esc(it.entidade) + " · " + esc(it.titulo) +
            ' <em>até ' + esc(pzShort) + "</em></span>";
        }).join("");
        innerHtml = spans + spans;
      }
      tk.innerHTML = '<div class="tick"><div class="lb">ABERTAS</div><div class="vp"><div class="tr2">' + innerHtml + "</div></div></div>";
      if (typeof window.radarUpdateTickerDuration === "function") {
        window.radarUpdateTickerDuration();
      }
    }
    if (el("rin")) el("rin").innerHTML = ov.radar_svg_html || "";
    if (el("dest")) el("dest").innerHTML = ov.chamadas_html || "";
  }

  function renderCategoryChips(cats) {
    var opBox = el("v12_cat_op_chips_ui");
    var pesqBox = el("v12_cat_pesq_chips_ui");
    var renderList = function (tipo) {
      var list = (cats || []).filter(function (c) { return c.tipo === tipo; });
      if (!list.length) return '<p class="text-muted small mt-2">Nenhuma categoria customizada criada ainda.</p>';
      return '<div class="chips mt-2">' + list.map(function (c) {
        return '<span class="chip">' + esc(c.nome) +
          ' <button type="button" class="chip-x" title="Remover categoria" data-del-cat-tipo="' + esc(c.tipo) +
          '" data-del-cat-nome="' + esc(c.nome) + '">&times;</button></span>';
      }).join("") + "</div>";
    };
    if (opBox) opBox.innerHTML = renderList("oportunidade");
    if (pesqBox) pesqBox.innerHTML = renderList("pesquisa");
  }

  function renderCriteriaTable(rows) {
    var box = el("v12_criteria_table");
    if (!box) return;
    box.innerHTML =
      '<table class="table table-hover align-middle"><thead><tr><th>Unidade / Campus</th><th>Eixos Temáticos</th><th>Regra de Distribuição</th></tr></thead><tbody>' +
      (rows || []).map(function (r) {
        return "<tr><td><b>" + esc(r.unidade) + "</b></td><td>" + esc(r.eixos) + "</td><td>" + esc(r.regra) + "</td></tr>";
      }).join("") + "</tbody></table>";
  }

  var UNIVERSIDADE_CONGRESSOS = [];

  function formatBrlFallback(val) {
    return "R$ " + Number(val || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function renderOppKpis(k, rows) {
    var box = el("kpis");
    if (!box || !k) return;
    var valDisp = k.valor_total_display;
    if (!valDisp) {
      var sumBrl = (rows || []).reduce(function (acc, r) {
        var v = Number(r && r.valor_brl);
        return acc + (Number.isFinite(v) && v > 0 ? v : 0);
      }, 0);
      valDisp = formatBrlFallback(sumBrl);
    }
    box.innerHTML =
      '<div class="card"><div class="n">' + esc(k.total) + '</div><div class="l">Filtradas</div></div>' +
      '<div class="card"><div class="n">' + esc(k.abertas) + '</div><div class="l">Abertas</div></div>' +
      '<div class="card"><div class="n" style="color:#0F9F8F">' + esc(valDisp) + '</div><div class="l">Valor Total</div></div>' +
      '<div class="card"><div class="n" style="color:#E8710A">' + esc(k.urgentes) + '</div><div class="l">Urgentes (&lt;15d)</div></div>' +
      '<div class="card"><div class="n">' + esc(k.financiadores) + '</div><div class="l">Financiadores</div></div>';
  }

  function renderUniversidadeCongressos() {
    var wrap = el("v12_congressos_table");
    if (!wrap) return;
    var q = (el("v12_congressos_search") ? el("v12_congressos_search").value : "").trim().toLowerCase();
    var items = UNIVERSIDADE_CONGRESSOS.filter(function (c) {
      if (!q) return true;
      var hay = [c.nome, c.sigla, c.area, c.assunto, c.participantes, c.instituicao_organizadora, c.modalidade, c.local_evento, c.data_evento, c.prazo_submissao, c.descricao].join(" ").toLowerCase();
      return hay.indexOf(q) !== -1;
    });
    if (!items.length) {
      wrap.innerHTML =
        '<div class="alert alert-light border text-muted mb-0">' +
        (UNIVERSIDADE_CONGRESSOS.length
          ? "Nenhum evento/congresso encontrado para o filtro informado."
          : "Nenhum evento/congresso cadastrado ainda. Os itens adicionados no Painel do Desenvolvedor aparecerão aqui.") +
        "</div>";
      return;
    }
    wrap.innerHTML =
      '<table class="table table-hover align-middle"><thead><tr>' +
      "<th>Congresso / Evento</th><th>Assunto / Área</th><th>Participantes / Público</th><th>Data / Modalidade</th><th>Submissão</th><th>Local</th><th>Link</th>" +
      "</tr></thead><tbody>" +
      items.map(function (c) {
        var linkHtml = c.url
          ? '<a class="b sm" href="' + esc(c.url) + '" target="_blank" rel="noopener">Acessar</a>'
          : '<span class="text-muted small">-</span>';
        var topicParts = [];
        if (c.area) topicParts.push('<span class="badge bg-primary-subtle text-primary-emphasis border">' + esc(c.area) + "</span>");
        if (c.assunto) topicParts.push('<div class="small mt-1">' + esc(c.assunto) + "</div>");
        var dateCell = esc(c.data_evento || "-") + (c.modalidade ? '<div class="small text-muted">' + esc(c.modalidade) + "</div>" : "");
        return (
          "<tr>" +
          "<td><b>" + esc(c.nome || "-") + "</b>" +
          (c.sigla ? ' <span class="badge bg-light text-dark border">' + esc(c.sigla) + "</span>" : "") +
          (c.instituicao_organizadora ? ' <span class="small text-muted">· ' + esc(c.instituicao_organizadora) + "</span>" : "") +
          (c.descricao ? '<div class="small text-muted mt-1">' + esc(c.descricao) + "</div>" : "") + "</td>" +
          "<td>" + (topicParts.length ? topicParts.join("") : "-") + "</td>" +
          '<td class="small">' + esc(c.participantes || "-") + "</td>" +
          "<td>" + dateCell + "</td>" +
          "<td>" + esc(c.prazo_submissao || "-") + "</td>" +
          "<td>" + esc(c.local_evento || "-") + "</td>" +
          "<td>" + linkHtml + "</td>" +
          "</tr>"
        );
      }).join("") +
      "</tbody></table>";
  }

  async function loadUniversidadeEventos() {
    try {
      var data = await apiFetch("/api/eventos");
      UNIVERSIDADE_CONGRESSOS = data.items || [];
    } catch (_e) {
      UNIVERSIDADE_CONGRESSOS = [];
    }
    renderUniversidadeCongressos();
  }

  function syncUniversidadeSubtabs() {
    var isUniv = STATE.activeUnit === "Universidade";
    var bar = el("v12_univ_subtabs");
    var oppsPanel = el("v12_unit_opps_panel");
    var congPanel = el("v12_unit_congressos_panel");
    if (!isUniv) {
      STATE.univSubTab = "opps";
    }
    if (bar) {
      bar.style.display = isUniv ? "flex" : "none";
      bar.querySelectorAll("[data-univ-sub]").forEach(function (b) {
        b.classList.toggle("on", b.getAttribute("data-univ-sub") === STATE.univSubTab);
      });
    }
    var showCong = isUniv && STATE.univSubTab === "congressos";
    if (oppsPanel) oppsPanel.style.display = showCong ? "none" : "";
    if (congPanel) congPanel.style.display = showCong ? "" : "none";
    if (showCong) loadUniversidadeEventos();
  }

  function bandLightHtml(band) {
    if (band === "u") return '<span class="lz lzo" title="Vence em menos de 15 dias"></span>';
    if (band === "m") return '<span class="lz lzb" title="15 a 45 dias"></span>';
    if (band === "l") return '<span class="lz lzg" title="Mais de 45 dias"></span>';
    return '<span class="lz lzx" title="Sem prazo / encerrado"></span>';
  }

  function sortOppRows(rows, col, dir) {
    if (!col) return rows.slice();
    var mult = dir === "asc" ? 1 : -1;
    var numOrNull = function (v) {
      if (v == null || v === "") return null;
      var n = Number(v);
      return Number.isFinite(n) && n > 0 ? n : null;
    };
    return rows.slice().sort(function (a, b) {
      if (col === "valor") {
        var va = numOrNull(a.valor_brl);
        var vb = numOrNull(b.valor_brl);
        if (va === null && vb === null) return 0;
        if (va === null) return 1;
        if (vb === null) return -1;
        return (va - vb) * mult;
      }
      if (col === "aderencia") {
        return ((Number(a.score_aderencia) || 0) - (Number(b.score_aderencia) || 0)) * mult;
      }
      if (col === "prazo") {
        var da = String(a.data_limite || a.proximo_corte || "").trim();
        var db = String(b.data_limite || b.proximo_corte || "").trim();
        if (!da && !db) return 0;
        if (!da) return 1;
        if (!db) return -1;
        return da.localeCompare(db) * mult;
      }
      var getter = {
        titulo: function (r) { return String(r.titulo || ""); },
        entidade: function (r) { return String(r.entidade || ""); },
        tipo: function (r) { return String(r.tipo_oportunidade || ""); },
        campi: function (r) { return (r.eco_units || []).join(", "); },
        situacao: function (r) { return String(r.status_label || ""); }
      }[col];
      var sa = getter ? getter(a) : "";
      var sb = getter ? getter(b) : "";
      return sa.localeCompare(sb, "pt-BR", { sensitivity: "base" }) * mult;
    });
  }

  function renderOppTable(targetId, rows, showObjeto) {
    var box = el(targetId);
    if (!box) return;
    if (!rows || !rows.length) {
      box.innerHTML = '<div class="alert alert-light border text-muted">Nenhuma oportunidade encontrada com os filtros selecionados.</div>';
      return;
    }
    var stSort = (STATE.tableSort && STATE.tableSort[targetId]) || { col: "", dir: "desc" };
    var sortedRows = sortOppRows(rows, stSort.col, stSort.dir);
    var thSort = function (col, label) {
      var isActive = stSort.col === col;
      var arrow = isActive ? (stSort.dir === "asc" ? " ▲" : " ▼") : " ⇅";
      return '<th class="radar-sort-th' + (isActive ? " active" : "") + '" data-sort-table="' + esc(targetId) + '" data-sort-col="' + esc(col) +
        '" data-show-obj="' + (showObjeto ? "1" : "0") + '" style="cursor:pointer;user-select:none;white-space:nowrap">' +
        esc(label) + '<span class="sort-ind" style="opacity:' + (isActive ? "1" : ".45") + ';font-size:11px">' + arrow + "</span></th>";
    };
    var thead = showObjeto
      ? "<tr><th></th>" + thSort("titulo", "Oportunidade") + thSort("entidade", "Financiador") + "<th>Objeto</th>" +
        thSort("prazo", "Prazo") + thSort("valor", "Valor (R$)") + thSort("aderencia", "Aderência") + thSort("situacao", "Situação") + "<th>Ações</th></tr>"
      : "<tr><th></th>" + thSort("titulo", "Oportunidade") + thSort("entidade", "Financiador") + thSort("tipo", "Tipo") +
        thSort("prazo", "Prazo") + thSort("valor", "Valor (R$)") + thSort("campi", "Campi") + thSort("aderencia", "Aderência") + thSort("situacao", "Situação") + "<th>Ações</th></tr>";

    var body = sortedRows.slice(0, 250).map(function (r) {
      var stCls = r.derived_status === "aberto" || r.derived_status === "encerrando" ? "ab" : (r.derived_status === "encerrado" ? "en" : "n");
      var starChar = r.is_tracked ? "★" : "☆";
      var starCls = r.is_tracked ? "star on" : "star";
      var midCol = showObjeto ? '<td class="small">' + (r.objeto_curto || "") + "</td>" : "<td>" + esc(r.tipo_oportunidade) + "</td>";
      var origTag = r.valor_original_display ? '<div class="small text-muted">(' + esc(r.valor_original_display) + ")</div>" : "";
      var valCol = '<td class="text-nowrap">' + (r.valor_brl ? "<b>" + esc(r.valor_display) + "</b>" : '<span class="text-muted">' + esc(r.valor_display) + "</span>") + origTag + "</td>";
      var campiCol = showObjeto ? "" : '<td class="small">' + ((r.eco_units && r.eco_units.length) ? esc(r.eco_units.join(", ")) : '<span class="text-muted">A classificar</span>') + "</td>";
      var prazoHtml = bandLightHtml(r.band) + " " + esc(r.data_limite_fmt);
      if (r.data_limite_fmt === "Não informado" && (r.prazo_tipo === "continuo" || r.fluxo_continuo)) {
        prazoHtml = '<span class="lz lzg" title="Fluxo contínuo"></span> Fluxo contínuo' +
          (r.proximo_corte_fmt && r.proximo_corte_fmt !== "Não informado"
            ? '<div class="small text-muted">Corte: ' + esc(r.proximo_corte_fmt) + "</div>"
            : "");
      }
      return "<tr>" +
        '<td><button type="button" class="' + starCls + '" data-star-id="' + esc(r.id_registro) + '">' + starChar + "</button></td>" +
        '<td><a href="javascript:void(0)" role="button" class="opp-link fw-semibold" data-open-id="' + esc(r.id_registro) + '">' + esc(r.titulo) + "</a>" +
        '<div class="small text-muted">' + esc(r.abrangencia) + "</div></td>" +
        "<td>" + esc(r.entidade) + "</td>" +
        midCol +
        '<td class="text-nowrap">' + prazoHtml + "</td>" +
        valCol +
        campiCol +
        '<td><b>' + esc(r.score_aderencia) + '%</b> <span class="small text-muted">' + esc(r.aderencia_nivel) + "</span></td>" +
        '<td><span class="tg ' + stCls + '">' + esc(r.status_label) + "</span></td>" +
        '<td class="text-nowrap"><button type="button" class="b sm" data-open-id="' + esc(r.id_registro) + '">Consultar</button></td>' +
        "</tr>";
    }).join("");

    box.innerHTML = '<table class="table table-hover align-middle"><thead>' + thead + "</thead><tbody>" + body + "</tbody></table>";
  }

  function normText(s) {
    return String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/\s+/g, " ")
      .trim();
  }

  function tokenizeBoolQuery(q) {
    var tokens = [];
    var re = /"([^"]+)"|\(|\)|\S+/g;
    var m;
    while ((m = re.exec(q)) !== null) {
      if (m[1] !== undefined) tokens.push({ t: "PHRASE", v: normText(m[1]) });
      else if (m[0] === "(" || m[0] === ")") tokens.push({ t: m[0], v: m[0] });
      else {
        var up = m[0].toUpperCase();
        if (up === "AND" || up === "OR" || up === "NOT") tokens.push({ t: up, v: up });
        else tokens.push({ t: "TERM", v: normText(m[0]) });
      }
    }
    return tokens;
  }

  function evalBoolQuery(query, hay) {
    var toks = tokenizeBoolQuery(query);
    if (!toks.length) return true;
    var pos = 0;
    function peek() { return toks[pos]; }
    function parseOr() {
      var left = parseAnd();
      while (peek() && peek().t === "OR") {
        pos++;
        var right = parseAnd();
        left = left || right;
      }
      return left;
    }
    function parseAnd() {
      var left = parseNot();
      while (peek() && peek().t !== ")" && peek().t !== "OR") {
        if (peek().t === "AND") pos++;
        var right = parseNot();
        left = left && right;
      }
      return left;
    }
    function parseNot() {
      if (peek() && peek().t === "NOT") {
        pos++;
        return !parseNot();
      }
      return parsePrimary();
    }
    function parsePrimary() {
      var tk = peek();
      if (!tk) return true;
      if (tk.t === "(") {
        pos++;
        var val = parseOr();
        if (peek() && peek().t === ")") pos++;
        return val;
      }
      pos++;
      if (!tk.v) return true;
      return hay.indexOf(tk.v) !== -1;
    }
    return parseOr();
  }

  function filterOpportunitiesLocal(allRows, params) {
    var rows = allRows.slice();
    var q = String(params.search_query || "").trim();
    if (q) {
      rows = rows.filter(function (r) {
        var hay = r.search_text || normText((r.titulo || "") + " " + (r.entidade || "") + " " + (r.objeto_curto || ""));
        return evalBoolQuery(q, hay);
      });
    }
    var campus = String(params.filter_campus || "").trim();
    if (campus) {
      var cKey = campus === "Sede e Park" ? "Park" : campus;
      rows = rows.filter(function (r) { return (r.eco_units || []).indexOf(cKey) !== -1; });
    }
    var funder = String(params.filter_funder || "").trim();
    if (funder) {
      rows = rows.filter(function (r) { return (r.entidade || "") === funder; });
    }
    var status = String(params.filter_status || "").trim();
    if (status === "aberto") {
      rows = rows.filter(function (r) { return r.derived_status === "aberto" || r.derived_status === "encerrando"; });
    } else if (status) {
      rows = rows.filter(function (r) { return r.derived_status === status; });
    }
    var tipo = String(params.filter_type || "").trim();
    if (tipo) {
      rows = rows.filter(function (r) { return (r.tipo_oportunidade || "") === tipo; });
    }
    var catPesq = String(params.filter_cat_pesq || "").trim();
    if (catPesq) {
      rows = rows.filter(function (r) { return (r.categoria_pesquisa || "") === catPesq; });
    }
    var reg = String(params.region_filter || "").trim();
    if (reg === "BA") {
      rows = rows.filter(function (r) { return r.abrangencia_nivel === "Bahia"; });
    } else if (reg === "BR") {
      rows = rows.filter(function (r) { return r.abrangencia_nivel === "Bahia" || r.abrangencia_nivel === "Brasil"; });
    } else if (reg === "INT") {
      rows = rows.filter(function (r) { return r.abrangencia_nivel === "Internacional"; });
    }
    var pm = String(params.filter_period_month || "todos");
    var py = String(params.filter_period_year || "todos");
    if (pm !== "todos" || py !== "todos") {
      rows = rows.filter(function (r) {
        var dl = String(r.data_limite || "");
        if (!/^\d{4}-\d{2}-\d{2}/.test(dl)) return false;
        if (py !== "todos" && dl.slice(0, 4) !== py) return false;
        if (pm !== "todos" && dl.slice(5, 7) !== pm) return false;
        return true;
      });
    }
    if (params.only_tracked) {
      rows = rows.filter(function (r) { return !!r.is_tracked; });
    }
    var adv = params.adv_payload;
    if (adv) {
      var criteria = adv.rows || [];
      if (criteria.length) {
        rows = rows.filter(function (r) {
          var res = null;
          for (var i = 0; i < criteria.length; i++) {
            var cr = criteria[i];
            var vals = String(cr.terms || cr.val || "").split(",").map(function (v) { return normText(v); }).filter(Boolean);
            if (!vals.length) continue;
            var fld = cr.field || "todos";
            var hay = fld === "titulo" ? normText(r.titulo)
              : (fld === "entidade" ? normText(r.entidade)
              : (fld === "resumo" ? normText(r.objeto_curto)
              : (r.search_text || normText(r.titulo + " " + r.objeto_curto))));
            var matched = vals.some(function (v) { return hay.indexOf(v) !== -1; });
            if (res === null) res = matched;
            else if (String(cr.op || "E").toUpperCase() === "OU") res = res || matched;
            else res = res && matched;
          }
          return res === null || res;
        });
      }
      var prazo = String(adv.prazo || "");
      var todayStr = new Date().toISOString().slice(0, 10);
      if (prazo === "15" || prazo === "30" || prazo === "60") {
        var limDays = parseInt(prazo, 10);
        var nowMs = new Date(todayStr + "T00:00:00Z").getTime();
        rows = rows.filter(function (r) {
          var dl = String(r.data_limite || "");
          if (!/^\d{4}-\d{2}-\d{2}/.test(dl)) return false;
          var dMs = new Date(dl.slice(0, 10) + "T00:00:00Z").getTime();
          var diff = Math.round((dMs - nowMs) / 86400000);
          return diff >= 0 && diff <= limDays;
        });
      } else if (prazo === "per" && (adv.de || adv.ate)) {
        rows = rows.filter(function (r) {
          var dl = String(r.data_limite || "").slice(0, 10);
          if (!/^\d{4}-\d{2}-\d{2}$/.test(dl)) return false;
          if (adv.de && dl < adv.de) return false;
          if (adv.ate && dl > adv.ate) return false;
          return true;
        });
      }
    }
    return rows;
  }

  function computeOppKpisLocal(rows, allRows) {
    var abertas = 0, urgentes = 0, sumBrl = 0;
    var funders = {};
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (r.derived_status === "aberto" || r.derived_status === "encerrando") abertas++;
      if (r.band === "u") urgentes++;
      if (r.entidade) funders[r.entidade] = true;
      var v = Number(r.valor_brl);
      if (Number.isFinite(v) && v > 0) sumBrl += v;
    }
    var trackedCnt = 0;
    for (var j = 0; j < allRows.length; j++) {
      if (allRows[j].is_tracked) trackedCnt++;
    }
    return {
      total: rows.length,
      abertas: abertas,
      valor_total_brl: Math.round(sumBrl * 100) / 100,
      valor_total_display: formatBrlFallback(sumBrl),
      urgentes: urgentes,
      financiadores: Object.keys(funders).length,
      acompanhadas: trackedCnt
    };
  }

  async function refreshOpportunities(recordHistory) {
    var payload = collectFilterPayload(recordHistory);
    if (STATE.allOpportunities && STATE.allOpportunities.length) {
      var localRows = filterOpportunitiesLocal(STATE.allOpportunities, payload);
      var localKpis = computeOppKpisLocal(localRows, STATE.allOpportunities);
      STATE.lastRows = localRows;
      renderOppKpis(localKpis, STATE.lastRows);
      renderOppTable("results_table", STATE.lastRows, false);
      var tbLocal = el("v12_btn_track_toggle");
      if (tbLocal) {
        tbLocal.textContent = (STATE.onlyTracked ? "★ Acompanhadas (" : "☆ Acompanhar (") + localKpis.acompanhadas + ")";
        tbLocal.classList.toggle("on", STATE.onlyTracked);
      }
      if (recordHistory && payload.search_query && payload.search_query.trim()) {
        apiFetch("/api/opportunities/query", { method: "POST", body: JSON.stringify(payload) }).catch(function () {});
      }
      return;
    }
    if (STATE.oppAbort) {
      try { STATE.oppAbort.abort(); } catch (_e) {}
    }
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    STATE.oppAbort = ctrl;
    var seq = ++STATE.oppSeq;
    setBusy(true, "Filtrando oportunidades...");
    try {
      var data = await apiFetch("/api/opportunities/query", {
        method: "POST",
        signal: ctrl ? ctrl.signal : undefined,
        body: JSON.stringify(payload)
      });
      if (seq !== STATE.oppSeq) return;
      STATE.lastRows = data.rows || [];
      renderOppKpis(data.kpis, STATE.lastRows);
      renderOppTable("results_table", STATE.lastRows, false);
      var tb = el("v12_btn_track_toggle");
      if (tb && data.kpis) {
        tb.textContent = (STATE.onlyTracked ? "★ Acompanhadas (" : "☆ Acompanhar (") + data.kpis.acompanhadas + ")";
        tb.classList.toggle("on", STATE.onlyTracked);
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (window.radarToast) window.radarToast((err && err.message) || "Erro ao aplicar filtros");
    } finally {
      if (seq === STATE.oppSeq) setBusy(false);
    }
  }

  function renderUnitViewContent(unitRows, meta) {
    STATE.lastUnitRows = unitRows || [];
    var m = meta || {};
    if (el("v12_unit_banner_ui")) {
      el("v12_unit_banner_ui").innerHTML =
        '<div class="cbanner" style="border-left:5px solid ' + esc(m.tone || "#0047B6") + ';display:flex;align-items:center;gap:14px;background:#f8fafc;padding:14px;border-radius:10px">' +
        '<img src="/static/' + esc(m.logo || "") + '" alt="' + esc(m.full || "") + '" style="height:46px;width:auto" onerror="this.style.display=\'none\'"/>' +
        '<div><h3 style="margin:0;color:#0b2a5b;font-weight:800">' + esc(m.full || "") + '</h3>' +
        '<div class="small text-muted">' + esc(STATE.lastUnitRows.length) + " oportunidade(s) aderente(s)</div></div></div>";
    }
    if (el("v12_unit_eixo_label_ui")) el("v12_unit_eixo_label_ui").textContent = m.eixo_label || "Eixo temático";
    if (el("v12_unit_table_title_ui")) el("v12_unit_table_title_ui").textContent = m.table_title || "Oportunidades da Unidade";
    if (el("cEixoDL")) {
      el("cEixoDL").innerHTML = (m.eixos || []).map(function (e) { return '<option value="' + esc(e) + '"></option>'; }).join("");
    }
    renderOppTable("v12_unit_table", STATE.lastUnitRows, true);
  }

  async function refreshUnitView() {
    syncUniversidadeSubtabs();
    if (STATE.allOpportunities && STATE.allOpportunities.length && STATE.unitMetas && STATE.unitMetas[STATE.activeUnit]) {
      var baseParams = collectFilterPayload(false);
      var rows = filterOpportunitiesLocal(STATE.allOpportunities, baseParams).filter(function (r) {
        return (r.eco_units || []).indexOf(STATE.activeUnit) !== -1;
      });
      var lvl = el("v12_unit_level") ? el("v12_unit_level").value : "";
      if (lvl === "ms") {
        rows = rows.filter(function (r) {
          return r.aderencia_nivel === "Média" || r.aderencia_nivel === "Alta" || r.aderencia_nivel === "Muito alta";
        });
      } else if (lvl) {
        rows = rows.filter(function (r) { return r.aderencia_nivel === lvl; });
      }
      var eixoClean = normText(el("v12_unit_eixo") ? el("v12_unit_eixo").value : "");
      if (eixoClean) {
        rows = rows.filter(function (r) {
          var hay = r.search_text || normText(r.titulo + " " + r.objeto_curto);
          return hay.indexOf(eixoClean) !== -1;
        });
      }
      renderUnitViewContent(rows, STATE.unitMetas[STATE.activeUnit]);
      return;
    }
    if (STATE.unitAbort) {
      try { STATE.unitAbort.abort(); } catch (_e) {}
    }
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    STATE.unitAbort = ctrl;
    var seq = ++STATE.unitSeq;
    setBusy(true, "Carregando unidade...");
    try {
      var payload = Object.assign(collectFilterPayload(false), {
        unit: STATE.activeUnit,
        eixo: el("v12_unit_eixo") ? el("v12_unit_eixo").value : "",
        level: el("v12_unit_level") ? el("v12_unit_level").value : ""
      });
      var data = await apiFetch("/api/opportunities/unit-query", {
        method: "POST",
        signal: ctrl ? ctrl.signal : undefined,
        body: JSON.stringify(payload)
      });
      if (seq !== STATE.unitSeq) return;
      renderUnitViewContent(data.rows || [], data.meta || {});
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (window.radarToast) window.radarToast((err && err.message) || "Erro ao carregar unidade");
    } finally {
      if (seq === STATE.unitSeq) setBusy(false);
    }
  }

  async function refreshFinanciadores() {
    var data = await apiFetch("/api/financiadores?view=" + encodeURIComponent(STATE.finView) + "&grp=" + encodeURIComponent(STATE.finGrp));
    var kF = el("kpisF");
    if (kF) {
      kF.innerHTML =
        '<div class="card"><div class="n">' + esc(data.total_funders) + '</div><div class="l">Instituições</div></div>' +
        '<div class="card"><div class="n">' + esc(data.total_open) + '</div><div class="l">Chamadas abertas</div></div>';
    }
    var bar = el("v12_fin_bar_ui");
    if (bar) {
      var chips = ['<button type="button" class="b sm ' + (!STATE.finGrp ? "p" : "") + '" data-fg-toggle="">Todos</button>'];
      Object.keys(data.group_counts || {}).forEach(function (g) {
        chips.push('<button type="button" class="b sm ' + (STATE.finGrp === g ? "p" : "") + '" data-fg-toggle="' + esc(g) + '">' + esc(g) + " (" + esc(data.group_counts[g]) + ")</button>");
      });
      bar.innerHTML =
        '<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px">' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap">' + chips.join("") + "</div>" +
        '<div style="display:flex;gap:6px"><button type="button" class="b sm ' + (STATE.finView === "b" ? "p" : "") + '" data-fv-toggle="b">Cards</button>' +
        '<button type="button" class="b sm ' + (STATE.finView === "l" ? "p" : "") + '" data-fv-toggle="l">Lista</button></div></div>';
    }
    var content = el("v12_fin_content_ui");
    if (content) {
      if (STATE.finView === "l") {
        content.innerHTML = '<table class="table table-hover"><thead><tr><th>Financiador</th><th>Grupo</th><th>Abertas</th><th>Elegíveis</th><th>Urgentes</th><th>Total</th></tr></thead><tbody>' +
          (data.items || []).map(function (it) {
            return '<tr><td><a href="#" data-fin-jump="' + esc(it.entidade) + '"><b>' + esc(it.entidade) + "</b></a></td><td>" + esc(it.group) +
              "</td><td>" + esc(it.abertas) + "</td><td>" + esc(it.elegiveis) + "</td><td>" + esc(it.urgentes) + "</td><td>" + esc(it.total) + "</td></tr>";
          }).join("") + "</tbody></table>";
      } else {
        content.innerHTML = '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px">' +
          (data.items || []).map(function (it) {
            return '<div class="fcard" data-fin-jump="' + esc(it.entidade) + '" style="cursor:pointer;background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px">' +
              '<div style="display:flex;justify-content:space-between;align-items:center"><b style="color:#0b2a5b">' + esc(it.entidade) + '</b><span class="badge" style="background:' + esc(it.bg) + ';color:' + esc(it.color) + '">' + esc(it.group) + "</span></div>" +
              '<div class="small text-muted mt-1">' + esc(it.pais) + " · " + esc(it.tipo) + "</div>" +
              '<div class="mt-2 d-flex gap-3 small"><span><b>' + esc(it.abertas) + '</b> abertas</span><span><b>' + esc(it.urgentes) + "</b> urgentes</span></div></div>";
          }).join("") + "</div>";
      }
    }
  }

  async function refreshSavedSearches() {
    var res = await apiFetch("/api/saved-searches");
    var box = el("saved_searches_table");
    if (!box) return;
    box.innerHTML = '<table class="table table-hover align-middle"><thead><tr><th>Nome</th><th>Consulta</th><th>Ação</th></tr></thead><tbody>' +
      (res.items || []).map(function (s) {
        return "<tr><td><b>" + esc(s.nome_busca) + '</b></td><td><code>' + esc(s.query_text) + '</code></td>' +
          '<td><button type="button" class="b sm p" data-run-bs="' + esc(s.id) + '">Executar</button></td></tr>';
      }).join("") + "</tbody></table>";
  }

  function statusBadgeHtml(st) {
    var s = String(st || "pendente").toLowerCase();
    if (s === "sucesso") return '<span class="badge bg-success">OK</span>';
    if (s === "suspeito") return '<span class="badge bg-warning text-dark">Suspeito ⚠</span>';
    if (s === "erro") return '<span class="badge bg-danger">Erro</span>';
    if (s === "vazio") return '<span class="badge bg-secondary">Vazio</span>';
    return '<span class="badge bg-light text-dark border">' + esc(s) + "</span>";
  }

  async function refreshCollectionTab() {
    var data = await apiFetch("/api/collect/sources");
    var st = await apiFetch("/api/collect/status");
    var hs = data.health_summary || {};
    if (el("collection_status_ui")) {
      el("collection_status_ui").innerHTML =
        '<div class="alert alert-info mb-0 d-flex flex-wrap gap-3 align-items-center justify-content-between">' +
        '<div>Fontes monitoradas: <b>' + esc(data.total) + '</b> · Status atual: <b>' +
        esc(st.phase || "idle") + "</b> (" + esc(st.completed || 0) + "/" + esc(st.total || 0) + ")</div>" +
        '<div class="d-flex flex-wrap gap-2">' +
        '<span class="badge bg-success">Saudáveis: ' + esc(hs.saudaveis || 0) + "</span>" +
        '<span class="badge bg-warning text-dark">Suspeitas: ' + esc(hs.suspeitas || 0) + "</span>" +
        '<span class="badge bg-danger">Com erro: ' + esc(hs.com_erro || 0) + "</span>" +
        '<span class="badge bg-secondary">Vazias: ' + esc(hs.vazias || 0) + "</span>" +
        "</div></div>";
    }
    if (el("admin_sources_table")) {
      el("admin_sources_table").innerHTML = '<table class="table table-sm table-hover align-middle"><thead><tr><th>ID</th><th>Fonte</th><th>Saúde</th><th>Ativos / Últ.</th><th>Última coleta</th><th>Diagnóstico</th><th>URL</th></tr></thead><tbody>' +
        (data.sources || []).map(function (s) {
          var rowCls = s.last_status === "suspeito" ? ' class="table-warning"' : (s.last_status === "erro" ? ' class="table-danger"' : "");
          return "<tr" + rowCls + "><td><code>" + esc(s.id_fonte) + "</code></td><td><b>" + esc(s.sigla) + "</b> - " + esc(s.nome_fonte) +
            ' <span class="small text-muted">(' + esc(s.pais) + ")</span></td><td>" + statusBadgeHtml(s.last_status) +
            "</td><td class=\"text-nowrap\"><b>" + esc(s.active_count || 0) + "</b> / " + esc(s.last_count || 0) + "</td>" +
            '<td class="small text-nowrap">' + esc((s.last_run || "-").slice(0, 16)) + "</td>" +
            '<td class="small">' + esc((s.last_msg || "-").slice(0, 90)) + "</td>" +
            '<td><a href="' + esc(s.url_oportunidades) + '" target="_blank">Abrir</a></td></tr>';
        }).join("") + "</tbody></table>";
    }
  }

  async function refreshLogsTab() {
    var data = await apiFetch("/api/logs");
    if (el("logs_table")) {
      el("logs_table").innerHTML = '<table class="table table-sm align-middle"><thead><tr><th>Data</th><th>Fonte</th><th>Status</th><th>Registros</th><th>Mensagem</th></tr></thead><tbody>' +
        (data.collection_logs || []).map(function (l) {
          var rowCls = l.status_execucao === "suspeito" ? ' class="table-warning"' : (l.status_execucao === "erro" ? ' class="table-danger"' : "");
          return "<tr" + rowCls + "><td>" + esc(l.data_execucao) + "</td><td>" + esc(l.fonte) + "</td><td>" + statusBadgeHtml(l.status_execucao) + "</td><td>" +
            esc(l.n_registros) + "</td><td>" + esc(l.mensagem) + "</td></tr>";
        }).join("") + "</tbody></table>";
    }
    if (el("user_access_logs_table")) {
      el("user_access_logs_table").innerHTML = '<table class="table table-sm"><thead><tr><th>Data</th><th>E-mail</th><th>Perfil</th><th>Ação</th><th>Detalhes</th></tr></thead><tbody>' +
        (data.access_logs || []).map(function (l) {
          return "<tr><td>" + esc(l.timestamp) + "</td><td>" + esc(l.email) + "</td><td>" + esc(l.role) + "</td><td>" +
            esc(l.action) + "</td><td>" + esc(l.details) + "</td></tr>";
        }).join("") + "</tbody></table>";
    }
  }

  async function refreshDevUsers() {
    var data = await apiFetch("/api/dev/users");
    var q = (el("dev_search_user") ? el("dev_search_user").value : "").toLowerCase();
    var rf = el("dev_filter_role") ? el("dev_filter_role").value : "todos";
    var users = (data.users || []).filter(function (u) {
      if (q && String(u.email || "").toLowerCase().indexOf(q) === -1) return false;
      if (rf !== "todos" && String(u.cargo || "").toLowerCase() !== rf) return false;
      return true;
    });
    if (el("dev_summary_cards_ui")) {
      el("dev_summary_cards_ui").innerHTML = '<div class="badge bg-primary">Total de usuários: ' + esc((data.users || []).length) + "</div>";
    }
    if (el("dev_users_table_container")) {
      el("dev_users_table_container").innerHTML = '<table class="table table-sm align-middle"><thead><tr><th>E-mail</th><th>Cargo</th><th>Alterar</th></tr></thead><tbody>' +
        users.map(function (u) {
          return "<tr><td>" + esc(u.email) + "</td><td>" + esc(u.cargo) + '</td><td><select class="form-select form-select-sm dev-role-sel" data-uid="' + esc(u.id) + '">' +
            ["leitor", "diretoria", "superintendencia", "desenvolvedor"].map(function (r) {
              return '<option value="' + r + '" ' + (u.cargo === r ? "selected" : "") + ">" + r + "</option>";
            }).join("") + "</select></td></tr>";
        }).join("") + "</tbody></table>";
    }
  }

  function renderDevEditaisTable() {
    var box = el("dev_editais_table");
    if (!box) return;
    var q = normText(el("dev_editais_search") ? el("dev_editais_search").value : "");
    var items = (STATE.devEditais || []).filter(function (r) {
      if (!q) return true;
      var hay = normText((r.titulo || "") + " " + (r.entidade || "") + " " + (r.id_registro || "") + " " + (r.campus || ""));
      return hay.indexOf(q) !== -1;
    }).sort(function (a, b) {
      return String(a.titulo || "").localeCompare(String(b.titulo || ""), "pt-BR", { sensitivity: "base" });
    });
    box.innerHTML = '<table class="table table-sm table-hover align-middle"><thead><tr><th>Título</th><th>Entidade</th><th>Prazo</th><th>Situação</th><th>Campi</th><th>Ações</th></tr></thead><tbody>' +
      items.map(function (r) {
        return "<tr><td><b>" + esc(r.titulo) + "</b></td><td>" + esc(r.entidade) + "</td><td>" + esc(r.data_limite_fmt) +
          "</td><td>" + esc(r.status_label) + "</td><td class='small'>" + esc(r.campus) + "</td><td class='text-nowrap'>" +
          '<button type="button" class="b sm" data-dev-edit-edital="' + esc(r.id_registro) + '"><i class="fa-solid fa-pen"></i></button> ' +
          '<button type="button" class="b sm text-danger" data-dev-del-edital="' + esc(r.id_registro) + '"><i class="fa-solid fa-trash"></i></button></td></tr>';
      }).join("") + "</tbody></table>";
  }

  async function refreshDevEditais() {
    var data = await apiFetch("/api/dev/editais");
    STATE.devEditais = data.items || [];
    renderDevEditaisTable();
  }

  async function syncPortalCacheAfterEdit() {
    try {
      var boot = await apiFetch("/api/bootstrap?force=1");
      STATE.bootstrap = boot;
      STATE.allOpportunities = boot.all_opportunities || [];
      STATE.unitMetas = boot.unit_metas || {};
      renderOverview(boot.overview);
    } catch (_e) {}
  }

  async function refreshDevEventos() {
    var data = await apiFetch("/api/dev/eventos");
    STATE.devEventos = data.items || [];
    var box = el("dev_eventos_table");
    if (!box) return;
    if (!STATE.devEventos.length) {
      box.innerHTML = '<div class="alert alert-light border text-muted mb-0">Nenhum evento cadastrado ainda. Clique em <b>Adicionar Evento</b> para incluir o primeiro.</div>';
      return;
    }
    box.innerHTML =
      '<table class="table table-sm table-hover align-middle"><thead><tr>' +
      "<th>Evento / Congresso</th><th>Área / Assunto</th><th>Participantes</th><th>Data</th><th>Submissão</th><th>Local</th><th>Ações</th>" +
      "</tr></thead><tbody>" +
      STATE.devEventos.map(function (ev) {
        return (
          "<tr><td><b>" + esc(ev.nome) + "</b>" + (ev.sigla ? ' <span class="badge bg-light text-dark border">' + esc(ev.sigla) + "</span>" : "") + "</td>" +
          '<td class="small">' + esc(ev.assunto || ev.area || "-") + "</td>" +
          '<td class="small">' + esc(ev.participantes || "-") + "</td>" +
          "<td>" + esc(ev.data_evento || "-") + "</td>" +
          "<td>" + esc(ev.prazo_submissao || "-") + "</td>" +
          "<td>" + esc(ev.local_evento || "-") + "</td>" +
          '<td class="text-nowrap">' +
          '<button type="button" class="b sm" data-dev-edit-evento="' + esc(ev.id) + '"><i class="fa-solid fa-pen"></i></button> ' +
          '<button type="button" class="b sm text-danger" data-dev-del-evento="' + esc(ev.id) + '"><i class="fa-solid fa-trash"></i></button>' +
          "</td></tr>"
        );
      }).join("") +
      "</tbody></table>";
  }

  function openDevEventoModal(row) {
    var modalEl = el("modal_dev_evento");
    if (!modalEl) return;
    var isEdit = !!row;
    el("dev_ev_modal_title").textContent = isEdit ? "Editar Evento / Congresso" : "Adicionar Evento / Congresso";
    el("dev_ev_id").value = isEdit ? String(row.id) : "";
    el("dev_ev_nome").value = isEdit ? (row.nome || "") : "";
    el("dev_ev_sigla").value = isEdit ? (row.sigla || "") : "";
    el("dev_ev_area").value = isEdit ? (row.area || "") : "";
    if (el("dev_ev_assunto")) el("dev_ev_assunto").value = isEdit ? (row.assunto || "") : "";
    if (el("dev_ev_participantes")) el("dev_ev_participantes").value = isEdit ? (row.participantes || "") : "";
    if (el("dev_ev_modalidade")) el("dev_ev_modalidade").value = isEdit ? (row.modalidade || "") : "";
    if (el("dev_ev_instituicao")) el("dev_ev_instituicao").value = isEdit ? (row.instituicao_organizadora || "") : "";
    el("dev_ev_data").value = isEdit ? (row.data_evento || "") : "";
    el("dev_ev_prazo").value = isEdit ? (row.prazo_submissao || "") : "";
    el("dev_ev_local").value = isEdit ? (row.local_evento || "") : "";
    el("dev_ev_url").value = isEdit ? (row.url || "") : "";
    el("dev_ev_descricao").value = isEdit ? (row.descricao || "") : "";
    bootstrap.Modal.getOrCreateInstance(modalEl).show();
  }

  async function refreshDevAll() {
    await refreshDevUsers();
    await refreshDevEditais();
    await refreshDevEventos();
    var aud = await apiFetch("/api/dev/audit");
    if (el("dev_audit_logs_table")) {
      el("dev_audit_logs_table").innerHTML = '<table class="table table-sm"><thead><tr><th>Data</th><th>Ator</th><th>Alvo</th><th>De</th><th>Para</th></tr></thead><tbody>' +
        (aud.logs || []).map(function (l) {
          return "<tr><td>" + esc(l.criado_em) + "</td><td>" + esc(l.ator_email) + "</td><td>" + esc(l.alvo_email) + "</td><td>" +
            esc(l.cargo_anterior) + "</td><td>" + esc(l.cargo_novo) + "</td></tr>";
        }).join("") + "</tbody></table>";
    }
    var perms = await apiFetch("/api/dev/permissions");
    if (el("user_permissions_table")) {
      el("user_permissions_table").innerHTML = '<table class="table table-sm"><thead><tr><th>E-mail</th><th>Cargo</th><th></th></tr></thead><tbody>' +
        (perms.items || []).map(function (p) {
          return "<tr><td>" + esc(p.email) + "</td><td>" + esc(p.role) + '</td><td><button type="button" class="b sm text-danger" data-del-perm="' + esc(p.email) + '">Remover</button></td></tr>';
        }).join("") + "</tbody></table>";
    }
  }

  async function bootstrapPortal(sessionData) {
    STATE.session = sessionData;
    setBusy(true, "Carregando painel...");
    try {
      var boot = await apiFetch("/api/bootstrap");
      STATE.bootstrap = boot;
      STATE.allOpportunities = boot.all_opportunities || [];
      STATE.unitMetas = boot.unit_metas || {};
      renderUserBadge(boot.user);
      emit("radar_set_rbac", {
        is_dev_diretoria: !!boot.user.is_dev_diretoria,
        is_developer: !!boot.user.is_developer
      });
      populateFilterOptions(boot.filters);
      renderOverview(boot.overview);
      renderCategoryChips(boot.categories);
      renderCriteriaTable(boot.criteria_rows);
      setBusy(false);
      Promise.allSettled([
        refreshSavedSearches(),
        apiFetch("/api/bulletins/sem").then(function (bl) {
          if (el("weekly_bulletin_preview_ui")) el("weekly_bulletin_preview_ui").innerHTML = bl.html || "";
        }),
        apiFetch("/api/bulletins/men").then(function (mn) {
          if (el("monthly_review_preview_ui")) el("monthly_review_preview_ui").innerHTML = mn.html || "";
        })
      ]);
    } catch (err) {
      setBusy(false);
      if (window.radarToast) window.radarToast("Erro ao inicializar portal: " + err.message);
    }
  }

  function exportCurrentRows(fmt, rows) {
    if (fmt === "xlsx" || fmt === "csv") {
      if (fmt === "csv") {
        emit("radar_export_payload", {
          format: "csv",
          filename: "qfunding_oportunidades",
          headers: ["Título", "Financiador", "Tipo", "Abrangência", "Prazo", "Aderência", "Situação", "Link"],
          rows: (rows || []).map(function (r) {
            return [r.titulo, r.entidade, r.tipo_oportunidade, r.abrangencia, r.data_limite_fmt, r.score_aderencia + "%", r.status_label, r.link_url];
          })
        });
        return;
      }
    }
    emit("radar_export_payload", {
      format: fmt,
      filename: "qfunding_oportunidades",
      title: "Qfunding · Oportunidades",
      subtitle: "NEI / SENAI CIMATEC",
      footer: "Fonte: Qfunding, NEI/SENAI CIMATEC",
      headers: ["Título", "Financiador", "Prazo", "Aderência", "Situação"],
      rows: (rows || []).map(function (r) {
        return [r.titulo, r.entidade, r.data_limite_fmt, r.score_aderencia + "% (" + r.aderencia_nivel + ")", r.status_label];
      })
    });
  }

  function openDevEditalModal(row) {
    var modalEl = el("modal_dev_edital");
    if (!modalEl) return;
    var isEdit = !!row;
    if (el("dev_ed_modal_title")) el("dev_ed_modal_title").textContent = isEdit ? "Editar Edital" : "Adicionar Edital Manual";
    el("dev_ed_id").value = isEdit ? (row.id_registro || "") : "";
    el("dev_ed_titulo").value = isEdit ? (row.titulo || "") : "";
    el("dev_ed_entidade").value = isEdit ? (row.entidade || "") : "";
    el("dev_ed_tipo").value = isEdit ? (row.tipo_oportunidade || "Fomento à pesquisa") : "Fomento à pesquisa";
    el("dev_ed_status").value = isEdit ? (row.status_oficial || "aberto") : "aberto";
    el("dev_ed_pais").value = isEdit ? (row.pais_origem || "Brasil") : "Brasil";
    el("dev_ed_localidade").value = isEdit ? (row.localidade || "Brasil") : "Brasil";
    el("dev_ed_fluxo").checked = isEdit ? !!row.fluxo_continuo : false;
    el("dev_ed_data_limite").value = (isEdit && !row.fluxo_continuo && row.data_limite) ? String(row.data_limite).slice(0, 10) : "";
    el("dev_ed_valor").value = isEdit && row.valor_financiado != null ? row.valor_financiado : "";
    el("dev_ed_moeda").value = isEdit ? (row.moeda || "BRL") : "BRL";
    el("dev_ed_link").value = isEdit ? (row.link_detalhe || "") : "";
    el("dev_ed_elegibilidade").value = isEdit ? (row.elegibilidade || "") : "";
    el("dev_ed_area").value = isEdit ? (row.area_tematica || "") : "";
    el("dev_ed_kw").value = isEdit ? (row.palavras_chave || "") : "";
    el("dev_ed_descricao").value = isEdit ? (row.descricao_resumida || "") : "";
    el("dev_ed_auto_adherence").checked = true;
    if (el("dev_ed_err")) { el("dev_ed_err").style.display = "none"; el("dev_ed_err").textContent = ""; }
    emit("radar_sync_dev_fluxo", {});
    bootstrap.Modal.getOrCreateInstance(modalEl).show();
  }

  async function switchView(main, sub, unit) {
    STATE.main = main;
    STATE.sub = sub;
    var pane = "p-" + main;
    if (main === "op") {
      if (sub && sub.indexOf("c:") === 0) {
        STATE.activeUnit = unit || sub.slice(2);
        pane = "p-campus";
      } else {
        pane = "p-op";
      }
    } else if (main === "adm") {
      pane = "p-" + (sub || "bs");
    }
    emit("radar_set_view", { main: main, sub: sub, pane: pane, scrollTop: true });
    if (pane === "p-op") await refreshOpportunities(false);
    else if (pane === "p-campus") await refreshUnitView();
    else if (pane === "p-fin") await refreshFinanciadores();
    else if (pane === "p-col") await refreshCollectionTab();
    else if (pane === "p-log") await refreshLogsTab();
    else if (pane === "p-dev") await refreshDevAll();
  }

  function buildClientFallbackDetailHtml(r) {
    if (!r) return "<p>Detalhes temporariamente indisponíveis durante a atualização da base.</p>";
    var st = r.derived_status || "desconhecido";
    var stCls = (st === "aberto" || st === "encerrando") ? "ab" : (st === "encerrado" ? "en" : "n");
    var prazoTxt = r.data_limite_fmt || "Não informado";
    if (prazoTxt === "Não informado" && (r.prazo_tipo === "continuo" || r.fluxo_continuo)) {
      prazoTxt = "Fluxo contínuo" + (r.proximo_corte_fmt && r.proximo_corte_fmt !== "Não informado" ? " (próx. corte: " + r.proximo_corte_fmt + ")" : "");
    }
    var valDisp = r.valor_display || "Não informado";
    var openBtn = r.link_url
      ? '<a class="b p" href="' + esc(r.link_url) + '" target="_blank" rel="noopener" style="text-decoration:none"><i class="fa-solid fa-arrow-up-right-from-square"></i>Abrir edital</a>'
      : "";
    var starBtn = '<button type="button" class="b ' + (r.is_tracked ? "on" : "") + '" data-toggle-star="' + esc(r.id_registro) + '">' +
      (r.is_tracked ? "★ Acompanhando" : "☆ Acompanhar") + "</button>";
    var campiHtml = (r.eco_units && r.eco_units.length)
      ? '<div class="camp">' + r.eco_units.map(function (u) { return "<span>" + esc(u) + "</span>"; }).join("") + "</div>"
      : '<div class="v na">Não informado</div>';
    return "<h3>" + esc(r.titulo || "") + "</h3>" +
      '<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:8px 0 12px"><span class="tg ' + stCls + '">' + esc(r.status_label || st) + "</span>" +
      "<b>" + esc(r.score_aderencia || 0) + "%</b> <span class=\"small text-muted\">" + esc(r.aderencia_nivel || "") + "</span></div>" +
      '<div class="dg">' +
      '<div><div class="k">Instituição financiadora</div><div class="v">' + esc(r.entidade || "") + "</div></div>" +
      '<div><div class="k">Tipo de oportunidade</div><div class="v">' + esc(r.tipo_oportunidade || "Não informado") + "</div></div>" +
      '<div><div class="k">Abrangência</div><div class="v">' + esc(r.abrangencia || "") + "</div></div>" +
      '<div><div class="k">Prazo de inscrição</div><div class="v">' + esc(prazoTxt) + "</div></div>" +
      '<div><div class="k">Valor</div><div class="v">' + esc(valDisp) + "</div></div>" +
      '<div><div class="k">Categoria de pesquisa</div><div class="v">' + esc(r.categoria_pesquisa || "") + "</div></div>" +
      '<div style="grid-column:1/3"><div class="k">Campi aderentes à chamada</div>' + campiHtml + "</div>" +
      "</div>" +
      '<div class="k" style="font-size:10px;font-weight:700;color:#6b7280;margin-top:10px">OBJETO DE FINANCIAMENTO</div>' +
      '<p style="margin:4px 0 14px;line-height:1.5;color:#1f2937">' + esc(r.objeto_curto || "Não informado") + "</p>" +
      '<div class="small text-muted mb-2"><i class="fa-solid fa-rotate"></i> Exibindo dados em cache local enquanto a base finaliza a sincronização.</div>' +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">' + starBtn + openBtn + "</div>";
  }

  function findCachedOppById(id) {
    var lists = [STATE.allOpportunities, STATE.lastRows, STATE.lastUnitRows];
    for (var i = 0; i < lists.length; i++) {
      var arr = lists[i] || [];
      for (var j = 0; j < arr.length; j++) {
        if (String(arr[j].id_registro) === String(id)) return arr[j];
      }
    }
    return null;
  }

  // API compativel com Shiny.setInputValue / Shiny.addCustomMessageHandler usada por auth.js e radar_ui.js
  window.Shiny = {
    shinyapp: {
      isConnected: function () { return true; }
    },
    addCustomMessageHandler: function (name, fn) {
      HANDLERS[name] = fn;
    },
    setInputValue: async function (name, value) {
      try {
        if (name === "btn_login_submit") {
          var lr = await apiFetch("/api/auth/login", { method: "POST", body: JSON.stringify(value) });
          if (lr.success) {
            emit("save_auth_session", lr.session);
            emit("set_auth_state", true);
            await bootstrapPortal(lr.session);
          } else {
            emit("login_failed", { message: lr.message || "Falha no login." });
          }
          return;
        }
        if (name === "btn_signup_submit") {
          var sr = await apiFetch("/api/auth/signup", { method: "POST", body: JSON.stringify(value) });
          if (!sr.success) {
            emit("signup_failed", { message: sr.message });
          } else if (sr.auto_login && sr.session) {
            emit("save_auth_session", sr.session);
            emit("set_auth_state", true);
            await bootstrapPortal(sr.session);
          } else {
            emit("signup_success", { message: sr.message });
          }
          return;
        }
        if (name === "btn_recovery_submit") {
          var rr = await apiFetch("/api/auth/recover", { method: "POST", body: JSON.stringify(value) });
          emit(rr.success ? "recovery_success" : "recovery_failed", { message: rr.message });
          return;
        }
        if (name === "btn_reset_password_submit") {
          var rpr = await apiFetch("/api/auth/reset-password", { method: "POST", body: JSON.stringify(value) });
          emit(rpr.success ? "reset_password_success" : "reset_password_failed", { message: rpr.message });
          return;
        }
        if (name === "restore_auth_session") {
          var rsr = await apiFetch("/api/auth/restore", { method: "POST", body: JSON.stringify(value) });
          if (rsr.success) {
            emit("save_auth_session", rsr.session);
            emit("set_auth_state", true);
            await bootstrapPortal(rsr.session);
          } else {
            emit("restore_auth_failed", {});
          }
          return;
        }
        if (name === "btn_header_logout") {
          await apiFetch("/api/auth/logout", { method: "POST" });
          STATE.session = null;
          emit("clear_auth_session", {});
          return;
        }
        if (name === "v12_nav" && value) {
          await switchView(value.main || "vg", value.sub || "vg", value.unit || "");
          return;
        }
        if (name === "v12_radar_unit_jump" && value) {
          await switchView("op", "c:" + value.unit, value.unit);
          return;
        }
        if (name === "v12_radar_band_toggle" && value) {
          STATE.radarBand = (STATE.radarBand === value.band) ? "" : value.band;
          if (el("v12_radar_band_sel")) el("v12_radar_band_sel").value = STATE.radarBand;
          var rdata = await apiFetch("/api/radar?band=" + encodeURIComponent(STATE.radarBand) + "&abr=" + encodeURIComponent(STATE.radarAbr));
          renderOverview(rdata);
          return;
        }
        if (name === "v12_radar_abr_toggle" && value) {
          STATE.radarAbr = (STATE.radarAbr === value.abr) ? "" : value.abr;
          var adata = await apiFetch("/api/radar?band=" + encodeURIComponent(STATE.radarBand) + "&abr=" + encodeURIComponent(STATE.radarAbr));
          renderOverview(adata);
          return;
        }
        if (name === "v12_open_detail" && value && value.id) {
          var cachedRow = findCachedOppById(value.id);
          if (cachedRow && el("v12_drawer_ui")) {
            el("v12_drawer_ui").innerHTML = buildClientFallbackDetailHtml(cachedRow);
            emit("radar_open_drawer", {});
          } else {
            setBusy(true, "Carregando edital...");
          }
          try {
            var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
            var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 10000) : null;
            var det = await apiFetch("/api/detail/" + encodeURIComponent(value.id), ctrl ? { signal: ctrl.signal } : {});
            if (timer) clearTimeout(timer);
            if (el("v12_drawer_ui")) el("v12_drawer_ui").innerHTML = det.html || "";
            emit("radar_open_drawer", {});
          } catch (detErr) {
            if (!cachedRow) {
              throw detErr;
            }
          } finally {
            setBusy(false);
          }
          return;
        }
        if (name === "v12_toggle_star" && value && value.id) {
          var tr = await apiFetch("/api/track/" + encodeURIComponent(value.id), { method: "POST" });
          (STATE.allOpportunities || []).forEach(function (item) {
            if (String(item.id_registro) === String(value.id)) item.is_tracked = !!tr.tracked;
          });
          emit("radar_toast", { message: tr.tracked ? "Edital adicionado aos acompanhados" : "Edital removido dos acompanhados" });
          if (STATE.main === "op") await refreshOpportunities(false);
          var det2 = await apiFetch("/api/detail/" + encodeURIComponent(value.id));
          if (el("v12_drawer_ui")) el("v12_drawer_ui").innerHTML = det2.html || "";
          return;
        }
        if (name === "v12_adv_payload") {
          STATE.advPayload = value;
          await refreshOpportunities(false);
          return;
        }
        if (name === "v12_unit_eixo") {
          await refreshUnitView();
          return;
        }
        if (name === "v12_fin_view" && value) {
          STATE.finView = value.view || "b";
          await refreshFinanciadores();
          return;
        }
        if (name === "v12_fin_group_toggle" && value) {
          STATE.finGrp = (STATE.finGrp === value.grp) ? "" : (value.grp || "");
          await refreshFinanciadores();
          return;
        }
        if (name === "v12_fin_jump" && value) {
          if (el("filter_funder")) el("filter_funder").value = value.fin || "";
          await switchView("op", "op", "");
          return;
        }
        if (name === "v12_bol_toggle" && value) {
          var bpS = el("bp-sem"), bpM = el("bp-men");
          var btS = el("bt_sem"), btM = el("bt_men");
          if (value.tipo === "sem") {
            if (bpS) bpS.classList.toggle("on");
            if (bpM) bpM.classList.remove("on");
            if (btS) btS.classList.toggle("on");
            if (btM) btM.classList.remove("on");
          } else {
            if (bpM) bpM.classList.toggle("on");
            if (bpS) bpS.classList.remove("on");
            if (btM) btM.classList.toggle("on");
            if (btS) btS.classList.remove("on");
          }
          return;
        }
        if (name === "run_saved_search_id" && value) {
          var bsRes = await apiFetch("/api/saved-searches/" + value + "/run", { method: "POST" });
          if (el("search_query") && bsRes.item) el("search_query").value = bsRes.item.query_text || "";
          await switchView("op", "op", "");
          return;
        }
        if (name === "v12_del_cat" && value) {
          var dc = await apiFetch("/api/categories?tipo=" + encodeURIComponent(value.tipo) + "&nome=" + encodeURIComponent(value.nome), { method: "DELETE" });
          renderCategoryChips(dc.items);
          var boot = await apiFetch("/api/bootstrap");
          populateFilterOptions(boot.filters);
          emit("radar_toast", { message: "Categoria removida" });
          return;
        }
        if (name === "dev_edit_edital_id" && value) {
          var found = STATE.devEditais.find(function (x) { return x.id_registro === value.id; });
          if (found) openDevEditalModal(found);
          return;
        }
        if (name === "dev_del_edital_id" && value) {
          if (window.confirm("Deseja realmente excluir permanentemente este edital da base?")) {
            await apiFetch("/api/dev/editais/" + encodeURIComponent(value.id), { method: "DELETE" });
            emit("radar_toast", { message: "Edital excluído da base" });
            await refreshDevEditais();
            await syncPortalCacheAfterEdit();
          }
          return;
        }
      } catch (err) {
        setBusy(false);
        if (window.radarToast) window.radarToast(err.message || "Erro na requisição");
      }
    }
  };

  function _onBridgeReady(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  // Listeners diretos de botões, selects e modais
  _onBridgeReady(function () {
    if (window.jQuery) {
      setTimeout(function () {
        window.jQuery(document).trigger("shiny:connected").trigger("shiny:sessioninitialized");
      }, 10);
    }
    ["filter_campus", "filter_funder", "filter_status", "filter_type", "filter_cat_pesq", "region_filter", "filter_period_month", "filter_period_year"].forEach(function (id) {
      var node = el(id);
      if (node) node.addEventListener("change", function () {
        if (STATE.main === "op") {
          if (STATE.sub && STATE.sub.indexOf("c:") === 0) refreshUnitView();
          else refreshOpportunities(false);
        }
      });
    });

    if (el("v12_unit_level")) el("v12_unit_level").addEventListener("change", refreshUnitView);
    if (el("btn_search")) el("btn_search").addEventListener("click", function () { refreshOpportunities(true); });
    if (el("search_query")) el("search_query").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); refreshOpportunities(true); }
    });
    if (el("btn_clear_search")) el("btn_clear_search").addEventListener("click", function () {
      if (el("search_query")) el("search_query").value = "";
      refreshOpportunities(false);
    });
    if (el("btn_clear_filters")) el("btn_clear_filters").addEventListener("click", function () {
      ["filter_campus", "filter_funder", "filter_type", "filter_cat_pesq", "region_filter"].forEach(function (id) { if (el(id)) el(id).value = ""; });
      if (el("filter_status")) el("filter_status").value = "aberto";
      if (el("filter_period_month")) el("filter_period_month").value = "todos";
      if (el("filter_period_year")) el("filter_period_year").value = "todos";
      STATE.onlyTracked = false;
      if (typeof window.__radarResetAdv === "function") window.__radarResetAdv(false);
      STATE.advPayload = null;
      refreshOpportunities(false);
    });
    if (el("v12_btn_track_toggle")) el("v12_btn_track_toggle").addEventListener("click", function () {
      STATE.onlyTracked = !STATE.onlyTracked;
      refreshOpportunities(false);
    });
    if (el("btn_hero_explore")) el("btn_hero_explore").addEventListener("click", function () { switchView("op", "op", ""); });
    if (el("v12_chamadas_ver_todas")) el("v12_chamadas_ver_todas").addEventListener("click", function (e) { e.preventDefault(); switchView("op", "op", ""); });
    if (el("v12_goto_cat_tip")) el("v12_goto_cat_tip").addEventListener("click", function (e) { e.preventDefault(); switchView("adm", "cat", ""); });
    document.querySelectorAll("[data-univ-sub]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        STATE.univSubTab = this.getAttribute("data-univ-sub") || "opps";
        syncUniversidadeSubtabs();
      });
    });
    if (el("v12_congressos_search")) el("v12_congressos_search").addEventListener("input", renderUniversidadeCongressos);
    if (el("v12_radar_band_sel")) el("v12_radar_band_sel").addEventListener("change", async function () {
      STATE.radarBand = this.value;
      renderOverview(await apiFetch("/api/radar?band=" + encodeURIComponent(STATE.radarBand) + "&abr=" + encodeURIComponent(STATE.radarAbr)));
    });
    if (el("v12_radar_clear")) el("v12_radar_clear").addEventListener("click", async function (e) {
      e.preventDefault();
      STATE.radarBand = ""; STATE.radarAbr = "";
      if (el("v12_radar_band_sel")) el("v12_radar_band_sel").value = "";
      renderOverview(await apiFetch("/api/radar"));
    });
    if (el("btn_header_logout")) el("btn_header_logout").addEventListener("click", function () {
      window.Shiny.setInputValue("btn_header_logout", Date.now());
    });
    if (el("btn_generate_weekly")) el("btn_generate_weekly").addEventListener("click", async function () {
      var b = await apiFetch("/api/bulletins/sem");
      if (el("weekly_bulletin_preview_ui")) el("weekly_bulletin_preview_ui").innerHTML = b.html || "";
      emit("radar_toast", { message: "Boletim semanal atualizado" });
    });
    if (el("btn_generate_monthly")) el("btn_generate_monthly").addEventListener("click", async function () {
      var b = await apiFetch("/api/bulletins/men");
      if (el("monthly_review_preview_ui")) el("monthly_review_preview_ui").innerHTML = b.html || "";
      emit("radar_toast", { message: "Revisão mensal atualizada" });
    });

    // Exports tabela Todas e Unidade
    [["v12_exp_op_csv", "csv", false], ["v12_exp_op_pdf", "pdf", false], ["v12_exp_op_doc", "doc", false],
     ["v12_exp_unit_csv", "csv", true], ["v12_exp_unit_pdf", "pdf", true], ["v12_exp_unit_doc", "doc", true]].forEach(function (cfg) {
      var btn = el(cfg[0]);
      if (btn) btn.addEventListener("click", function () {
        exportCurrentRows(cfg[1], cfg[2] ? STATE.lastUnitRows : STATE.lastRows);
      });
    });

    // Salvar busca
    if (el("btn_save_search")) el("btn_save_search").addEventListener("click", function () {
      bootstrap.Modal.getOrCreateInstance(el("modal_save_search")).show();
    });
    if (el("confirm_save_search")) el("confirm_save_search").addEventListener("click", async function () {
      try {
        var r = await apiFetch("/api/saved-searches", {
          method: "POST",
          body: JSON.stringify({
            nome_busca: el("save_search_name").value,
            query_text: el("search_query") ? el("search_query").value : "",
            alerta_ativo: !!el("save_search_alert").checked
          })
        });
        bootstrap.Modal.getOrCreateInstance(el("modal_save_search")).hide();
        await refreshSavedSearches();
        emit("radar_toast", { message: "Busca salva!" });
      } catch (err) {
        emit("radar_toast", { message: err.message });
      }
    });

    // Categorias customizadas
    var addCat = async function (tipo, inpId) {
      var inp = el(inpId);
      if (!inp || !inp.value.trim()) return;
      try {
        var res = await apiFetch("/api/categories", { method: "POST", body: JSON.stringify({ tipo: tipo, nome: inp.value.trim() }) });
        inp.value = "";
        renderCategoryChips(res.items);
        populateFilterOptions((await apiFetch("/api/bootstrap")).filters);
        emit("radar_toast", { message: "Categoria adicionada!" });
      } catch (err) {
        emit("radar_toast", { message: err.message });
      }
    };
    if (el("v12_btn_add_cat_op")) el("v12_btn_add_cat_op").addEventListener("click", function () { addCat("oportunidade", "v12_new_cat_op"); });
    if (el("v12_btn_add_cat_pesq")) el("v12_btn_add_cat_pesq").addEventListener("click", function () { addCat("pesquisa", "v12_new_cat_pesq"); });

    // Alterar senha
    if (el("btn_adm_change_pwd")) el("btn_adm_change_pwd").addEventListener("click", async function () {
      var res = await apiFetch("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ new_password: el("adm_pwd_new").value, confirm_password: el("adm_pwd_confirm").value })
      });
      if (el("v12_adm_pwd_feedback")) {
        el("v12_adm_pwd_feedback").innerHTML = '<div class="alert alert-' + (res.success ? "success" : "danger") + ' py-2 mb-0">' + esc(res.message) + "</div>";
      }
    });

    // Coleta manual modal com seleção individual de fontes
    function updateCollectSourcesCount() {
      var boxes = document.querySelectorAll(".collect-src-chk");
      var sel = 0;
      boxes.forEach(function (b) { if (b.checked) sel++; });
      if (el("collect_sources_count")) el("collect_sources_count").textContent = sel + "/" + boxes.length;
    }

    function renderCollectSourcesList(filterTxt) {
      var listEl = el("collect_sources_list");
      if (!listEl) return;
      var q = String(filterTxt || "").trim().toLowerCase();
      var existingChecked = {};
      listEl.querySelectorAll(".collect-src-chk").forEach(function (b) {
        existingChecked[b.value] = b.checked;
      });
      var hasExisting = Object.keys(existingChecked).length > 0;
      listEl.innerHTML = (STATE.collectSources || []).map(function (s) {
        var sid = s.id_fonte || "";
        var lbl = (s.sigla ? s.sigla + " · " : "") + (s.nome_fonte || sid);
        var match = !q || lbl.toLowerCase().indexOf(q) !== -1 || sid.toLowerCase().indexOf(q) !== -1;
        var checked = hasExisting ? !!existingChecked[sid] : true;
        return '<label class="form-check small mb-0" style="display:' + (match ? "flex" : "none") + ';align-items:center;gap:6px;cursor:pointer">' +
          '<input type="checkbox" class="form-check-input collect-src-chk mt-0" value="' + esc(sid) + '"' + (checked ? " checked" : "") + ' />' +
          '<span class="text-truncate" title="' + esc(lbl) + '">' + esc(lbl) + "</span></label>";
      }).join("");
      listEl.querySelectorAll(".collect-src-chk").forEach(function (b) {
        b.addEventListener("change", updateCollectSourcesCount);
      });
      updateCollectSourcesCount();
    }

    if (el("btn_collect_official")) el("btn_collect_official").addEventListener("click", async function () {
      bootstrap.Modal.getOrCreateInstance(el("modal_collect")).show();
      if (!STATE.collectSources || !STATE.collectSources.length) {
        try {
          var sdata = await apiFetch("/api/collect/sources");
          STATE.collectSources = sdata.sources || [];
        } catch (err) {
          emit("radar_toast", { message: err.message || "Erro ao carregar fontes" });
          STATE.collectSources = [];
        }
      }
      renderCollectSourcesList(el("collect_sources_filter") ? el("collect_sources_filter").value : "");
    });
    if (el("collect_sources_filter")) el("collect_sources_filter").addEventListener("input", function () {
      var q = this.value.trim().toLowerCase();
      document.querySelectorAll("#collect_sources_list label").forEach(function (lbl) {
        var txt = (lbl.textContent || "").toLowerCase();
        var val = (lbl.querySelector("input") ? lbl.querySelector("input").value : "").toLowerCase();
        lbl.style.display = (!q || txt.indexOf(q) !== -1 || val.indexOf(q) !== -1) ? "flex" : "none";
      });
    });
    if (el("btn_collect_select_all")) el("btn_collect_select_all").addEventListener("click", function () {
      document.querySelectorAll(".collect-src-chk").forEach(function (b) {
        if (b.closest("label") && b.closest("label").style.display !== "none") b.checked = true;
      });
      updateCollectSourcesCount();
    });
    if (el("btn_collect_select_none")) el("btn_collect_select_none").addEventListener("click", function () {
      document.querySelectorAll(".collect-src-chk").forEach(function (b) {
        if (b.closest("label") && b.closest("label").style.display !== "none") b.checked = false;
      });
      updateCollectSourcesCount();
    });
    if (el("confirm_collect_official")) el("confirm_collect_official").addEventListener("click", async function () {
      var selected = [];
      document.querySelectorAll(".collect-src-chk:checked").forEach(function (b) { selected.push(b.value); });
      if (!selected.length) {
        emit("radar_toast", { message: "Selecione ao menos uma fonte para coletar." });
        return;
      }
      var res = await apiFetch("/api/collect/run", {
        method: "POST",
        body: JSON.stringify({
          sources: selected,
          max_pages: parseInt(el("collect_max_pages").value || "5", 10),
          max_records: parseInt(el("collect_max_records").value || "20", 10),
          use_ai: !!el("collect_use_ai").checked,
          reset_db: !!el("collect_reset_db").checked
        })
      });
      emit("radar_toast", { message: res.message || "Coleta disparada" });
      if (res.started && el("collect_progress_box")) {
        el("collect_progress_box").style.display = "block";
        var timer = setInterval(async function () {
          var st = await apiFetch("/api/collect/status");
          var pct = st.total > 0 ? Math.round((st.completed / st.total) * 100) : 0;
          if (el("collect_progress_bar")) el("collect_progress_bar").style.width = pct + "%";
          if (el("collect_progress_text")) el("collect_progress_text").textContent = (st.current_source || st.phase) + " (" + st.completed + "/" + st.total + ")";
          if (!st.active) {
            clearInterval(timer);
            emit("radar_toast", { message: "Coleta concluída!" });
            await refreshCollectionTab();
          }
        }, 3000);
      }
    });

    // Subtabs Logs & Dev
    document.querySelectorAll("[data-log-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        document.querySelectorAll("[data-log-tab]").forEach(function (b) { b.classList.remove("active"); });
        btn.classList.add("active");
        var isCol = btn.getAttribute("data-log-tab") === "col";
        if (el("logs_table")) el("logs_table").style.display = isCol ? "" : "none";
        if (el("user_access_logs_table")) el("user_access_logs_table").style.display = isCol ? "none" : "";
      });
    });
    document.querySelectorAll("[data-dev-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        document.querySelectorAll("[data-dev-tab]").forEach(function (b) { b.classList.remove("active"); });
        btn.classList.add("active");
        var tgt = btn.getAttribute("data-dev-tab");
        ["acessos", "auditoria", "local", "editais", "eventos"].forEach(function (k) {
          if (el("dev_pane_" + k)) el("dev_pane_" + k).style.display = (k === tgt) ? "" : "none";
        });
        if (tgt === "eventos") refreshDevEventos();
      });
    });

    if (el("dev_search_user")) el("dev_search_user").addEventListener("input", refreshDevUsers);
    if (el("dev_filter_role")) el("dev_filter_role").addEventListener("change", refreshDevUsers);
    if (el("btn_dev_refresh_users")) el("btn_dev_refresh_users").addEventListener("click", refreshDevUsers);
    if (el("btn_dev_refresh_audit")) el("btn_dev_refresh_audit").addEventListener("click", refreshDevAll);
    if (el("btn_save_permission")) el("btn_save_permission").addEventListener("click", async function () {
      await apiFetch("/api/dev/permissions", {
        method: "POST",
        body: JSON.stringify({ email: el("perm_user_email").value, role: el("perm_user_role").value })
      });
      await refreshDevAll();
      emit("radar_toast", { message: "Permissão local salva!" });
    });

    // Dev CRUD modal + role select delegation
    if (el("dev_editais_search")) el("dev_editais_search").addEventListener("input", renderDevEditaisTable);
    if (el("btn_dev_open_add_edital")) el("btn_dev_open_add_edital").addEventListener("click", function () { openDevEditalModal(null); });
    if (el("btn_dev_open_add_evento")) el("btn_dev_open_add_evento").addEventListener("click", function () { openDevEventoModal(null); });
    if (el("btn_dev_collect_eventos")) el("btn_dev_collect_eventos").addEventListener("click", async function () {
      try {
        setBusy(true, "Rastreando eventos acadêmicos...");
        var cr = await apiFetch("/api/dev/eventos/collect", { method: "POST" });
        emit("radar_toast", { message: "Rastreio concluído: " + (cr.saved || 0) + " evento(s) atualizado(s)." });
        await refreshDevEventos();
        if (STATE.activeUnit === "Universidade" && STATE.univSubTab === "congressos") {
          await loadUniversidadeEventos();
        }
      } catch (err) {
        emit("radar_toast", { message: err.message });
      } finally {
        setBusy(false);
      }
    });
    if (el("btn_dev_save_evento")) el("btn_dev_save_evento").addEventListener("click", async function () {
      try {
        var rawId = el("dev_ev_id").value;
        await apiFetch("/api/dev/eventos", {
          method: "POST",
          body: JSON.stringify({
            id: rawId ? parseInt(rawId, 10) : null,
            nome: el("dev_ev_nome").value,
            sigla: el("dev_ev_sigla").value,
            area: el("dev_ev_area").value,
            assunto: el("dev_ev_assunto") ? el("dev_ev_assunto").value : "",
            participantes: el("dev_ev_participantes") ? el("dev_ev_participantes").value : "",
            modalidade: el("dev_ev_modalidade") ? el("dev_ev_modalidade").value : "",
            instituicao_organizadora: el("dev_ev_instituicao") ? el("dev_ev_instituicao").value : "",
            data_evento: el("dev_ev_data").value,
            prazo_submissao: el("dev_ev_prazo").value,
            local_evento: el("dev_ev_local").value,
            url: el("dev_ev_url").value,
            descricao: el("dev_ev_descricao").value
          })
        });
        bootstrap.Modal.getOrCreateInstance(el("modal_dev_evento")).hide();
        emit("radar_toast", { message: "Evento salvo!" });
        await refreshDevEventos();
        if (STATE.activeUnit === "Universidade" && STATE.univSubTab === "congressos") {
          await loadUniversidadeEventos();
        }
      } catch (err) {
        emit("radar_toast", { message: err.message });
      }
    });
    document.addEventListener("click", async function (e) {
      var editEvBtn = e.target.closest("[data-dev-edit-evento]");
      if (editEvBtn) {
        var evId = parseInt(editEvBtn.getAttribute("data-dev-edit-evento"), 10);
        var foundEv = STATE.devEventos.find(function (x) { return Number(x.id) === evId; });
        if (foundEv) openDevEventoModal(foundEv);
        return;
      }
      var delEvBtn = e.target.closest("[data-dev-del-evento]");
      if (delEvBtn) {
        var delId = parseInt(delEvBtn.getAttribute("data-dev-del-evento"), 10);
        if (window.confirm("Deseja realmente excluir este evento?")) {
          await apiFetch("/api/dev/eventos/" + encodeURIComponent(delId), { method: "DELETE" });
          emit("radar_toast", { message: "Evento excluído!" });
          await refreshDevEventos();
          if (STATE.activeUnit === "Universidade" && STATE.univSubTab === "congressos") {
            await loadUniversidadeEventos();
          }
        }
      }
    });
    document.addEventListener("change", async function (e) {
      var sel = e.target.closest(".dev-role-sel");
      if (sel) {
        var r = await apiFetch("/api/dev/users/role", { method: "POST", body: JSON.stringify({ user_id: sel.getAttribute("data-uid"), cargo: sel.value }) });
        emit("radar_toast", { message: r.message || "Cargo atualizado" });
      }
    });
    document.addEventListener("click", async function (e) {
      var btnSave = e.target.closest("#btn_dev_save_edital");
      if (btnSave) {
        e.preventDefault();
        var origHtml = btnSave.innerHTML;
        var errBox = el("dev_ed_err");
        if (errBox) { errBox.style.display = "none"; errBox.textContent = ""; }
        btnSave.disabled = true;
        btnSave.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Salvando...';
        try {
          var valRaw = String(el("dev_ed_valor").value || "").trim().replace(",", ".");
          var parsedVal = valRaw ? parseFloat(valRaw) : null;
          if (valRaw && !Number.isFinite(parsedVal)) {
            throw new Error("Valor estimado inválido.");
          }
          var res = await apiFetch("/api/dev/editais", {
            method: "POST",
            body: JSON.stringify({
              id_registro: el("dev_ed_id").value || null,
              titulo: el("dev_ed_titulo").value,
              entidade: el("dev_ed_entidade").value,
              tipo_oportunidade: el("dev_ed_tipo").value,
              status_oficial: el("dev_ed_status").value,
              pais_origem: el("dev_ed_pais").value,
              localidade: el("dev_ed_localidade").value,
              data_limite: el("dev_ed_fluxo").checked ? null : (el("dev_ed_data_limite").value || null),
              fluxo_continuo: !!el("dev_ed_fluxo").checked,
              link_detalhe: el("dev_ed_link").value,
              valor_financiado: parsedVal,
              moeda: el("dev_ed_moeda").value,
              elegibilidade: el("dev_ed_elegibilidade").value,
              area_tematica: el("dev_ed_area").value,
              palavras_chave: el("dev_ed_kw").value,
              descricao_resumida: el("dev_ed_descricao").value,
              auto_adherence: !!el("dev_ed_auto_adherence").checked
            })
          });
          bootstrap.Modal.getOrCreateInstance(el("modal_dev_edital")).hide();
          emit("radar_toast", { message: "Edital salvo! Aderência: " + (res.campus || "A classificar") });
          await refreshDevEditais();
          syncPortalCacheAfterEdit();
        } catch (err) {
          var msg = (err && err.message) || "Erro ao salvar edital.";
          if (errBox) { errBox.textContent = msg; errBox.style.display = "block"; }
          emit("radar_toast", { message: msg });
        } finally {
          btnSave.disabled = false;
          btnSave.innerHTML = origHtml;
        }
        return;
      }
      var sortTh = e.target.closest(".radar-sort-th");
      if (sortTh) {
        var tblId = sortTh.getAttribute("data-sort-table");
        var col = sortTh.getAttribute("data-sort-col");
        var showObj = sortTh.getAttribute("data-show-obj") === "1";
        var prev = STATE.tableSort[tblId] || { col: "", dir: "desc" };
        var defaultDir = (col === "valor" || col === "aderencia") ? "desc" : "asc";
        var nextDir = (prev.col === col) ? (prev.dir === "asc" ? "desc" : "asc") : defaultDir;
        STATE.tableSort[tblId] = { col: col, dir: nextDir };
        renderOppTable(tblId, tblId === "v12_unit_table" ? STATE.lastUnitRows : STATE.lastRows, showObj);
        return;
      }
      var delP = e.target.closest("[data-del-perm]");
      if (delP) {
        await apiFetch("/api/dev/permissions?email=" + encodeURIComponent(delP.getAttribute("data-del-perm")), { method: "DELETE" });
        await refreshDevAll();
      }
    });
  });
})();
