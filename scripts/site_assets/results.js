/* GTFS France results: the filters, the table and the main figure, drawn as SVG in the browser.
   No framework and no network. The data are embedded in the page (#results-data), as in
   data/results.json. The filter state lives in the fragment of the address, so that a view can
   be shared, e.g. #ch=C4,C5&eng=morph-kgc&st=finished&all=1 (camp: campaigns, ch: challenges,
   eng: engines, ver: versions, lvl: levels, st: statuses, all=1: every version of an engine). */
(function () {
  "use strict";
  var el = document.getElementById("results-data");
  if (!el) return;
  var D = JSON.parse(el.textContent);
  var SVGNS = "http://www.w3.org/2000/svg";
  var FACETS = ["camp", "ch", "eng", "ver", "lvl", "st"];
  var FIELD = { camp: "campaign", ch: "challenge", eng: "engine", ver: "vid", lvl: "lid", st: "status" };
  var ENG = {}; D.engines.forEach(function (e, i) { ENG[e.id] = e; e.order = i; });
  var VER = {}; D.versions.forEach(function (v) { VER[v.id] = v; });
  var STATUS = {}; D.statuses.forEach(function (s, i) { STATUS[s[0]] = s[1]; s.order = i; });
  var SORDER = {}; D.statuses.forEach(function (s, i) { SORDER[s[0]] = i; });
  var state = {};

  // ------------------------------------------------------------------ state <-> address
  function readHash() {
    state = { all: false };
    FACETS.forEach(function (f) { state[f] = []; });
    location.hash.replace(/^#/, "").split("&").forEach(function (kv) {
      if (!kv) return;
      var i = kv.indexOf("="), k = decodeURIComponent(kv.slice(0, i)), v = decodeURIComponent(kv.slice(i + 1));
      if (k === "all") state.all = v === "1";
      else if (FACETS.indexOf(k) >= 0) state[k] = v.split(",").filter(Boolean);
    });
    if (!state.camp.length) state.camp = [D.latest];
  }
  function writeHash() {
    var parts = [];
    FACETS.forEach(function (f) {
      var v = state[f];
      if (f === "camp" && v.length === 1 && v[0] === D.latest) return;
      if (v.length) parts.push(f + "=" + v.map(encodeURIComponent).join(","));
    });
    if (state.all) parts.push("all=1");
    history.replaceState(null, "", parts.length ? "#" + parts.join("&") : location.pathname + location.search);
  }

  // ------------------------------------------------------------------ the rows selected
  function selected() {
    var every = state.all || state.ver.length > 0;
    var rows = D.rows.filter(function (r) {
      if (state.camp.length && state.camp.indexOf(r.campaign) < 0) return false;
      if (!every && !r.latest) return false;
      for (var i = 0; i < FACETS.length; i++) {
        var f = FACETS[i];
        if (f !== "camp" && state[f].length && state[f].indexOf(r[FIELD[f]]) < 0) return false;
      }
      return true;
    });
    return rows;
  }

  // ------------------------------------------------------------------ the controls
  function buildControls() {
    var box = document.getElementById("facets");
    if (!box) return;
    var values = {
      camp: D.campaigns.map(function (c) { return [c.id, c.label]; }),
      ch: D.challenges, eng: D.engines.map(function (e) { return [e.id, e.text]; }),
      ver: D.versions.map(function (v) { return [v.id, v.label]; }),
      lvl: D.levels.map(function (l) { return [l.id, l.label]; }),
      st: D.statuses.map(function (s) { return [s[0], s[1]]; })
    };
    var titles = { camp: "Campaign", ch: "Challenge", eng: "Engine", ver: "Engine version", lvl: "Series and level", st: "Status" };
    FACETS.forEach(function (f) {
      var present = {};
      D.rows.forEach(function (r) { present[r[FIELD[f]]] = 1; });
      var det = document.createElement("details");
      det.open = f === "ch" || f === "eng";
      var sum = document.createElement("summary");
      sum.textContent = titles[f];
      det.appendChild(sum);
      var fs = document.createElement("fieldset");
      var lg = document.createElement("legend");
      lg.className = "skip"; lg.textContent = titles[f];
      fs.appendChild(lg);
      values[f].forEach(function (kv) {
        if (!present[kv[0]]) return;
        var lab = document.createElement("label");
        var cb = document.createElement("input");
        cb.type = "checkbox"; cb.value = kv[0]; cb.dataset.facet = f;
        cb.addEventListener("change", onChange);
        lab.appendChild(cb);
        var txt = document.createElement("span");
        if (f === "eng") txt.innerHTML = ' <span class="dot" style="background:' + ENG[kv[0]].color + '"></span>' + ENG[kv[0]].name;
        else if (f === "ver") txt.innerHTML = " " + ENG[VER[kv[0]].engine].name + " " + esc(kv[1]);
        else if (f === "st") txt.innerHTML = ' <span class="sym" aria-hidden="true">' + D.text_symbol[kv[0]] + "</span> " + esc(kv[1]);
        else txt.textContent = " " + kv[1];
        lab.appendChild(txt);
        fs.appendChild(lab);
      });
      det.appendChild(fs);
      box.appendChild(det);
    });
    var all = document.getElementById("all-versions");
    if (all) all.addEventListener("change", function () { state.all = all.checked; update(); });
    var reset = document.getElementById("reset");
    if (reset) reset.addEventListener("click", function () {
      history.replaceState(null, "", location.pathname + location.search); readHash(); syncControls(); render();
    });
    window.addEventListener("hashchange", function () { readHash(); syncControls(); render(); });
  }
  function syncControls() {
    document.querySelectorAll("#facets input[type=checkbox]").forEach(function (cb) {
      cb.checked = state[cb.dataset.facet].indexOf(cb.value) >= 0;
    });
    var all = document.getElementById("all-versions");
    if (all) all.checked = state.all;
  }
  function onChange(ev) {
    var f = ev.target.dataset.facet;
    state[f] = Array.prototype.map.call(document.querySelectorAll('#facets input[data-facet="' + f + '"]:checked'), function (c) { return c.value; });
    update();
  }
  function update() { writeHash(); render(); }

  // ------------------------------------------------------------------ the table
  function fmt(x, d) { return x === null || x === undefined ? "" : Number(x).toLocaleString("en", { maximumFractionDigits: d, minimumFractionDigits: d }); }
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function pad(x) { return ("00000000" + Math.round(x * 10)).slice(-9); }
  function renderTable(rows) {
    var table = document.getElementById("results-table");
    if (!table) return;
    var html = [];
    rows.forEach(function (r) {
      var e = ENG[r.engine];
      var meas = r.carried ? "measured " + r.measured_in + ", carried forward" : (r.date ? r.date.slice(0, 10) : "");
      html.push("<tr" + (r.carried ? ' class="carried"' : "") + "><td>" + esc(r.campaign) + '</td><td data-v="' + pad(r.chorder) + '">' +
        esc(r.challenge_label) + "</td><td><code>" + esc(r.workload) + '</code></td><td data-v="' + r.lkey[0] + pad(r.lkey[1]) + '">' + esc(r.level) +
        '</td><td data-v="' + pad(e.order) + '"><span class="dot" style="background:' + e.color + '"></span>' + e.name +
        '</td><td title="' + esc(r.version) + '">' + esc(r.vlabel) + '</td><td data-v="' + SORDER[r.status] + '"><span class="sym" aria-hidden="true">' +
        D.text_symbol[r.status] + "</span> " + STATUS[r.status] + '</td><td class="num">' + fmt(r.t, r.t !== null && r.t < 10 ? 2 : 1) +
        '</td><td class="num">' + fmt(r.limit, 0) + '</td><td class="num">' + fmt(r.rss, 0) + '</td><td class="num">' + fmt(r.triples, 0) +
        "</td><td>" + esc(meas) + "</td></tr>");
    });
    table.tBodies[0].innerHTML = html.join("");
    if (window.GTFSTable) window.GTFSTable.resort(table);
  }

  // ------------------------------------------------------------------ SVG helpers
  function node(name, attrs, parent, text) {
    var n = document.createElementNS(SVGNS, name);
    for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  /* the one symbol of a status: filled circle = finished, hollow circle = output differs,
     right-pointing triangle = over the time limit, thick cross = out of memory, e = engine
     error, dash = mapping not read, small dot = not run */
  function mark(g, st, x, y, col, tip) {
    var m;
    if (st === "finished") m = node("circle", { cx: x, cy: y, r: 3.6, fill: col, stroke: col }, g);
    else if (st === "differs") m = node("circle", { cx: x, cy: y, r: 3.4, class: "hollow", stroke: col, "stroke-width": 1.5 }, g);
    else if (st === "timeout") m = node("path", { d: "M" + (x - 3.5) + "," + (y - 4.5) + "L" + (x + 4.5) + "," + y + "L" + (x - 3.5) + "," + (y + 4.5) + "z", fill: col }, g);
    else if (st === "oom") m = node("path", { d: "M" + (x - 4) + "," + (y - 4) + "L" + (x + 4) + "," + (y + 4) + "M" + (x + 4) + "," + (y - 4) + "L" + (x - 4) + "," + (y + 4), stroke: col, "stroke-width": 2.6, fill: "none" }, g);
    else if (st === "error") m = node("text", { x: x, y: y + 4, "text-anchor": "middle", "font-size": 12, "font-weight": 700, fill: col }, g, "e");
    else if (st === "notread") m = node("path", { d: "M" + (x - 4) + "," + y + "h8", stroke: "currentColor", "stroke-width": 2, opacity: 0.6 }, g);
    else m = node("circle", { cx: x, cy: y, r: 1.6, class: "muted" }, g);
    if (tip) node("title", {}, m, tip);
    return m;
  }
  function log10(v) { return Math.log(v) / Math.LN10; }

  // ------------------------------------------------------------------ the main figure (as c01)
  function laneOf(r) {
    if (r.challenge === "official") return r.role === "control" ? "controls" : (r.series === "cities" ? "official: cities" : "official: k, rail");
    return r.challenge;
  }
  // the Madrid fit of the campaign a row was measured in (its machine and limits)
  function fitOf(r) { var c = D.fits[r.measured_in] || D.fits[r.campaign] || {}; return c[r.engine] || null; }
  function predicted(r) { var f = fitOf(r); return f && r.n ? f[0] + f[1] * r.n : null; }
  function renderLanes(rows) {
    var box = document.getElementById("fig-lanes");
    if (!box) return;
    box.innerHTML = "";
    rows = rows.filter(function (r) { return r.fig; });
    if (!rows.length) { box.textContent = "No run in the current selection."; return; }
    var every = state.all || state.ver.length > 0, multi = state.camp.length !== 1;
    var W = 820, LBL = 150, A0 = LBL + 14, A1 = 520, B0 = 540, B1 = 640, C0 = 662, C1 = 812, PITCH = 13, GAP = 16, TOP = 44;
    var RLO = 0.25, RHI = 120;
    function XA(v) { v = Math.max(RLO, Math.min(RHI, v)); return A0 + (log10(v) - log10(RLO)) / (log10(RHI) - log10(RLO)) * (A1 - A0); }
    function XB(v) { return B0 + Math.min(v, 1.08) / 1.1 * (B1 - B0); }
    var lanes = [], y = TOP;
    D.lanes.forEach(function (ln) {
      var lr = rows.filter(function (r) { return laneOf(r) === ln[0]; });
      if (!lr.length) return;
      var fam = ln[2], units = [];
      if (every || multi) {
        lr.forEach(function (r) { var u = r.engine + "|" + r.vid + "|" + r.campaign; if (units.indexOf(u) < 0) units.push(u); });
      } else {
        D.engines.forEach(function (e) {
          if (e.family !== fam) return;
          if (state.eng.length && state.eng.indexOf(e.id) < 0) return;
          units.push(e.id + "||");
        });
        lr.forEach(function (r) { if (units.indexOf(r.engine + "||") < 0) units.push(r.engine + "||"); });
      }
      units.sort(function (a, b) { var pa = a.split("|"), pb = b.split("|"); return (ENG[pa[0]].order - ENG[pb[0]].order) || (pa[1] < pb[1] ? -1 : pa[1] > pb[1] ? 1 : 0) || (pa[2] < pb[2] ? -1 : 1); });
      var tasks = [];
      lr.forEach(function (r) { var t = r.workload + "|" + r.scale; if (tasks.indexOf(t) < 0) tasks.push(t); });
      tasks.sort(function (a, b) {
        var ra = lr.filter(function (r) { return r.workload + "|" + r.scale === a; })[0], rb = lr.filter(function (r) { return r.workload + "|" + r.scale === b; })[0];
        return ra.workload < rb.workload ? -1 : ra.workload > rb.workload ? 1 : (ra.lkey[1] - rb.lkey[1]);
      });
      lanes.push({ ln: ln, rows: lr, units: units, tasks: tasks, y: y });
      y += units.length * PITCH + GAP;
    });
    var H = y + 30;
    var svg = node("svg", { viewBox: "0 0 " + W + " " + H, class: "fig", role: "img",
      "aria-label": "Time of every run, one lane per challenge and one row per engine; " + rows.length + " runs. The table below lists the same runs." });
    var gBg = node("g", {}, svg), gL = node("g", {}, svg), gM = node("g", {}, svg);
    // the zones and their axes
    node("rect", { x: A0, y: TOP - 8, width: A1 - A0, height: H - TOP - 22, class: "band-soft" }, gBg);
    node("rect", { x: XA(0.5), y: TOP - 8, width: XA(2) - XA(0.5), height: H - TOP - 22, class: "band" }, gBg);
    node("line", { x1: XA(1), x2: XA(1), y1: TOP - 8, y2: H - 30, class: "axis-strong" }, gBg);
    node("line", { x1: XB(1), x2: XB(1), y1: TOP - 8, y2: H - 30, class: "axis-strong" }, gBg);
    [0.3, 1, 3, 10, 30, 100].forEach(function (v) {
      node("text", { x: XA(v), y: H - 16, "font-size": 10, "text-anchor": "middle", class: "muted" }, gBg, String(v));
    });
    node("text", { x: B0, y: H - 16, "font-size": 10, class: "muted" }, gBg, "0");
    node("text", { x: XB(1), y: H - 16, "font-size": 10, "text-anchor": "middle", class: "muted" }, gBg, "limit");
    node("text", { x: A0, y: 14, "font-size": 10.5, class: "ink" }, gBg, "time ÷ time of the engine's Madrid fit (log)");
    node("text", { x: B0, y: 14, "font-size": 10.5, class: "ink" }, gBg, "time ÷ limit");
    node("text", { x: C0, y: 14, "font-size": 10.5, class: "ink" }, gBg, "no time");
    node("text", { x: B0, y: 25, "font-size": 9, class: "muted" }, gBg, "engines without a fit");
    node("text", { x: C0, y: 25, "font-size": 9, class: "muted" }, gBg, "one slot per task");
    lanes.forEach(function (L, li) {
      var y0 = L.y;
      if (li % 2 === 0) node("rect", { x: 0, y: y0 - 6, width: W, height: L.units.length * PITCH + 4, class: "lane" }, gBg);
      var lab = node("text", { x: 0, y: y0 + L.units.length * PITCH / 2, "font-size": 11.5, "font-weight": 700, class: "ink" }, gBg);
      var words = L.ln[1].split(" "), line = "", lines = [];
      words.forEach(function (w) { if ((line + " " + w).length > 20 && line) { lines.push(line); line = w; } else line = line ? line + " " + w : w; });
      lines.push(line);
      lines.forEach(function (t, i) { node("tspan", { x: 0, dy: i === 0 ? -(lines.length - 1) * 6.5 + 3 : 13 }, lab, t); });
      L.units.forEach(function (u, j) {
        var p = u.split("|"), e = ENG[p[0]], yy = y0 + j * PITCH + PITCH / 2 - 2, col = e.color;
        var dot = node("circle", { cx: A0 - 8, cy: yy, r: 3.2, fill: col }, gM);
        if (p[1]) node("title", {}, dot, e.text + " " + (VER[p[1]] ? VER[p[1]].label : "") + (p[2] && multi ? " · " + p[2] : ""));
        node("line", { x1: A0, x2: C1, y1: yy, y2: yy, class: "grid" }, gBg);
        var mine = L.rows.filter(function (r) { return r.engine === p[0] && (!p[1] || r.vid === p[1]) && (!p[2] || r.campaign === p[2]); });
        var series = {};
        mine.forEach(function (r) { (series[r.workload] = series[r.workload] || []).push(r); });
        Object.keys(series).forEach(function (w) {
          var pts = series[w].slice().sort(function (a, b) { return a.lkey[1] - b.lkey[1]; });
          var m = pts.length, path = [];
          pts.forEach(function (r, k) {
            var dy = m > 1 ? (k / (m - 1) - 0.5) * PITCH * 0.62 : 0, x = null, why = "";
            var pr = predicted(r);
            if (r.t !== null && pr) { x = XA(r.t / pr); why = "time ÷ Madrid fit " + fmt(r.t / pr, 2); }
            else if (r.t !== null && r.limit) { x = XB(r.t / r.limit); why = "time ÷ limit " + fmt(r.t / r.limit, 2); }
            var tip = e.text + " " + r.vlabel + "\n" + r.workload + ", " + r.level + "\n" + STATUS[r.status] +
              (r.t !== null ? ", " + fmt(r.t, 1) + " s" : "") + (why ? ", " + why : "") + (r.carried ? "\nmeasured " + r.measured_in + ", carried forward" : "");
            if (x === null) {
              var k2 = L.tasks.indexOf(r.workload + "|" + r.scale);
              mark(gM, r.status, C0 + 6 + k2 * Math.min(14, (C1 - C0 - 12) / Math.max(L.tasks.length - 1, 1)), yy, col, tip);
            } else {
              path.push([x, yy + dy]);
              mark(gM, r.status, x, yy + dy, col, tip);
            }
          });
          if (path.length > 1) {
            node("polyline", { points: path.map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join(" "), class: "series" }, gL);
          }
        });
      });
    });
    box.appendChild(svg);
    var legend = document.getElementById("lanes-legend");
    if (legend) {
      var used = D.engines.filter(function (e) { return rows.some(function (r) { return r.engine === e.id; }); });
      legend.innerHTML = used.map(function (e) { return '<li><span class="dot" style="background:' + e.color + '"></span>' + e.name + (rows.some(function (r) { return r.engine === e.id && fitOf(r); }) ? "" : " <span class=\"muted small\">(no fit)</span>") + "</li>"; }).join("");
    }
  }

  function render() {
    var rows = selected();
    var c = document.getElementById("count");
    if (c) c.textContent = rows.length + " runs shown, of " + D.rows.length + (state.all || state.ver.length ? ", every version" : ", latest version of each engine");
    renderTable(rows);
    renderLanes(rows);
  }

  readHash();
  buildControls();
  syncControls();
  render();
})();
