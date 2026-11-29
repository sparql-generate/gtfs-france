/* The interactive map of the Data page: OpenStreetMap tiles through Leaflet (vendored, 1.9.4),
   and the layers of maps/web/ (GeoJSON, simplified): the network of every city of the cities
   series, the rail core on the tracks, its coaches on the roads. A layer is fetched the first
   time it is shown. The popup of a network lists its level, feeds, trips, triples and
   inhabitants (from #networks-data). */
(function () {
  "use strict";
  var box = document.getElementById("map");
  var dataEl = document.getElementById("networks-data");
  if (!box || !dataEl || !window.L) return;
  var N = JSON.parse(dataEl.textContent);
  var map = L.map(box, { scrollWheelZoom: false, preferCanvas: true }).setView([46.6, 2.4], 6);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  }).addTo(map);
  map.attributionControl.addAttribution('networks: GTFS feeds of <a href="https://transport.data.gouv.fr">transport.data.gouv.fr</a>, snapshot of ' + N.snapshot);
  function fmt(x) { return x === null || x === undefined ? "n/a" : Number(x).toLocaleString("en"); }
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
  var RAIL_W = [1, 1.8, 2.8, 4];
  var overlays = {};
  function lazy(file, style, onEach, on) {
    var group = L.layerGroup(), loaded = false;
    group.on("add", function () {
      if (loaded) return;
      loaded = true;
      fetch(file).then(function (r) { return r.json(); }).then(function (gj) {
        L.geoJSON(gj, { style: style, onEachFeature: onEach }).addTo(group);
      }).catch(function () { loaded = false; });
    });
    if (on) group.addTo(map);
    return group;
  }
  N.networks.forEach(function (n) {
    if (!n.layer) return;
    overlays[n.level + " " + esc(n.city)] = lazy(n.layer, function (f) {
      return { color: f.properties.heavy ? "#8e1b1b" : "#d2553a", weight: f.properties.heavy ? 2.2 : 1, opacity: 0.85 };
    }, function (f, layer) { layer.bindPopup(popup(n)); }, true);
  });
  if (N.rail) {
    overlays["rail core, trains on the tracks"] = lazy(N.rail.layer, function (f) {
      return { color: "#5b5650", weight: RAIL_W[f.properties["class"]] || 1, opacity: 0.8 };
    }, function (f, layer) { layer.bindPopup(popup(N.rail)); }, true);
  }
  if (N.coach) {
    overlays["rail core, coaches on the roads"] = lazy(N.coach.layer, function (f) {
      return { color: "#2f6f8f", weight: RAIL_W[f.properties["class"]] || 1, opacity: 0.8 };
    }, function (f, layer) { layer.bindPopup(popup(N.rail)); }, false);
  }
  L.control.layers(null, overlays, { collapsed: window.innerWidth < 700 }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
  map.on("focus", function () { map.scrollWheelZoom.enable(); });
  map.on("blur", function () { map.scrollWheelZoom.disable(); });
})();
