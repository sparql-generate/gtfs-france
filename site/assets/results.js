/* GTFS France results: filters, sortable table, and the two filterable figures drawn as SVG.
   No framework, no network: the data are embedded in the page (#results-data), the same as
   data/results.json. The filter state lives in the fragment of the URL, so a view can be shared:
     #camp=2026-11-28&ch=C4,C6&eng=morph-kgc&ver=morph-kgc@2.10.0&lvl=cities@3&st=finished&all=1
   camp: campaigns; ch: challenges; eng: engines; ver: (engine, version) ids; lvl: levels;
   st: statuses; all=1: every version (default: the latest version of each engine). */
(function () {
  "use strict";
  document.documentElement.classList.add("js");
  var el = document.getElementById("results-data");
  if (!el) return;
  var D = JSON.parse(el.textContent);
  var SVGNS = "http://www.w3.org/2000/svg";
  var FACETS = ["camp", "ch", "eng", "ver", "lvl", "st"];
  var FIELD = { camp: "campaign", ch: "challenge", eng: "engine", ver: "vid", lvl: "lid", st: "status" };
  var ENG = {}; D.engines.forEach(function (e, i) { ENG[e.id] = e; e.order = i; });
  var VER = {}; D.versions.forEach(function (v) { VER[v.id] = v; });
  var STATUS = {}; D.statuses.forEach(function (s) { STATUS[s[0]] = s[1]; });
  var state = {};
  var sortKey = null, sortDir = 1;

  // ------------------------------------------------------------------ state <-> URL
  function readHash() {
    state = { all: false };
    FACETS.forEach(function (f) { state[f] = []; });
    var h = location.hash.replace(/^#/, "");
    h.split("&").forEach(function (kv) {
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
    var h = parts.length ? "#" + parts.join("&") : "";
    if (h !== location.hash && !(h === "" && location.hash === "")) history.replaceState(null, "", h || location.pathname + location.search);
  }

  // ------------------------------------------------------------------ filtering
  function selected() {
    var allVersions = state.all || state.ver.length > 0;
    var rows = D.rows.filter(function (r) {
      if (state.camp.length && state.camp.indexOf(r.campaign) < 0) return false;
      if (!allVersions && !r.latest) return false;
      for (var i = 0; i < FACETS.length; i++) {
        var f = FACETS[i];
        if (f === "camp" || f === "st") continue;
        if (state[f].length && state[f].indexOf(r[FIELD[f]]) < 0) return false;
      }
      return true;
    });
    if (state.st.length) rows = rows.filter(function (r) { return state.st.indexOf(r.status) >= 0; });
    return rows;
  }

  // ------------------------------------------------------------------ the controls
  function buildControls() {
    var box = document.getElementById("facets");
    if (!box) return;
    var values = {
      camp: D.campaigns.map(function (c) { return [c.id, c.label]; }),
      ch: D.challenges,
      eng: D.engines.map(function (e) { return [e.id, e.text]; }),
      ver: D.versions.map(function (v) { return [v.id, ENG[v.engine].text + " " + v.label]; }),
      lvl: D.levels.map(function (l) { return [l.id, l.label]; }),
      st: D.statuses.map(function (s) { return [s[0], s[1]]; })
    };
    var titles = { camp: "Campaign", ch: "Challenge", eng: "Engine", ver: "Engine version", lvl: "Series and level", st: "Status" };
    FACETS.forEach(function (f) {
      var present = {};
      D.rows.forEach(function (r) { present[r[FIELD[f]]] = 1; });
      var det = document.createElement("details");
      det.open = f === "camp" || f === "ch" || f === "eng";
      var sum = document.createElement("summary");
      sum.textContent = titles[f];
      det.appendChild(sum);
      var fs = document.createElement("fieldset");
      var lg = document.createElement("legend");
      lg.className = "skip";
      lg.textContent = titles[f];
      fs.appendChild(lg);
      values[f].forEach(function (kv) {
        if (!present[kv[0]]) return;
        var lab = document.createElement("label");
        var cb = document.createElement("input");
        cb.type = "checkbox"; cb.value = kv[0]; cb.dataset.facet = f;
        cb.addEventListener("change", onChange);
        lab.appendChild(cb);
        if (f === "eng") {
          var dot = document.createElement("span");
          dot.className = "dot"; dot.style.background = ENG[kv[0]].color;
          lab.appendChild(document.createTextNode(" ")); lab.appendChild(dot);
        }
        if (f === "st") {
          var s = document.createElement("span");
          s.className = "sym"; s.setAttribute("aria-hidden", "true"); s.textContent = D.text_symbol[kv[0]];
          lab.appendChild(document.createTextNode(" ")); lab.appendChild(s);
        }
        var txt = document.createElement("span");
        if (f === "eng") txt.innerHTML = " " + ENG[kv[0]].name;          // generated names (SG<sup>t</sup>)
        else if (f === "ver") txt.innerHTML = " " + ENG[VER[kv[0]].engine].name + " " + esc(VER[kv[0]].label);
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
    if (reset) reset.addEventListener("click", function () { history.replaceState(null, "", location.pathname + location.search); readHash(); syncControls(); render(); });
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
    if (f === "camp" && !state.camp.length) state.camp = [];
    update();
  }
  function update() { writeHash(); render(); }

  // ------------------------------------------------------------------ the table
  var COLS = [
    ["campaign", "Campaign", 0], ["challenge", "Challenge", 0], ["workload", "Workload", 0], ["level", "Level", 0],
    ["engine", "Engine", 0], ["vlabel", "Version", 0], ["status", "Status", 0], ["t", "Time (s)", 1],
    ["limit", "Limit (s)", 1], ["rss", "Memory (MB)", 1], ["triples", "Triples", 1], ["measured", "Measured", 0]
  ];
  function fmt(x, d) { return x === null || x === undefined ? "" : Number(x).toLocaleString("en", { maximumFractionDigits: d, minimumFractionDigits: d }); }
  function cellValue(r, k) {
    if (k === "engine") return ENG[r.engine].order;
    if (k === "level") return r.lkey[0] * 1e6 + r.lkey[1];
    if (k === "measured") return r.measured_in + " " + r.date;
    return r[k];
  }
  function renderTable(rows) {
    var tb = document.querySelector("#results-table tbody");
    if (!tb) return;
    if (sortKey) {
      rows = rows.slice().sort(function (a, b) {
        var x = cellValue(a, sortKey), y = cellValue(b, sortKey);
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        return (x < y ? -1 : x > y ? 1 : 0) * sortDir;
      });
    }
    var html = [];
    rows.forEach(function (r) {
      var e = ENG[r.engine];
      var meas = r.carried ? "measured " + r.measured_in + ", carried forward" : (r.date ? r.date.slice(0, 10) : "");
      html.push("<tr" + (r.carried ? ' class="carried"' : "") + "><td>" + r.campaign + "</td><td>" + esc(r.challenge_label) +
        "</td><td><code>" + esc(r.workload) + "</code></td><td>" + esc(r.level) + '</td><td><span class="dot" style="background:' +
        e.color + '"></span>' + e.name + '</td><td title="' + esc(r.version) + '">' + esc(r.vlabel) + '</td><td><span class="sym" aria-hidden="true">' +
        D.text_symbol[r.status] + "</span> " + STATUS[r.status] + '</td><td class="num">' + fmt(r.t, r.t !== null && r.t < 10 ? 2 : 1) +
        '</td><td class="num">' + fmt(r.limit, 0) + '</td><td class="num">' + fmt(r.rss, 0) + '</td><td class="num">' + fmt(r.triples, 0) +
        "</td><td>" + esc(meas) + "</td></tr>");
    });
    tb.innerHTML = html.join("");
  }
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function setupSort() {
    document.querySelectorAll("#results-table th[data-key]").forEach(function (th) {
      var b = th.querySelector("button");
      if (!b) return;
      b.addEventListener("click", function () {
        var k = th.dataset.key;
        sortDir = sortKey === k ? -sortDir : 1;
        sortKey = k;
        document.querySelectorAll("#results-table th[data-key]").forEach(function (o) { o.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", sortDir > 0 ? "ascending" : "descending");
        renderTable(selected());
      });
    });
  }

  // ------------------------------------------------------------------ SVG helpers
  function node(name, attrs, parent, text) {
    var n = document.createElementNS(SVGNS, name);
    for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  function logScale(d0, d1, r0, r1) {
    var a = Math.log10(d0), b = Math.log10(d1);
    return function (v) { return r0 + (Math.log10(v) - a) / (b - a) * (r1 - r0); };
  }
  var SHAPES = ["circle", "square", "diamond", "up"];
  function shapePath(shape, x, y, r) {
    if (shape === "square") return "M" + (x - r) + "," + (y - r) + "h" + 2 * r + "v" + 2 * r + "h" + -2 * r + "z";
    if (shape === "diamond") return "M" + x + "," + (y - r * 1.3) + "L" + (x + r * 1.3) + "," + y + "L" + x + "," + (y + r * 1.3) + "L" + (x - r * 1.3) + "," + y + "z";
    if (shape === "up") return "M" + x + "," + (y - r * 1.3) + "L" + (x + r * 1.2) + "," + (y + r) + "L" + (x - r * 1.2) + "," + (y + r) + "z";
    return null;
  }
  /* the one symbol of a status: filled = finished, hollow = output differs, triangle = over the
     time limit, thick cross = out of memory, e = engine error, dash = not read, dot = not run */
  function mark(g, st, x, y, col, shape, tip) {
    var r = 3.6, m;
    if (st === "finished" || st === "differs") {
      var p = shapePath(shape, x, y, r);
      m = p ? node("path", { d: p }, g) : node("circle", { cx: x, cy: y, r: r }, g);
      if (st === "finished") { m.setAttribute("fill", col); m.setAttribute("stroke", col); }
      else { m.setAttribute("class", "hollow"); m.setAttribute("stroke", col); m.setAttribute("stroke-width", 1.4); }
    } else if (st === "timeout") {
      m = node("path", { d: "M" + (x - 3.5) + "," + (y - 4.5) + "L" + (x + 4.5) + "," + y + "L" + (x - 3.5) + "," + (y + 4.5) + "z", fill: col }, g);
    } else if (st === "oom") {
      m = node("path", { d: "M" + (x - 4) + "," + (y - 4) + "L" + (x + 4) + "," + (y + 4) + "M" + (x + 4) + "," + (y - 4) + "L" + (x - 4) + "," + (y + 4), stroke: col, "stroke-width": 2.6, fill: "none" }, g);
    } else if (st === "error") {
      m = node("text", { x: x, y: y + 4, "text-anchor": "middle", "font-size": 12, "font-weight": 700, fill: col }, g, "e");
    } else if (st === "notread") {
      m = node("path", { d: "M" + (x - 4) + "," + y + "h8", stroke: "currentColor", "stroke-width": 2, opacity: 0.6 }, g);
    } else {
      m = node("circle", { cx: x, cy: y, r: 1.6, class: "muted" }, g);
    }
    if (tip) node("title", {}, m, tip);
    return m;
  }
  function tip(r) {
    return ENG[r.engine].text + " " + r.vlabel + "\n" + r.workload + " " + r.scale + " (" + r.level + ")\n" + STATUS[r.status] +
      (r.t !== null ? ", " + fmt(r.t, 1) + " s" : "") + (r.n ? ", " + fmt(r.n, 0) + " triples" : "") +
      (r.carried ? "\nmeasured " + r.measured_in + ", carried forward" : "");
  }
  function decades(lo, hi) { var t = []; for (var p = Math.ceil(Math.log10(lo)); p <= Math.floor(Math.log10(hi)); p++) t.push(Math.pow(10, p)); return t; }
  function tickLabel(v) { return v >= 1e6 ? v / 1e6 + "M" : v >= 1e3 ? v / 1e3 + "k" : String(v); }
  var GCOL = { official: "#257de0", C4: "#f47230", C6: "#00b894", C7: "#6a4ce2", C1: "#0b5d3b", C2: "#0b5d3b", C3: "#0b5d3b", madrid: "currentColor" };
  function gcol(ch) { return GCOL[ch] || "#8a8a8a"; }

  // ------------------------------------------------------------------ panels by engine
  function renderPanels(rows) {
    var box = document.getElementById("fig-panels");
    if (!box) return;
    box.innerHTML = "";
    rows = rows.filter(function (r) { return r.fig && r.n; });
    var engines = D.engines.filter(function (e) { return rows.some(function (r) { return r.engine === e.id; }); });
    if (!rows.length) { box.textContent = "No row with a size in the current selection."; return; }
    var ns = rows.map(function (r) { return r.n; });
    var ts = rows.map(function (r) { return r.t; }).concat(rows.map(function (r) { return r.limit; })).filter(function (x) { return x; });
    var x0 = Math.min.apply(null, ns) / 2.5, x1 = Math.max.apply(null, ns) * 2.5;
    var y0 = Math.max(Math.min.apply(null, ts.length ? ts : [1]) / 2.5, 0.01), y1 = Math.max.apply(null, ts.length ? ts : [1]) * 12;
    var W = 320, H = 250, L = 44, R = 10, T = 22, B = 34;
    engines.forEach(function (e) {
      var mine = rows.filter(function (r) { return r.engine === e.id; });
      var units = []; mine.forEach(function (r) { var u = r.vid + "|" + r.campaign; if (units.indexOf(u) < 0) units.push(u); });
      units.sort();
      var svg = node("svg", { viewBox: "0 0 " + W + " " + (H + (units.length > 1 ? 14 * units.length : 0)), class: "fig", role: "img",
        "aria-label": e.text + ": time against distinct triples, " + mine.length + " runs" });
      var X = logScale(x0, x1, L, W - R), Y = logScale(y0, y1, H - B, T);
      node("text", { x: L, y: 14, "font-size": 12.5, "font-weight": 700, class: "ink" }, svg).innerHTML = e.svg;
      decades(x0, x1).forEach(function (v) {
        node("line", { x1: X(v), x2: X(v), y1: T, y2: H - B, class: "grid" }, svg);
        node("text", { x: X(v), y: H - B + 13, "font-size": 10, "text-anchor": "middle", class: "muted" }, svg, tickLabel(v));
      });
      decades(y0, y1).forEach(function (v) {
        node("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid" }, svg);
        node("text", { x: L - 4, y: Y(v) + 3.5, "font-size": 10, "text-anchor": "end", class: "muted" }, svg, tickLabel(v));
      });
      node("line", { x1: L, x2: L, y1: T, y2: H - B, class: "axis" }, svg);
      node("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, class: "axis" }, svg);
      node("text", { x: (L + W - R) / 2, y: H - 6, "font-size": 10, "text-anchor": "middle", class: "muted" }, svg, "distinct triples");
      node("text", { x: 11, y: (T + H - B) / 2, "font-size": 10, "text-anchor": "middle", class: "muted", transform: "rotate(-90 11 " + (T + H - B) / 2 + ")" }, svg, "seconds");
      var lim = {};
      mine.forEach(function (r) { if (r.limit) { (lim[r.limit] = lim[r.limit] || []).push(r.n); } });
      Object.keys(lim).forEach(function (Lm) {
        var a = Math.min.apply(null, lim[Lm]) / 1.4, b = Math.max.apply(null, lim[Lm]) * 1.4;
        node("line", { x1: X(Math.max(a, x0)), x2: X(Math.min(b, x1)), y1: Y(+Lm), y2: Y(+Lm), class: "limit" }, svg);
        node("text", { x: X(Math.max(a, x0)), y: Y(+Lm) - 3, "font-size": 9.5, class: "muted" }, svg, Lm + " s");
      });
      var g = node("g", {}, svg);
      mine.forEach(function (r) {
        var shape = SHAPES[units.indexOf(r.vid + "|" + r.campaign) % SHAPES.length], x = X(r.n), col = gcol(r.challenge);
        if (r.t !== null) mark(g, r.status, x, Y(r.t), col, shape, tip(r));
        else if (r.status === "oom" || r.status === "error") mark(g, r.status, x, T + 4, col, shape, tip(r));
        else mark(g, r.status, x, H - B - 6, col, shape, tip(r));
      });
      if (units.length > 1) {
        units.forEach(function (u, i) {
          var y = H + 4 + 14 * i, parts = u.split("|");
          mark(svg, "finished", L + 4, y, "currentColor", SHAPES[i % SHAPES.length]);
          node("text", { x: L + 14, y: y + 3.5, "font-size": 10, class: "muted" }, svg,
            (VER[parts[0]] ? VER[parts[0]].label : parts[0]) + (state.camp.length !== 1 ? " (" + parts[1] + ")" : ""));
        });
      }
      box.appendChild(svg);
    });
  }

  // ------------------------------------------------------------------ lanes by challenge
  var LANES = D.lanes;
  function laneOf(r) {
    if (r.challenge === "official") return r.role === "control" ? "controls" : (r.series === "cities" ? "official: cities" : "official: k, rail");
    return r.challenge;
  }
  function renderLanes(rows) {
    var box = document.getElementById("fig-lanes");
    if (!box) return;
    box.innerHTML = "";
    rows = rows.filter(function (r) { return r.fig; });
    if (!rows.length) { box.textContent = "No row in the current selection."; return; }
    var ts = rows.map(function (r) { return r.t; }).concat(rows.map(function (r) { return r.limit; })).filter(function (x) { return x; });
    var lo = Math.max(Math.min.apply(null, ts.length ? ts : [1]) / 2, 0.01), hi = Math.max.apply(null, ts.length ? ts : [1]) * 2;
    var W = 800, LBL = 230, AW = 400, GAP = 20, SL = 130, PITCH = 13;
    var X = logScale(lo, hi, LBL, LBL + AW);
    var limits = []; rows.forEach(function (r) { if (r.limit && limits.indexOf(r.limit) < 0) limits.push(r.limit); });
    LANES.forEach(function (ln) {
      var lr = rows.filter(function (r) { return laneOf(r) === ln[0]; });
      if (!lr.length) return;
      var units = [];
      lr.forEach(function (r) { var u = r.engine + "|" + r.vid + "|" + r.campaign; if (units.indexOf(u) < 0) units.push(u); });
      units.sort(function (a, b) { var pa = a.split("|"), pb = b.split("|"); return (ENG[pa[0]].order - ENG[pb[0]].order) || (pa[1] < pb[1] ? -1 : pa[1] > pb[1] ? 1 : 0) || (pa[2] < pb[2] ? -1 : 1); });
      var tasks = []; lr.forEach(function (r) { var t = r.workload + "|" + r.scale; if (tasks.indexOf(t) < 0) tasks.push(t); });
      tasks.sort(function (a, b) {
        var ra = lr.filter(function (r) { return r.workload + "|" + r.scale === a; })[0], rb = lr.filter(function (r) { return r.workload + "|" + r.scale === b; })[0];
        return ra.workload < rb.workload ? -1 : ra.workload > rb.workload ? 1 : (ra.lkey[1] - rb.lkey[1]);
      });
      var H = 26 + units.length * PITCH + 22;
      var svg = node("svg", { viewBox: "0 0 " + W + " " + H, class: "fig", role: "img", "aria-label": ln[1] + ": " + lr.length + " runs" });
      node("text", { x: 0, y: 15, "font-size": 13, "font-weight": 700, class: "ink" }, svg, ln[1]);
      var top = 24, bot = top + units.length * PITCH;
      node("rect", { x: LBL, y: top - 4, width: AW, height: bot - top + 4, class: "band" }, svg);
      node("rect", { x: LBL + AW + GAP, y: top - 4, width: SL, height: bot - top + 4, class: "band" }, svg);
      decades(lo, hi).forEach(function (v) {
        node("line", { x1: X(v), x2: X(v), y1: top - 4, y2: bot, class: "grid" }, svg);
        node("text", { x: X(v), y: bot + 13, "font-size": 10, "text-anchor": "middle", class: "muted" }, svg, tickLabel(v));
      });
      limits.forEach(function (Lm) { node("line", { x1: X(Lm), x2: X(Lm), y1: top - 4, y2: bot, class: "limit" }, svg); });
      node("text", { x: LBL - 4, y: bot + 13, "font-size": 10, "text-anchor": "end", class: "muted" }, svg, "seconds");
      node("text", { x: LBL + AW + GAP, y: bot + 13, "font-size": 10, class: "muted" }, svg, "no time, one slot per task");
      units.forEach(function (u, j) {
        var p = u.split("|"), e = ENG[p[0]], y = top + j * PITCH + PITCH / 2 - 2, col = e.color;
        node("circle", { cx: 6, cy: y, r: 4, fill: col }, svg);
        node("text", { x: 14, y: y + 4, "font-size": 10.5, class: "ink" }, svg).innerHTML = e.svg +
          ' <tspan class="muted">' + esc((VER[p[1]] ? VER[p[1]].label : "").slice(0, 30)) + (state.camp.length !== 1 ? " · " + p[2] : "") + "</tspan>";
        node("line", { x1: LBL, x2: LBL + AW, y1: y, y2: y, class: "grid" }, svg);
        lr.forEach(function (r) {
          if (r.engine !== p[0] || r.vid !== p[1] || r.campaign !== p[2]) return;
          if (r.t === null) {
            var k = tasks.indexOf(r.workload + "|" + r.scale);
            mark(svg, r.status, LBL + AW + GAP + 8 + k * Math.min(16, (SL - 16) / Math.max(tasks.length - 1, 1)), y, col, "circle", tip(r));
          } else mark(svg, r.status, X(r.t), y, col, "circle", tip(r));
        });
      });
      box.appendChild(svg);
    });
  }

  function render() {
    var rows = selected();
    var c = document.getElementById("count");
    if (c) c.textContent = rows.length + " rows shown, of " + D.rows.length + " in all campaigns" +
      (state.all || state.ver.length ? "; every version" : "; latest version of each engine");
    renderTable(rows);
    renderPanels(rows);
    renderLanes(rows);
  }

  readHash();
  buildControls();
  syncControls();
  setupSort();
  render();
})();
