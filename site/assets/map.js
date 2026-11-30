/* The interactive map of the Data page: OpenStreetMap tiles through Leaflet (vendored, 1.9.4),
   and the layers of maps/web/ (GeoJSON, simplified): the network of every city of the cities
   series, the rail core on the tracks, its coaches on the roads, and the feeds of the k series
   by tier (k 10, the 11th to 50th feeds of k 50, the 51st to 100th of k 100). A layer is
   fetched the first time it is shown. The popup of a network lists its level, feeds, trips,
   triples and inhabitants (from #networks-data). From zoom STOP_ZOOM, every served stop of a
   shown layer near the view is a dot (maps/web/stops-*.json, fetched then), whose popup lists
   its name and its routes, and the lines, simplified, fade. Below K_ZOOM, each feed of the k series is also a dot at the centre of its lines. */
(function () {
  "use strict";
  var box = document.getElementById("map");
  var dataEl = document.getElementById("networks-data");
  if (!box || !dataEl || !window.L) return;
  var N = JSON.parse(dataEl.textContent);
  var STOP_ZOOM = 13, K_ZOOM = 10, MAX_ROUTES = 60;
  var map = L.map(box, { scrollWheelZoom: false, preferCanvas: true }).setView([46.6, 2.4], 6);
  var dots = L.canvas({ padding: 0.3, tolerance: 6 });   // a click within 6 px of a dot hits it
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  }).addTo(map);
  map.attributionControl.addAttribution('networks: GTFS feeds of <a href="https://transport.data.gouv.fr">transport.data.gouv.fr</a>, snapshot of ' + N.snapshot);
  function fmt(x) { return x === null || x === undefined || x === "" ? "n/a" : Number(x).toLocaleString("en"); }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function popup(n) {
    return "<strong>" + esc(n.level_label) + "</strong><br>" + esc(n.label) + "<table>" +
      "<tr><th>level</th><td>" + esc(n.series) + " " + esc(n.level) + "</td></tr>" +
      "<tr><th>stable name</th><td><code>" + esc(n.name) + "</code></td></tr>" +
      "<tr><th>feeds</th><td>" + fmt(n.feeds) + "</td></tr>" +
      "<tr><th>trips</th><td>" + fmt(n.trips) + "</td></tr>" +
      "<tr><th>triples</th><td>" + fmt(n.triples) + "</td></tr>" +
      "<tr><th>inhabitants</th><td>" + fmt(n.population) + "</td></tr></table>";
  }
  function kPopup(k, p) {
    return "<strong>" + esc(p.title) + "</strong><br>feed <code>" + esc(p.feed) + "</code>, " +
      ordinal(p.rank) + " smallest feed, in " + { 10: "k 10, k 50 and k 100", 50: "k 50 and k 100", 100: "k 100" }[k.tier];
  }
  function ordinal(n) {
    var s = ["th", "st", "nd", "rd"], v = n % 100;
    return n + (s[(v - 20) % 10] || s[v] || s[0]);
  }
  function chip(r) {
    var bg = r[2] ? "#" + r[2] : "#666", fg = r[3] ? "#" + r[3] : "#fff";
    return '<span class="route" style="background:' + bg + ";color:" + fg + '">' + esc(r[0] || "?") + "</span>";
  }
  function stopPopup(d, s) {
    var byMode = [], seen = {};
    s[3].slice(0, MAX_ROUTES).forEach(function (i) {
      var r = d.routes[i];
      if (!seen[r[1]]) { seen[r[1]] = []; byMode.push(r[1]); }
      seen[r[1]].push(r);
    });
    var more = s[3].length > MAX_ROUTES ? '<div class="small">and ' + (s[3].length - MAX_ROUTES) + " more routes</div>" : "";
    var feed = d.feeds[s[4]];
    return '<div class="stop-popup"><strong>' + esc(s[2] || "(no name)") + "</strong>" +
      '<div class="small muted">' + esc(feed[1]) + " (<code>" + esc(feed[0]) + "</code>)</div>" +
      byMode.map(function (m) {
        return '<div class="routes"><span class="mode">' + esc(m) + "</span> " + seen[m].map(chip).join(" ") + "</div>";
      }).join("") + more + (s[3].length ? "" : '<div class="small">no route</div>') + "</div>";
  }

  /* A layer group: its lines, fetched when first shown, and its stops, fetched when first
     shown at STOP_ZOOM or more over the area of the lines. Only the stops near the view get a
     dot, added as the map moves (a dot, once made, stays, so that its popup stays open). */
  var groups = [];
  function layer(file, stops, color, style, onEach, on, after) {
    var group = L.layerGroup(), loaded = false, bounds = null;
    var data = null, made = {}, stopLayer = L.layerGroup(), stopsLoading = false;
    group.on("add", function () {
      group.syncStops();
      if (loaded) return;
      loaded = true;
      fetch(file).then(function (r) { return r.json(); }).then(function (gj) {
        var g = L.geoJSON(gj, { style: style, onEachFeature: onEach }).addTo(group);
        group.lines = g;
        group.style = style;
        dim(group);
        bounds = g.getBounds().pad(0.2);
        if (after) after(g, group);
        group.syncStops();
      }).catch(function () { loaded = false; });
    });
    group.syncStops = function () {
      if (!stops) return;
      var view = map.getBounds();
      var want = map.hasLayer(group) && map.getZoom() >= STOP_ZOOM && bounds !== null && bounds.isValid() && bounds.intersects(view);
      if (!want) {
        if (group.hasLayer(stopLayer)) group.removeLayer(stopLayer);
        return;
      }
      if (!data) {
        if (stopsLoading) return;
        stopsLoading = true;
        fetch(stops).then(function (r) { return r.json(); }).then(function (d) {
          data = d;
          stopsLoading = false;
          group.syncStops();
        }).catch(function () { stopsLoading = false; });
        return;
      }
      var near = view.pad(0.5);
      data.stops.forEach(function (s, i) {
        if (made[i] || !near.contains([s[1], s[0]])) return;
        made[i] = L.circleMarker([s[1], s[0]], { renderer: dots, radius: 3.5, weight: 1, color: "#fff",
          fillColor: color, fillOpacity: 1 }).bindPopup(function () { return stopPopup(data, s); }, { maxWidth: 320 }).addTo(stopLayer);
      });
      if (!group.hasLayer(stopLayer)) group.addLayer(stopLayer);
    };
    groups.push(group);
    if (on) group.addTo(map);
    return group;
  }
  /* The lines are simplified on a grid of up to 1 280 m: once the stops show, they fade. */
  function dim(g) {
    if (!g.lines || !g.lines.setStyle) return;
    var faded = map.getZoom() >= STOP_ZOOM;
    g.lines.setStyle(function (f) {
      var st = g.style(f);
      if (faded) st.opacity = 0.3;
      return st;
    });
  }
  function syncStops(g) { if (g.syncStops) g.syncStops(); }

  var RAIL_W = [1, 1.8, 2.8, 4];
  var overlays = {};
  N.networks.forEach(function (n) {
    if (!n.layer) return;
    overlays[n.level + " " + esc(n.city)] = layer(n.layer, n.stops, "#b5401f", function (f) {
      return { color: f.properties.heavy ? "#8e1b1b" : "#d2553a", weight: f.properties.heavy ? 2.2 : 1, opacity: 0.85 };
    }, function (f, l) { l.bindPopup(popup(n)); }, true);
  });
  if (N.rail) {
    overlays["rail core, trains on the tracks"] = layer(N.rail.layer, N.rail.stops, "#5b5650", function (f) {
      return { color: "#5b5650", weight: RAIL_W[f.properties["class"]] || 1, opacity: 0.8 };
    }, function (f, l) { l.bindPopup(popup(N.rail)); }, true);
  }
  if (N.coach) {
    overlays["rail core, coaches on the roads"] = layer(N.coach.layer, null, "#2f6f8f", function (f) {
      return { color: "#2f6f8f", weight: RAIL_W[f.properties["class"]] || 1, opacity: 0.8 };
    }, function (f, l) { l.bindPopup(popup(N.rail)); }, false);
  }
  /* The k series: lines of each feed, and below K_ZOOM a dot at the centre of each feed. */
  var kCentres = [];
  (N.k || []).forEach(function (k) {
    var name = k.tier === 10 ? "k 10: the 10 smallest feeds" : "k " + k.tier + ": feeds " + k.first + " to " + k.tier;
    overlays['<span class="swatch" style="background:' + k.color + '"></span>' + name] = layer(k.layer, k.stops, k.color, function (f) {
      return { color: k.color, weight: f.properties.heavy ? 2.2 : 1.4, opacity: 0.9 };
    }, function (f, l) { l.bindPopup(kPopup(k, f.properties)); }, true, function (g, group) {
      var byFeed = {};
      g.eachLayer(function (l) {
        var p = l.feature.properties;
        (byFeed[p.feed] = byFeed[p.feed] || { p: p, b: L.latLngBounds([]) }).b.extend(l.getBounds());
      });
      var c = L.layerGroup(Object.keys(byFeed).map(function (f) {
        var e = byFeed[f];
        return L.circleMarker(e.b.getCenter(), { renderer: dots, radius: 5, weight: 1, color: "#fff", fillColor: k.color,
          fillOpacity: 0.95 }).bindPopup(kPopup(k, e.p));
      }));
      c.group = group;
      kCentres.push(c);
      syncCentres();
    });
  });
  function syncCentres() {
    kCentres.forEach(function (c) {
      var want = map.hasLayer(c.group) && map.getZoom() < K_ZOOM;
      if (want && !c.group.hasLayer(c)) c.group.addLayer(c);
      if (!want && c.group.hasLayer(c)) c.group.removeLayer(c);
    });
  }
  map.on("zoomend", function () { syncCentres(); groups.forEach(dim); });
  map.on("moveend", function () { groups.forEach(syncStops); });
  L.control.layers(null, overlays, { collapsed: window.innerWidth < 700 }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
  map.on("focus", function () { map.scrollWheelZoom.enable(); });
  map.on("blur", function () { map.scrollWheelZoom.disable(); });
})();
