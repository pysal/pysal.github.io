/*
 * pysal.org page behaviour. Every page renders fully without this file;
 * the script only adds filtering, tabs and copy buttons.
 */
(function () {
  "use strict";

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    var ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } finally { document.body.removeChild(ta); }
    return Promise.resolve();
  }

  function flash(btn, label) {
    var orig = btn.getAttribute("data-label") || btn.textContent;
    btn.setAttribute("data-label", orig);
    btn.textContent = label;
    clearTimeout(btn._t);
    btn._t = setTimeout(function () { btn.textContent = orig; }, 2000);
  }

  function pressOnly(buttons, active) {
    buttons.forEach(function (b) { b.setAttribute("aria-pressed", b === active ? "true" : "false"); });
  }

  /* ---- home: pip / conda install tabs ---- */
  $$("[data-install]").forEach(function (box) {
    var tabs = $$("[data-cmd]", box), text = $("[data-cmd-text]", box), copy = $("[data-copy]", box);
    tabs.forEach(function (t) {
      t.addEventListener("click", function () {
        tabs.forEach(function (o) { o.setAttribute("aria-selected", o === t ? "true" : "false"); });
        text.textContent = t.getAttribute("data-cmd");
      });
    });
    copy.addEventListener("click", function () {
      copyText(text.textContent).then(function () { flash(copy, "Copied"); });
    });
  });

  /* ---- BibTeX copy ---- */
  $$("[data-copy-bib]").forEach(function (btn) {
    var tpl = $("template[data-bibtex]", btn.closest(".panel") || document);
    if (!tpl) return;
    btn.addEventListener("click", function () {
      copyText(tpl.content.textContent.trim()).then(function () { flash(btn, "BibTeX copied"); });
    });
  });

  /* ---- packages: layer chips + method search ---- */
  var pf = $("[data-pkg-filter]");
  if (pf) {
    var chips = $$("[data-layer]", pf).filter(function (el) { return el.tagName === "BUTTON"; });
    var cards = $$("article[data-name]", pf);
    var input = $("[data-q]", pf), summary = $("[data-summary]", pf), empty = $("[data-empty]", pf);
    var grid = cards.length ? cards[0].parentNode : null;
    var norm = function (s) { return s.toLowerCase().replace(/['’]s\b/g, "").replace(/[^a-z0-9*]+/g, " ").trim(); };
    var pkgs = cards.map(function (el, i) {
      return {
        el: el, i: i, order: +(el.getAttribute("data-order") || i),
        name: el.getAttribute("data-name"),
        layer: el.getAttribute("data-layer"),
        desc: el.getAttribute("data-desc") || "",
        kw: (el.getAttribute("data-keywords") || "").split("|").filter(Boolean),
        hits: $(".hits", el)
      };
    });
    var params = new URLSearchParams(location.search);
    var state = { layer: params.get("layer") || "all", q: params.get("q") || "" };
    if (!chips.some(function (c) { return c.getAttribute("data-layer") === state.layer; })) state.layer = "all";
    input.value = state.q;

    var apply = function () {
      var q = norm(state.q);
      var hitsOf = function (p) { return q ? p.kw.filter(function (k) { return norm(k).indexOf(q) >= 0; }) : []; };
      var score = function (p) {
        if (!q) return 1;
        if (norm(p.name).indexOf(q) >= 0) return 3;
        if (hitsOf(p).length) return 2;
        return norm(p.desc).indexOf(q) >= 0 ? 1 : 0;
      };
      chips.forEach(function (c) {
        var id = c.getAttribute("data-layer");
        var n = pkgs.filter(function (p) { return (id === "all" || p.layer === id) && score(p) > 0; }).length;
        $(".n", c).textContent = n;
        c.setAttribute("aria-pressed", id === state.layer ? "true" : "false");
      });
      var shown = [];
      pkgs.forEach(function (p) {
        var s = score(p), ok = s > 0 && (state.layer === "all" || p.layer === state.layer);
        p.el.hidden = !ok;
        var h = hitsOf(p);
        p.hits.hidden = !(ok && h.length);
        $("span", p.hits).textContent = h.join(" · ");
        if (ok) shown.push({ p: p, s: s });
      });
      // "All" lists A-Z; a single layer keeps the curated order of packages.yaml.
      var tie = state.layer === "all"
        ? function (a, b) { return a.p.name.localeCompare(b.p.name); }
        : function (a, b) { return a.p.order - b.p.order; };
      shown.sort(function (a, b) { return b.s - a.s || tie(a, b); });
      shown.forEach(function (x) { grid.appendChild(x.p.el); });
      summary.textContent = "Showing " + shown.length + " of " + pkgs.length + " packages";
      empty.hidden = shown.length > 0;
      var u = new URLSearchParams();
      if (state.q) u.set("q", state.q);
      if (state.layer !== "all") u.set("layer", state.layer);
      var qs = u.toString();
      history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
    };
    chips.forEach(function (c) {
      c.addEventListener("click", function () { state.layer = c.getAttribute("data-layer"); apply(); });
    });
    input.addEventListener("input", function () { state.q = input.value; apply(); });
    $("[data-reset]", pf).addEventListener("click", function () { state.layer = "all"; state.q = ""; input.value = ""; apply(); });
    apply();
    if (location.hash === "#search") input.focus();
  }

  /* ---- learn: workshops & talks filter ---- */
  var wf = $("[data-ws-filter]");
  if (wf) {
    var wchips = $$("[data-f]", wf), rows = $$("li[data-kind]", wf), groups = $$(".year-group", wf);
    var wsum = $("[data-summary]", wf), base = wsum.textContent;
    var tests = {
      all: function () { return true; },
      workshop: function (r) { return r.getAttribute("data-kind") === "workshop"; },
      talk: function (r) { return r.getAttribute("data-kind") === "talk"; },
      code: function (r) { return r.getAttribute("data-media") === "code"; }
    };
    wchips.forEach(function (c) { $(".n", c).textContent = rows.filter(tests[c.getAttribute("data-f")]).length; });
    var wapply = function (f) {
      var n = 0;
      rows.forEach(function (r) { var ok = tests[f](r); r.hidden = !ok; if (ok) n++; });
      groups.forEach(function (g) { g.hidden = !$$("li[data-kind]", g).some(function (r) { return !r.hidden; }); });
      wsum.textContent = f === "all" ? base : n + " of " + rows.length + " items. Newest first.";
    };
    wchips.forEach(function (c) {
      c.addEventListener("click", function () { pressOnly(wchips, c); wapply(c.getAttribute("data-f")); });
    });
  }

  /* ---- news: highlights / releases tabs, release filter ---- */
  var tabs = $("[data-tabs]");
  if (tabs) {
    var tlinks = $$("[role=tab]", tabs);
    var show = function (id, push) {
      tlinks.forEach(function (t) {
        var on = t.getAttribute("aria-controls") === id;
        t.setAttribute("aria-selected", on ? "true" : "false");
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (push) history.replaceState(null, "", "#" + id);
    };
    tlinks.forEach(function (t) {
      t.addEventListener("click", function (e) { e.preventDefault(); show(t.getAttribute("aria-controls"), true); });
    });
    show(location.hash === "#releases" ? "releases" : "highlights", false);
  }
  var rf = $("[data-rel-filter]");
  if (rf) {
    var sel = $("[data-pkg]", rf), trs = $$("tbody tr", rf), rsum = $("[data-summary]", rf);
    var rapply = function () {
      var v = sel.value, n = 0;
      trs.forEach(function (tr) { var ok = !v || tr.getAttribute("data-pkg") === v; tr.hidden = !ok; if (ok) n++; });
      rsum.textContent = v ? n + " of " + trs.length + " releases" : trs.length + " releases";
    };
    sel.addEventListener("change", rapply);
  }

  /* ---- gallery: topic chips + package select ---- */
  var gf = $("[data-gallery-filter]");
  if (gf) {
    var gchips = $$("button[data-topic]", gf), gcards = $$("article[data-topic]", gf);
    var gsel = $("[data-package]", gf), gsum = $("[data-summary]", gf), gempty = $("[data-empty]", gf);
    var gbase = gsum.textContent, gp = new URLSearchParams(location.search);
    var gs = { topic: gp.get("topic") || "all", pkg: gp.get("package") || "" };
    if (!gchips.some(function (c) { return c.getAttribute("data-topic") === gs.topic; })) gs.topic = "all";
    gsel.value = gs.pkg;
    if (gsel.selectedIndex < 0) { gs.pkg = ""; gsel.value = ""; }
    var gapply = function () {
      var hasPkg = function (el) { return !gs.pkg || el.getAttribute("data-packages").split(" ").indexOf(gs.pkg) >= 0; };
      var hasTopic = function (el, t) { return t === "all" || el.getAttribute("data-topic") === t; };
      var n = 0;
      gcards.forEach(function (el) { var ok = hasPkg(el) && hasTopic(el, gs.topic); el.hidden = !ok; if (ok) n++; });
      gchips.forEach(function (c) {
        var t = c.getAttribute("data-topic");
        $(".n", c).textContent = gcards.filter(function (el) { return hasPkg(el) && hasTopic(el, t); }).length;
        c.setAttribute("aria-pressed", t === gs.topic ? "true" : "false");
      });
      gsum.textContent = n === gcards.length ? gbase : n + " of " + gcards.length + " selected papers, newest first";
      gempty.hidden = n > 0;
      var u = new URLSearchParams();
      if (gs.topic !== "all") u.set("topic", gs.topic);
      if (gs.pkg) u.set("package", gs.pkg);
      var qs = u.toString();
      history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
    };
    gchips.forEach(function (c) {
      c.addEventListener("click", function () { gs.topic = c.getAttribute("data-topic"); gapply(); });
    });
    gsel.addEventListener("change", function () { gs.pkg = gsel.value; gapply(); });
    $("[data-reset]", gf).addEventListener("click", function () { gs.topic = "all"; gs.pkg = ""; gsel.value = ""; gapply(); });
    gapply();
  }

  /* ---- publications: text search + package select ---- */
  var pf = $("[data-pubs]");
  if (pf) {
    var pq = $("[data-q]", pf), psel = $("[data-package]", pf), psum = $("[data-summary]", pf), pempty = $("[data-empty]", pf);
    var fold = function (s) { return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); };
    var pitems = $$("li[data-packages]", pf).map(function (el) {
      return { el: el, text: fold(el.textContent), pkgs: el.getAttribute("data-packages").split(" ") };
    });
    var pyears = $$("[data-year]", pf), pbase = psum.textContent, pp = new URLSearchParams(location.search);
    pq.value = pp.get("q") || "";
    psel.value = pp.get("package") || "";
    if (psel.selectedIndex < 0) psel.value = "";
    var papply = function () {
      var words = fold(pq.value).split(/\s+/).filter(Boolean), pkg = psel.value, n = 0;
      pitems.forEach(function (p) {
        var ok = (!pkg || p.pkgs.indexOf(pkg) >= 0) && words.every(function (w) { return p.text.indexOf(w) >= 0; });
        p.el.hidden = !ok; if (ok) n++;
      });
      pyears.forEach(function (y) { y.hidden = !$("li:not([hidden])", y); });
      psum.textContent = n === pitems.length ? pbase : n + (n === 1 ? " matching paper" : " matching papers") + ", newest first";
      pempty.hidden = n > 0;
      var u = new URLSearchParams();
      if (pq.value.trim()) u.set("q", pq.value.trim());
      if (pkg) u.set("package", pkg);
      var qs = u.toString();
      history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
    };
    pq.addEventListener("input", papply);
    psel.addEventListener("change", papply);
    $("[data-reset]", pf).addEventListener("click", function () { pq.value = ""; psel.value = ""; papply(); });
    papply();
  }
})();
