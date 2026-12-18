/* Radar da Inovacao - v12 Client Interactivity */
(function () {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  function escHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c];
    });
  }

  var toastTimer = null;
  window.radarToast = function (msg) {
    var el = $("radar_toast");
    if (!el || !msg) return;
    el.textContent = String(msg);
    el.classList.add("on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      el.classList.remove("on");
    }, 2800);
  };

  window.openRadarDrawer = function () {
    var d = $("drawer");
    var sh = $("shade");
    if (d) d.classList.add("on");
    if (sh) sh.classList.add("on");
  };

  window.closeRadarDrawer = function () {
    var d = $("drawer");
    var sh = $("shade");
    if (d) d.classList.remove("on");
    if (sh) sh.classList.remove("on");
  };

  function dlBlob(name, content, mime) {
    var blob = new Blob([content], { type: mime || "text/plain;charset=utf-8" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      URL.revokeObjectURL(a.href);
      a.remove();
    }, 250);
  }

  function loadScriptOnce(url) {
    return new Promise(function (resolve, reject) {
      var existing = document.querySelector('script[src="' + url + '"]');
      if (existing) {
        if (existing.getAttribute("data-loaded") === "1") {
          resolve();
          return;
        }
        existing.addEventListener("load", resolve, { once: true });
        existing.addEventListener("error", reject, { once: true });
        return;
      }
      var s = document.createElement("script");
      s.src = url;
      s.onload = function () {
        s.setAttribute("data-loaded", "1");
        resolve();
      };
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  function buildExportTableHtml(x) {
    var headers = Array.isArray(x.headers) ? x.headers : [];
    var rows = Array.isArray(x.rows) ? x.rows : [];
    return (
      '<h2 style="font-family:Arial;color:#0b2a5b">' + escHtml(x.title || "") + "</h2>" +
      '<p style="font-family:Arial;font-size:10pt;color:#555">' + escHtml(x.subtitle || "") + "</p>" +
      '<table border="1" cellspacing="0" cellpadding="5" style="border-collapse:collapse;font-family:Arial;font-size:9pt;width:100%">' +
      '<tr style="background:#0b2a5b;color:#fff">' +
      headers.map(function (h) { return "<th>" + escHtml(h) + "</th>"; }).join("") +
      "</tr>" +
      rows.map(function (r) {
        return "<tr>" + r.map(function (c) { return "<td>" + escHtml(c) + "</td>"; }).join("") + "</tr>";
      }).join("") +
      "</table>" +
      '<p style="font-family:Arial;font-size:8pt;color:#777">' + escHtml(x.footer || "") + "</p>"
    );
  }

  async function handleExportPayload(x) {
    if (!x || !x.format) return;
    var headers = Array.isArray(x.headers) ? x.headers : [];
    var rows = Array.isArray(x.rows) ? x.rows : [];
    var fmt = String(x.format).toLowerCase();
    var baseName = x.filename || "radar-oportunidades";

    if (fmt === "csv") {
      var lines = [headers].concat(rows).map(function (r) {
        return r.map(function (c) {
          return '"' + String(c == null ? "" : c).replace(/"/g, '""') + '"';
        }).join(";");
      }).join("\r\n");
      dlBlob(baseName + ".csv", "\uFEFF" + lines, "text/csv;charset=utf-8");
      window.radarToast(rows.length + " oportunidades exportadas em CSV");
      return;
    }

    if (fmt === "doc") {
      var docHtml =
        '<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word">' +
        '<head><meta charset="utf-8"><style>@page{size:29.7cm 21cm;margin:1.5cm}</style></head><body>' +
        buildExportTableHtml(x) +
        "</body></html>";
      dlBlob(baseName + ".doc", docHtml, "application/msword;charset=utf-8");
      window.radarToast(rows.length + " oportunidades exportadas em Word");
      return;
    }

    if (fmt === "pdf") {
      try {
        if (!window.jspdf) {
          await loadScriptOnce("https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js");
          await loadScriptOnce("https://cdnjs.cloudflare.com/ajax/libs/jspdf-autotable/3.8.2/jspdf.plugin.autotable.min.js");
        }
        var jsPDFCtor = (window.jspdf && window.jspdf.jsPDF) || window.jsPDF;
        if (!jsPDFCtor) throw new Error("jsPDF unavailable");
        var doc = new jsPDFCtor({ orientation: "landscape", unit: "pt", format: "a4" });
        var cl = function (s) {
          return String(s == null ? "" : s).replace(/[\u2265\u2264\u2013\u2014]/g, function (m) {
            return { "\u2265": ">=", "\u2264": "<=", "\u2013": "-", "\u2014": "-" }[m] || m;
          });
        };
        doc.setFont("helvetica", "bold");
        doc.setFontSize(15);
        doc.setTextColor(11, 42, 91);
        doc.text(cl(x.title || ""), 36, 40);
        doc.setFont("helvetica", "normal");
        doc.setFontSize(9);
        doc.setTextColor(90);
        doc.text(cl(x.subtitle || ""), 36, 56);
        doc.autoTable({
          head: [headers.map(cl)],
          body: rows.map(function (r) { return r.map(cl); }),
          startY: 68,
          styles: { fontSize: 8, cellPadding: 4, valign: "middle" },
          headStyles: { fillColor: [11, 42, 91], textColor: 255 },
          alternateRowStyles: { fillColor: [245, 247, 250] },
          margin: { left: 36, right: 36 },
          didDrawPage: function () {
            doc.setFontSize(7.5);
            doc.setTextColor(120);
            doc.text(cl(x.footer || ""), 36, doc.internal.pageSize.getHeight() - 18);
          }
        });
        doc.save(baseName + ".pdf");
        window.radarToast(rows.length + " oportunidades exportadas em PDF");
      } catch (err) {
        var w = window.open("", "_blank");
        if (!w) {
          window.radarToast("Permita pop-ups para gerar o PDF");
          return;
        }
        w.document.write(
          '<html><head><meta charset="utf-8"><title>' + escHtml(x.title || "") +
          "</title><style>@page{size:landscape;margin:1.2cm}</style></head><body>" +
          buildExportTableHtml(x) +
          "<script>setTimeout(function(){window.print()},300)<\/script></body></html>"
        );
        w.document.close();
        window.radarToast("Use Salvar como PDF na janela de impressao");
      }
    }
  }

  function updateTickerDuration() {
    var tr = document.querySelector("#v12_ticker_ui .tr2, .tick .tr2");
    if (!tr) return;
    requestAnimationFrame(function () {
      var w = tr.scrollWidth / 2;
      if (w > 0) {
        tr.style.animationDuration = Math.max(480, w / 25).toFixed(1) + "s";
      }
    });
  }
  window.radarUpdateTickerDuration = updateTickerDuration;

  function registerShinyHandlers() {
    if (!window.Shiny || window.__radarV12ShinyInit) return;
    window.__radarV12ShinyInit = true;

    Shiny.addCustomMessageHandler("radar_toast", function (payload) {
      var msg = typeof payload === "string" ? payload : (payload && payload.message);
      window.radarToast(msg);
    });

    Shiny.addCustomMessageHandler("radar_open_drawer", function (_payload) {
      window.openRadarDrawer();
    });

    Shiny.addCustomMessageHandler("radar_close_drawer", function (_payload) {
      window.closeRadarDrawer();
    });

    Shiny.addCustomMessageHandler("radar_export_payload", function (payload) {
      handleExportPayload(payload);
    });

    Shiny.addCustomMessageHandler("radar_download_file", function (payload) {
      if (!payload || !payload.filename) return;
      dlBlob(payload.filename, payload.content || "", payload.mime || "text/plain;charset=utf-8");
      if (payload.toast) window.radarToast(payload.toast);
    });

    Shiny.addCustomMessageHandler("radar_toggle_sidebar", function (payload) {
      var w = $("wrap");
      if (!w) return;
      if (payload && payload.collapsed) w.classList.add("col");
      else w.classList.remove("col");
    });

    Shiny.addCustomMessageHandler("radar_close_adv", function (_payload) {
      var adv = $("adv_box");
      var btn = $("bAdv");
      if (adv) adv.classList.remove("on");
      if (btn) btn.classList.remove("on");
    });

    Shiny.addCustomMessageHandler("radar_reset_unit_eixo", function (_payload) {
      var inp = $("v12_unit_eixo");
      if (inp) inp.value = "";
      if (window.Shiny) Shiny.setInputValue("v12_unit_eixo", "", { priority: "event" });
    });

    Shiny.addCustomMessageHandler("radar_reset_adv_rows", function (_payload) {
      if (typeof window.__radarResetAdv === "function") window.__radarResetAdv(false);
    });

    Shiny.addCustomMessageHandler("radar_set_view", function (p) {
      if (!p || !p.main || !p.pane) return;
      var root = $("app_shell_root");
      var wrap = $("wrap");
      var sbox = $("sbox");
      var kpis = $("kpis");
      var kpisF = $("kpisF");
      var subOp = $("sub-op");
      var subAdm = $("sub-adm");
      if (root) root.classList.toggle("is-vg", p.main === "vg");
      if (wrap) wrap.classList.toggle("nos", p.main !== "op");
      if (sbox) sbox.style.display = p.main === "op" ? "" : "none";
      if (kpis) kpis.style.display = p.main === "op" ? "" : "none";
      if (kpisF) kpisF.style.display = p.main === "fin" ? "" : "none";
      if (subOp) subOp.classList.toggle("on", p.main === "op");
      if (subAdm) subAdm.classList.toggle("on", p.main === "adm");

      document.querySelectorAll("#tl button").forEach(function (b) {
        b.classList.toggle("on", b.getAttribute("data-v12-main") === p.main);
      });
      document.querySelectorAll(".sub button").forEach(function (b) {
        var subVal = b.getAttribute("data-v12-sub");
        b.classList.toggle("on", subVal === p.sub);
      });
      document.querySelectorAll(".pane").forEach(function (el) {
        el.classList.toggle("on", el.id === p.pane);
      });

      if (window.jQuery && window.jQuery.fn && window.jQuery.fn.dataTable) {
        setTimeout(function () {
          try { window.jQuery.fn.dataTable.tables({ visible: true, api: true }).columns.adjust(); } catch (err) {}
          window.dispatchEvent(new Event("resize"));
        }, 50);
      }
      if (p.scrollTop) window.scrollTo({ top: 0, behavior: "smooth" });
    });

    Shiny.addCustomMessageHandler("radar_set_rbac", function (p) {
      var isDevDir = !!(p && p.is_dev_diretoria);
      var isDev = !!(p && p.is_developer);
      document.querySelectorAll('[data-rbac="dir"]').forEach(function (el) {
        el.style.display = isDevDir ? "" : "none";
      });
      document.querySelectorAll('[data-rbac="dev"]').forEach(function (el) {
        el.style.display = isDev ? "" : "none";
      });
    });

    Shiny.addCustomMessageHandler("radar_sync_dev_fluxo", function (_payload) {
      var applySync = function () {
        var cb = $("dev_ed_fluxo");
        var dl = $("dev_ed_data_limite");
        if (!cb || !dl) return;
        dl.disabled = !!cb.checked;
        if (cb.checked) {
          dl.value = "";
          if (window.Shiny) Shiny.setInputValue("dev_ed_data_limite", "", { priority: "event" });
        }
      };
      setTimeout(applySync, 60);
    });
  }

  // Advanced filter rows state (v12)
  var ADV_FIELDS = [
    "Palavras-chave e temas",
    "Título",
    "Instituição financiadora",
    "Tipo de oportunidade",
    "País ou abrangência",
    "Campus"
  ];
  var ADV_ROWS = [
    { op: "E", f: "Palavras-chave e temas", v: ["", "", ""] },
    { op: "E", f: "Instituição financiadora", v: ["", "", ""] }
  ];

  function renderAdvRows() {
    var box = $("arows");
    if (!box) return;
    box.innerHTML = ADV_ROWS.map(function (r, i) {
      var opHtml = i
        ? '<select data-adv-op="' + i + '"><option' + (r.op === "E" ? " selected" : "") + '>E</option><option' + (r.op === "OU" ? " selected" : "") + ">OU</option></select>"
        : "<span>Onde</span>";
      var fHtml = '<select data-adv-rf="' + i + '">' + ADV_FIELDS.map(function (f) {
        return "<option" + (f === r.f ? " selected" : "") + ">" + escHtml(f) + "</option>";
      }).join("") + "</select>";
      return (
        '<div class="arow">' +
        opHtml +
        fHtml +
        '<input data-adv-rv="' + i + '" data-j="0" value="' + escHtml(r.v[0]) + '" placeholder="termo">' +
        "<span>ou</span>" +
        '<input data-adv-rv="' + i + '" data-j="1" value="' + escHtml(r.v[1]) + '">' +
        "<span>ou</span>" +
        '<input data-adv-rv="' + i + '" data-j="2" value="' + escHtml(r.v[2]) + '">' +
        '<button type="button" class="x" data-adv-rm="' + i + '" title="Remover linha">&times;</button>' +
        "</div>"
      );
    }).join("");
  }

  window.__radarResetAdv = function (sendToShiny) {
    ADV_ROWS = [
      { op: "E", f: "Palavras-chave e temas", v: ["", "", ""] },
      { op: "E", f: "Instituição financiadora", v: ["", "", ""] }
    ];
    renderAdvRows();
    var p = $("aPrazo");
    var de = $("aDe");
    var ate = $("aAte");
    var per = $("aPer");
    if (p) p.value = "";
    if (de) de.value = "";
    if (ate) ate.value = "";
    if (per) per.classList.remove("on");
    if (sendToShiny && window.Shiny) {
      Shiny.setInputValue("v12_adv_payload", { rows: ADV_ROWS, prazo: "", de: "", ate: "", ts: Date.now() }, { priority: "event" });
    }
  };

  function bindGlobalEvents() {
    if (window.__radarV12DomBound) return;
    window.__radarV12DomBound = true;

    document.addEventListener("click", function (e) {
      var t = e.target;

      // ? Ajuda popover
      if (t.closest("#bHelp")) {
        e.stopPropagation();
        var hm = $("helpm");
        if (hm) hm.classList.toggle("on");
        return;
      }
      if (!t.closest("#helpm")) {
        var hm2 = $("helpm");
        if (hm2) hm2.classList.remove("on");
      }

      // Drawer close
      if (t.closest("#dx, #closeD") || t.id === "shade") {
        window.closeRadarDrawer();
        return;
      }

      // Sidebar collapse / open
      if (t.closest("#colF")) {
        var w = $("wrap");
        if (w) w.classList.add("col");
        return;
      }
      if (t.closest("#openF")) {
        var w2 = $("wrap");
        if (w2) w2.classList.remove("col");
        return;
      }

      // Advanced filter box toggle + rows controls
      if (t.closest("#bAdv")) {
        var adv = $("adv_box");
        var btn = $("bAdv");
        if (adv && btn) {
          adv.classList.toggle("on");
          btn.classList.toggle("on", adv.classList.contains("on"));
          if (adv.classList.contains("on")) renderAdvRows();
        }
        return;
      }
      if (t.closest("#addAdvRow")) {
        ADV_ROWS.push({ op: "E", f: "Palavras-chave e temas", v: ["", "", ""] });
        renderAdvRows();
        return;
      }
      var advRm = t.closest("[data-adv-rm]");
      if (advRm) {
        var idx = parseInt(advRm.getAttribute("data-adv-rm"), 10);
        ADV_ROWS.splice(idx, 1);
        if (!ADV_ROWS.length) ADV_ROWS = [{ op: "E", f: "Palavras-chave e temas", v: ["", "", ""] }];
        renderAdvRows();
        return;
      }
      if (t.closest("#advApply")) {
        var p = $("aPrazo") ? $("aPrazo").value : "";
        var de = $("aDe") ? $("aDe").value : "";
        var ate = $("aAte") ? $("aAte").value : "";
        if (window.Shiny) {
          Shiny.setInputValue("v12_adv_payload", { rows: ADV_ROWS, prazo: p, de: de, ate: ate, ts: Date.now() }, { priority: "event" });
        }
        window.radarToast("Filtros avançados aplicados");
        return;
      }
      if (t.closest("#advClear")) {
        window.__radarResetAdv(true);
        return;
      }

      // Navigation tabs & sub-tabs
      var navMain = t.closest("[data-v12-main]");
      if (navMain && window.Shiny) {
        Shiny.setInputValue("v12_nav", { main: navMain.getAttribute("data-v12-main"), sub: navMain.getAttribute("data-v12-default-sub") || "", ts: Date.now() }, { priority: "event" });
        return;
      }
      var navSub = t.closest("[data-v12-sub]");
      if (navSub && window.Shiny) {
        Shiny.setInputValue("v12_nav", { main: navSub.getAttribute("data-v12-parent") || "", sub: navSub.getAttribute("data-v12-sub"), unit: navSub.getAttribute("data-v12-unit") || "", ts: Date.now() }, { priority: "event" });
        return;
      }

      // Bulletin toggle & Financiadores view toggle
      var btEl = t.closest("[data-bt-toggle]");
      if (btEl && window.Shiny) {
        Shiny.setInputValue("v12_bol_toggle", { tipo: btEl.getAttribute("data-bt-toggle"), ts: Date.now() }, { priority: "event" });
        return;
      }
      var fvEl = t.closest("[data-fv-toggle]");
      if (fvEl && window.Shiny) {
        Shiny.setInputValue("v12_fin_view", { view: fvEl.getAttribute("data-fv-toggle"), ts: Date.now() }, { priority: "event" });
        return;
      }

      // Collapsible deadline groups in Chamadas abertas
      var pgBtn = t.closest("[data-pg-toggle]");
      if (pgBtn) {
        var grp = pgBtn.closest(".pg2");
        if (grp) grp.classList.toggle("op");
        return;
      }

      // Open detail drawer trigger (blip, ticker item, row, or Consultar)
      var openEl = t.closest("[data-open-id]");
      if (openEl && window.Shiny) {
        if (openEl.tagName === "A" || (t && t.closest && t.closest("a[href='#']"))) {
          e.preventDefault();
        }
        var oppId = openEl.getAttribute("data-open-id");
        if (oppId) {
          Shiny.setInputValue("v12_open_detail", { id: oppId, ts: Date.now() }, { priority: "event" });
        }
        return;
      }

      // Toggle star tracking (drawer button + table stars)
      var starEl = t.closest("[data-toggle-star], [data-star-id]");
      if (starEl && window.Shiny) {
        e.stopPropagation();
        var sId = starEl.getAttribute("data-toggle-star") || starEl.getAttribute("data-star-id");
        if (sId) {
          Shiny.setInputValue("v12_toggle_star", { id: sId, ts: Date.now() }, { priority: "event" });
        }
        return;
      }

      // Radar unit pill jump
      var ecoEl = t.closest("[data-radar-unit], [data-eco-jump]");
      if (ecoEl && window.Shiny) {
        var u = ecoEl.getAttribute("data-radar-unit") || ecoEl.getAttribute("data-eco-jump");
        if (u) {
          Shiny.setInputValue("v12_radar_unit_jump", { unit: u, ts: Date.now() }, { priority: "event" });
        }
        return;
      }

      // Radar legend clicks (band or abrangencia)
      var rpEl = t.closest("[data-rp]");
      if (rpEl && window.Shiny) {
        Shiny.setInputValue("v12_radar_band_toggle", { band: rpEl.getAttribute("data-rp"), ts: Date.now() }, { priority: "event" });
        return;
      }
      var raEl = t.closest("[data-ra]");
      if (raEl && window.Shiny) {
        Shiny.setInputValue("v12_radar_abr_toggle", { abr: raEl.getAttribute("data-ra"), ts: Date.now() }, { priority: "event" });
        return;
      }

      // Financiador jump & group filter
      var finEl = t.closest("[data-fin-jump]");
      if (finEl && window.Shiny) {
        Shiny.setInputValue("v12_fin_jump", { fin: finEl.getAttribute("data-fin-jump"), ts: Date.now() }, { priority: "event" });
        return;
      }
      var fgEl = t.closest("[data-fg-toggle]");
      if (fgEl && window.Shiny) {
        Shiny.setInputValue("v12_fin_group_toggle", { grp: fgEl.getAttribute("data-fg-toggle"), ts: Date.now() }, { priority: "event" });
        return;
      }

      // Institutional links placeholder toast
      if (t.closest("[data-inst-msg]")) {
        e.preventDefault();
        window.radarToast("Pagina institucional a definir com a Comunicacao");
        return;
      }

      // Footer glossary shortcut -> triggers manual download
      if (t.closest("[data-manual-dl]")) {
        e.preventDefault();
        var dlBtn = $("btn_download_user_manual");
        if (dlBtn) dlBtn.click();
        return;
      }

      // Run saved search from Administracao
      var runBs = t.closest("[data-run-bs]");
      if (runBs && window.Shiny) {
        var bid = parseInt(runBs.getAttribute("data-run-bs"), 10);
        if (!isNaN(bid)) {
          Shiny.setInputValue("run_saved_search_id", bid, { priority: "event" });
        }
        return;
      }

      // Remove custom category chip (Administracao -> Categorias)
      var delCat = t.closest("[data-del-cat-nome]");
      if (delCat && window.Shiny) {
        e.stopPropagation();
        Shiny.setInputValue("v12_del_cat", {
          tipo: delCat.getAttribute("data-del-cat-tipo") || "",
          nome: delCat.getAttribute("data-del-cat-nome") || "",
          ts: Date.now()
        }, { priority: "event" });
        return;
      }

      // Dev Panel CRUD: Edit & Delete opportunity
      var devEdit = t.closest("[data-dev-edit-edital]");
      if (devEdit && window.Shiny) {
        Shiny.setInputValue("dev_edit_edital_id", {
          id: devEdit.getAttribute("data-dev-edit-edital") || "",
          ts: Date.now()
        }, { priority: "event" });
        return;
      }
      var devDel = t.closest("[data-dev-del-edital]");
      if (devDel && window.Shiny) {
        Shiny.setInputValue("dev_del_edital_id", {
          id: devDel.getAttribute("data-dev-del-edital") || "",
          ts: Date.now()
        }, { priority: "event" });
        return;
      }
    });

    // Advanced row input/change & unit eixo & date period picker
    document.addEventListener("input", function (e) {
      var t = e.target;
      if (t && t.id === "v12_unit_eixo" && window.Shiny) {
        Shiny.setInputValue("v12_unit_eixo", t.value, { priority: "event" });
        return;
      }
      if (t && t.hasAttribute("data-adv-rv")) {
        var i = parseInt(t.getAttribute("data-adv-rv"), 10);
        var j = parseInt(t.getAttribute("data-j"), 10);
        if (ADV_ROWS[i]) ADV_ROWS[i].v[j] = t.value;
      }
    });

    document.addEventListener("change", function (e) {
      var t = e.target;
      if (t && t.id === "dev_ed_fluxo") {
        var dl = $("dev_ed_data_limite");
        if (dl) {
          dl.disabled = !!t.checked;
          if (t.checked) {
            dl.value = "";
            if (window.Shiny) Shiny.setInputValue("dev_ed_data_limite", "", { priority: "event" });
          }
        }
        return;
      }
      if (t && t.id === "aPrazo") {
        var per = $("aPer");
        if (per) per.classList.toggle("on", t.value === "per");
        return;
      }
      if (t && t.hasAttribute("data-adv-rf")) {
        var i = parseInt(t.getAttribute("data-adv-rf"), 10);
        if (ADV_ROWS[i]) ADV_ROWS[i].f = t.value;
        return;
      }
      if (t && t.hasAttribute("data-adv-op")) {
        var k = parseInt(t.getAttribute("data-adv-op"), 10);
        if (ADV_ROWS[k]) ADV_ROWS[k].op = t.value;
      }
    });

    // Escape closes drawer and help popover
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        window.closeRadarDrawer();
        var hm = $("helpm");
        if (hm) hm.classList.remove("on");
      }
      // Enter inside quick search box triggers Buscar
      if (e.key === "Enter" && e.target && e.target.id === "search_query") {
        var btn = $("btn_search");
        if (btn) btn.click();
      }
      if (e.key === "Enter" && e.target && e.target.closest("#arows")) {
        var ab = $("advApply");
        if (ab) ab.click();
      }
    });

    // Radar hover tooltip + cross-highlight with Chamadas abertas
    document.addEventListener("mouseover", function (e) {
      var blip = e.target.closest("[data-blip]");
      if (blip) {
        var w = blip.closest(".radw");
        var tip = w ? w.querySelector(".rtip") : $("rtip");
        if (!w || !tip) return;
        var titulo = blip.getAttribute("data-tip-title") || "";
        var fin = blip.getAttribute("data-tip-fin") || "";
        var uni = blip.getAttribute("data-tip-unit") || blip.getAttribute("data-c") || "";
        var abr = blip.getAttribute("data-tip-abr") || "";
        var prazo = blip.getAttribute("data-tip-prazo") || "";
        var val = blip.getAttribute("data-tip-val") || "Não informado";
        var ader = blip.getAttribute("data-tip-ad") || "";
        tip.innerHTML =
          "<b>" + escHtml(titulo) + "</b>" +
          escHtml(fin) + " &middot; " + escHtml(uni) + "<br>" +
          "Abrangência: " + escHtml(abr) + "<br>" +
          "Prazo: " + escHtml(prazo) + "<br>" +
          "Valor: " + escHtml(val) + (ader ? " &middot; Aderência: " + escHtml(ader) : "");
        var rb = w.getBoundingClientRect();
        var cb = blip.getBoundingClientRect();
        var lx = cb.left - rb.left + cb.width / 2 + 12;
        var ty = cb.top - rb.top - 10;
        if (lx + 260 > rb.width) lx = cb.left - rb.left - 272;
        tip.style.left = Math.max(0, lx) + "px";
        tip.style.top = Math.max(0, ty) + "px";
        tip.classList.add("on");
        var bid = blip.getAttribute("data-blip");
        document.querySelectorAll('[data-pz="' + bid + '"]').forEach(function (n) {
          n.classList.add("on");
        });
        return;
      }

      // Hover on Chamadas abertas row highlights radar blip
      var pz = e.target.closest("[data-pz]");
      if (pz) {
        document.querySelectorAll(".bl.on").forEach(function (n) { n.classList.remove("on"); });
        var pid = pz.getAttribute("data-pz");
        if (pid) {
          document.querySelectorAll('.bl[data-blip="' + pid + '"]').forEach(function (n) {
            n.classList.add("on");
          });
        }
        return;
      }

      // Hover on radar legend dims non-matching blips
      var legItem = e.target.closest(".rleg [data-rp], .rleg [data-ra]");
      if (legItem) {
        var rp = legItem.getAttribute("data-rp");
        var ra = legItem.getAttribute("data-ra");
        document.querySelectorAll(".bl").forEach(function (g) {
          var match = rp ? g.getAttribute("data-b") === rp : g.getAttribute("data-a") === ra;
          g.classList.toggle("dim", !match);
        });
      }
    });

    document.addEventListener("mouseout", function (e) {
      if (e.target.closest("[data-blip]")) {
        document.querySelectorAll(".rtip.on").forEach(function (t) { t.classList.remove("on"); });
        document.querySelectorAll(".pz.on").forEach(function (n) { n.classList.remove("on"); });
      }
      if (e.target.closest("[data-pz]")) {
        document.querySelectorAll(".bl.on").forEach(function (n) { n.classList.remove("on"); });
      }
      if (e.target.closest(".rleg [data-rp], .rleg [data-ra]")) {
        document.querySelectorAll(".bl.dim").forEach(function (g) { g.classList.remove("dim"); });
      }
    });

    // Global loading indicator on Shiny busy/idle events
    function syncBusyPill(isBusy) {
      var pill = $("radar_loading_pill");
      if (!pill) return;
      var auth = document.body && document.body.classList.contains("authenticated");
      pill.classList.toggle("on", !!(isBusy && auth));
    }
    document.addEventListener("shiny:busy", function () { syncBusyPill(true); });
    document.addEventListener("shiny:idle", function () { syncBusyPill(false); });

    // Update ticker speed when Shiny updates DOM
    document.addEventListener("shiny:value", function (e) {
      if (e.target && (e.target.id === "v12_ticker_ui" || e.target.closest("#v12_ticker_ui"))) {
        setTimeout(updateTickerDuration, 40);
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindGlobalEvents();
    registerShinyHandlers();
    updateTickerDuration();
  });

  if (document.readyState !== "loading") {
    bindGlobalEvents();
    registerShinyHandlers();
    updateTickerDuration();
  }

  document.addEventListener("shiny:connected", function () {
    registerShinyHandlers();
    updateTickerDuration();
  });
})();
