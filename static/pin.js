/* Pin-to-pin tab (Maharashtra pilot): drop an exporter pin and an importer pin on a map and get the analysis for that pair.
   Talks to /api/pin/meta and /api/pin/analyse. Requests road distance and geometry from OSRM (overview=full&geometries=geojson)
   to draw the actual road route on the map when reachable, falling back to straight line x 1.3 otherwise. */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 0) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: d });
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const inr = (v) => {
    const a = Math.abs(v), sg = v < 0 ? "−" : "";
    if (a >= 1e7) return sg + "₹" + num(a / 1e7, a >= 1e8 ? 0 : 1) + " crore";
    if (a >= 1e5) return sg + "₹" + num(a / 1e5, a >= 1e6 ? 0 : 1) + " lakh";
    return sg + "₹" + num(a);
  };
  const tons = (v) => (v >= 1e6 ? num(v / 1e6, 2) + " million t" : num(v) + " t");
  const FACTORS = [["compatibility", "Technical fit"], ["economic", "Economics"], ["co2", "CO₂"], ["utilization", "Use of waste"]];
  const STATUS = { PLACEHOLDER: ["Assumed", "PLACEHOLDER"], derived_estimate: ["Estimated", "derived_estimate"], derived_from_source: ["Estimated", "derived_estimate"], assumption: ["Assumed", "PLACEHOLDER"] };
  const statusTag = (a) => {
    const tier = a.tier || (STATUS[a.status] ? STATUS[a.status][0] : "Sourced");
    const cls = a.tier || a.status || "Sourced";
    const title = a.basis ? ` title="${esc(a.basis)}"` : "";
    return `<span class="tag ${esc(cls)}"${title}>${esc(tier)}</span>`;
  };
  const confSummary = (c) => {
    const parts = [];
    if (c.sourced) parts.push(`${c.sourced} sourced`);
    if (c.estimated) parts.push(`${c.estimated} estimated`);
    if (c.assumed) parts.push(`${c.assumed} assumed`);
    return parts.join(" · ") || `${c.placeholders} assumed`;
  };
  const TITLES = {
    pay: { pays: "This exchange pays for itself", marginal: "This exchange only just pays", loses: "This exchange costs more than it earns" },
    cost: { pays: "Moving it this far is a small cost", marginal: "Moving it this far is a noticeable cost", loses: "Moving it this far is a large cost" },
  };

  const S = { material: "ASH_POZ", exp: null, imp: null, active: "exp", tonnes: null, cap: null, chartUnit: "auto", mapLayer: "both" };
  let META = null, map = null, markers = {}, railLayers = [], roadLayer = null, mhLayer = null, chart = null, seq = 0, timer = null, data = null;
  const routed = new Map();     // "lat,lon;lat,lon" -> { km, coords } or null

  /* ------------------------------ tabs ------------------------------ */
  function showTab(which) {
    const pin = which === "pin";
    $("tab-state").setAttribute("aria-selected", String(!pin));
    $("tab-pin").setAttribute("aria-selected", String(pin));
    $("u-state-flow").hidden = pin;
    $("u-pin-flow").hidden = !pin;
    if (pin) { initMap(); setTimeout(() => map && map.invalidateSize(), 60); }
  }

  /* ------------------------------ map ------------------------------ */
  function initMap() {
    if (map || !META) return;
    const [la0, la1, lo0, lo1] = META.bbox;
    map = L.map("pmap", { scrollWheelZoom: false, maxBounds: [[la0 - 1, lo0 - 1], [la1 + 1, lo1 + 1]], minZoom: 5 });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "&copy; OpenStreetMap" }).addTo(map);
    if (META.state_boundary) {
      mhLayer = L.geoJSON(META.state_boundary, {
        style: { color: "#C47B45", weight: 2.4, opacity: 0.9, fillColor: "#C47B45", fillOpacity: 0.09 },
        interactive: false,
      }).addTo(map);
      map.fitBounds(mhLayer.getBounds().pad(0.05));
    } else {
      map.fitBounds([[la0, lo0], [la1, lo1]]);
    }
    L.rectangle([[la0, lo0], [la1, lo1]], { color: "#536878", weight: 1, dashArray: "4 6", opacity: 0.45, fill: false, interactive: false }).addTo(map);
    if (Array.isArray(META.rail_tracks)) {
      L.polyline(META.rail_tracks, {
        color: "#536878", weight: 1.2, opacity: 0.22, interactive: false,
      }).addTo(map);
    }
    map.on("click", (e) => place(S.active, [e.latlng.lat, e.latlng.lng]));
    drawPins();
  }
  const inBox = (p) => { const [la0, la1, lo0, lo1] = META.bbox; return p[0] >= la0 && p[0] <= la1 && p[1] >= lo0 && p[1] <= lo1; };
  function place(which, p) {
    if (!inBox(p)) { $("p-coords").textContent = "That spot is outside the Maharashtra pilot area. Drop the pin inside the dashed box."; return; }
    S[which] = [+p[0].toFixed(5), +p[1].toFixed(5)];
    if (which === "exp" && !S.imp) setActive("imp"); else if (which === "imp" && !S.exp) setActive("exp");
    drawPins(); run();
  }
  function setActive(w) { S.active = w; $("p-set-exp").setAttribute("aria-pressed", String(w === "exp")); $("p-set-imp").setAttribute("aria-pressed", String(w === "imp")); }
  function clearRouteLayers() {
    if (roadLayer) { roadLayer.remove(); roadLayer = null; }
    railLayers.forEach((ly) => ly.remove());
    railLayers = [];
  }
  function drawPins(routeBundle = null) {
    if (!map) return;
    for (const w of ["exp", "imp"]) {
      if (S[w]) {
        if (!markers[w]) {
          markers[w] = L.marker(S[w], { draggable: true, icon: L.divIcon({ className: "", html: `<span class="pinicon ${w}"></span>`, iconSize: [24, 24], iconAnchor: [12, 12] }) }).addTo(map);
          markers[w].bindTooltip(w === "exp" ? "Your plant" : "Receiving plant", { permanent: true, direction: "top", offset: [0, -12] });
          markers[w].on("dragend", () => { const ll = markers[w].getLatLng(); const p = [ll.lat, ll.lng]; if (!inBox(p)) { markers[w].setLatLng(S[w]); return; } S[w] = [+p[0].toFixed(5), +p[1].toFixed(5)]; drawPins(); run(); });
        } else markers[w].setLatLng(S[w]);
      } else if (markers[w]) { markers[w].remove(); markers[w] = null; }
    }
    clearRouteLayers();
    if (S.exp && S.imp) {
      const showRoad = S.mapLayer === "both" || S.mapLayer === "road";
      const showRail = S.mapLayer === "both" || S.mapLayer === "rail";
      const boundsPts = [S.exp, S.imp];

      // 1. Direct road route
      const rMain = routeBundle && routeBundle.main;
      if (showRoad) {
        const hasRoad = rMain && Array.isArray(rMain.coords) && rMain.coords.length > 1;
        const pts = hasRoad ? rMain.coords : [S.exp, S.imp];
        roadLayer = L.polyline(pts, {
          color: "#C47B45",
          weight: hasRoad ? 4 : 3,
          dashArray: hasRoad ? null : "6 6",
          opacity: S.mapLayer === "both" ? 0.78 : 0.9,
        }).addTo(map);
        roadLayer.bindTooltip(hasRoad ? `Direct Road (OSRM): ${num(rMain.km, 1)} km` : "Direct Road (1.3× straight-line estimate)");
        pts.forEach((pt) => boundsPts.push(pt));
      }

      // 2. Multimodal Train + Truck transfer route
      const mm = data && data.routes && data.routes.rail_multimodal;
      if (showRail && mm && mm.origin_terminal && mm.dest_terminal) {
        const oT = mm.origin_terminal, dT = mm.dest_terminal;
        const oLL = [oT.lat, oT.lon], dLL = [dT.lat, dT.lon];
        const fmRoute = routeBundle && routeBundle.firstMile;
        const lmRoute = routeBundle && routeBundle.lastMile;

        // Truck transfer leg 1: Exporter -> Origin Rail Terminal
        const fmPts = (fmRoute && Array.isArray(fmRoute.coords) && fmRoute.coords.length > 1) ? fmRoute.coords : [S.exp, oLL];
        const fmLine = L.polyline(fmPts, { color: "#A65E38", weight: 3, dashArray: "5 5", opacity: 0.9 }).addTo(map);
        fmLine.bindTooltip(`Truck transfer (1st mile): ${num(mm.first_mile_truck_km, 1)} km to ${oT.code}`);
        railLayers.push(fmLine);

        // Main Train corridor along IRGIS tracks: Origin Terminal -> ... -> Dest Terminal
        if (mm.available && Array.isArray(mm.track_coords) && mm.track_coords.length > 1) {
          const railPts = mm.track_coords;
          const railBase = L.polyline(railPts, { color: "#253746", weight: 4.5, opacity: 0.92 }).addTo(map);
          const railTies = L.polyline(railPts, { color: "#F3F0E9", weight: 1.8, dashArray: "7 9", opacity: 0.92 }).addTo(map);
          railBase.bindTooltip(`IRGIS Rail (${oT.code} → ${dT.code}): ${num(mm.rail_km, 1)} km`);
          railLayers.push(railBase, railTies);
          boundsPts.push(oLL, dLL);
        }

        // Truck transfer leg 2: Dest Rail Terminal -> Importer
        const lmPts = (lmRoute && Array.isArray(lmRoute.coords) && lmRoute.coords.length > 1) ? lmRoute.coords : [dLL, S.imp];
        const lmLine = L.polyline(lmPts, { color: "#A65E38", weight: 3, dashArray: "5 5", opacity: 0.9 }).addTo(map);
        lmLine.bindTooltip(`Truck transfer (last mile): ${num(mm.last_mile_truck_km, 1)} km from ${dT.code}`);
        railLayers.push(lmLine);

        // Station pins
        const mkTerm = (t, role) => {
          const m = L.marker([t.lat, t.lon], {
            icon: L.divIcon({ className: "", html: `<span class="railpin">${esc(t.code)}</span>`, iconSize: [26, 22], iconAnchor: [13, 11] }),
          }).addTo(map);
          m.bindTooltip(`${t.name} (${t.code}) · ${role} (${num(t.truck_km, 1)} km truck transfer)`);
          railLayers.push(m);
        };
        mkTerm(oT, oT.direct_rail_accessible ? "Near exporter railhead" : "Truck→Train transfer");
        if (dT.code !== oT.code) mkTerm(dT, dT.direct_rail_accessible ? "Near receiver railhead" : "Train→Truck transfer");
      }

      map.fitBounds(L.latLngBounds(boundsPts).pad(0.28), { maxZoom: 10 });
    }
    const f = (p) => (p ? `${p[0].toFixed(4)}, ${p[1].toFixed(4)}` : "not placed yet");
    $("p-coords").textContent = `Your plant: ${f(S.exp)}  ·  Receiving plant: ${f(S.imp)}`;
  }

  /* ------------------------------ analysis ------------------------------ */
  async function osrm(a, b) {
    const key = a.map((x) => x.toFixed(5)).join(",") + ";" + b.map((x) => x.toFixed(5)).join(",");
    if (routed.has(key)) return routed.get(key);
    let info = null;
    try {
      const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 5000);
      const r = await fetch(`https://router.project-osrm.org/route/v1/driving/${a[1]},${a[0]};${b[1]},${b[0]}?overview=full&geometries=geojson`, { signal: ctl.signal });
      clearTimeout(t);
      const j = await r.json();
      if (j && j.code === "Ok" && j.routes && j.routes[0] && j.routes[0].distance > 0) {
        const coords = j.routes[0].geometry && Array.isArray(j.routes[0].geometry.coordinates)
          ? j.routes[0].geometry.coordinates.map(([lon, lat]) => [lat, lon])
          : null;
        info = { km: j.routes[0].distance / 1000, coords };
      }
    } catch (e) { info = null; }
    routed.set(key, info);
    return info;
  }
  function query(roadKm, fmKm, lmKm) {
    const q = new URLSearchParams({ material: S.material, exp_lat: S.exp[0], exp_lon: S.exp[1], imp_lat: S.imp[0], imp_lon: S.imp[1] });
    if (S.tonnes) q.set("tonnes", S.tonnes);
    if (S.cap) q.set("capacity", S.cap);
    if (roadKm) q.set("road_km", roadKm);
    if (fmKm) q.set("rail_first_km", fmKm);
    if (lmKm) q.set("rail_last_km", lmKm);
    return "/api/pin/analyse?" + q;
  }
  async function fetchAnalysis(roadKm, fmKm, lmKm) {
    const r = await fetch(query(roadKm, fmKm, lmKm)); const j = await r.json();
    if (!r.ok) throw new Error(j.error || "Something went wrong");
    return j;
  }
  function cachedOsrm(a, b) {
    const key = a.map((x) => x.toFixed(5)).join(",") + ";" + b.map((x) => x.toFixed(5)).join(",");
    return routed.has(key) ? routed.get(key) : undefined;
  }
  async function run() {
    if (!(S.exp && S.imp)) {
      $("p-result").hidden = true;
      if ($("p-details-row")) $("p-details-row").hidden = true;
      $("p-empty").hidden = false;
      return;
    }
    const my = ++seq;
    $("p-result").style.opacity = ".55";
    try {
      const cMain = cachedOsrm(S.exp, S.imp);
      data = await fetchAnalysis(cMain ? cMain.km : null, null, null);
      if (my !== seq) return;
      render(); $("p-empty").hidden = true; $("p-result").hidden = false;
      if ($("p-details-row")) $("p-details-row").hidden = false;

      const mm = data.routes && data.routes.rail_multimodal;
      const oLL = mm && mm.origin_terminal ? [mm.origin_terminal.lat, mm.origin_terminal.lon] : null;
      const dLL = mm && mm.dest_terminal ? [mm.dest_terminal.lat, mm.dest_terminal.lon] : null;
      const cFm = oLL ? cachedOsrm(S.exp, oLL) : null;
      const cLm = dLL ? cachedOsrm(dLL, S.imp) : null;
      drawPins({ main: cMain, firstMile: cFm, lastMile: cLm });

      // Resolve any uncached OSRM road segments (direct road + first/last-mile truck transfers) in parallel
      const pMain = cMain === undefined ? osrm(S.exp, S.imp) : Promise.resolve(cMain);
      const pFm = oLL && cFm === undefined && mm.origin_terminal.straight_km > 0.3 ? osrm(S.exp, oLL) : Promise.resolve(cFm);
      const pLm = dLL && cLm === undefined && mm.dest_terminal.straight_km > 0.3 ? osrm(dLL, S.imp) : Promise.resolve(cLm);
      const [rMain, rFm, rLm] = await Promise.all([pMain, pFm, pLm]);
      if (my !== seq) return;
      if (rMain || rFm || rLm) {
        data = await fetchAnalysis(rMain ? rMain.km : null, rFm ? rFm.km : null, rLm ? rLm.km : null);
        if (my !== seq) return;
        render();
        drawPins({ main: rMain, firstMile: rFm, lastMile: rLm });
      }
    } catch (e) {
      if (my !== seq) return;
      $("p-empty").hidden = true; $("p-result").hidden = false;
      if ($("p-details-row")) $("p-details-row").hidden = true;
      $("p-hero").innerHTML = `<h2>No result</h2><p class="lead">${esc(e.message)}</p>`;
      if ($("p-sens-panel")) $("p-sens-panel").hidden = true;
    } finally { if (my === seq) $("p-result").style.opacity = ""; }
  }

  function render() {
    const D = data, m = D.material, pt = D.per_tonne, dist = D.distance, cost = m.cost_only;
    const srcTxt = dist.source === "routed" ? "road distance from OSRM routing" : "estimated: straight line × 1.3";
    const t = TITLES[cost ? "cost" : "pay"][D.verdict];
    let econ;
    if (cost) econ = `Hauling costs about <b>${inr(pt.transport_inr)}</b> per tonne, ${num(100 * pt.transport_inr / pt.gross_value_inr, 1)}% of the molasses price.`;
    else if (pt.net_inr >= 0) econ = `After handling and hauling you keep about <b>${inr(pt.net_inr)}</b> per tonne.`;
    else econ = `After handling and hauling you lose about <b>${inr(-pt.net_inr)}</b> per tonne.`;

    let be = "";
    if (!cost && D.break_even_km != null) {
      const ber = D.break_even_km_range;
      const rngTxt = ber && ber[1] > D.break_even_km ? ` (up to <b>${num(ber[1])} km</b> under optimistic assumptions)` : "";
      be = D.break_even_km <= 0
        ? ` At base prices this exchange does not break even on gate margin alone${rngTxt}; your pair is ${num(dist.km)} km.`
        : ` At base prices this exchange stops paying beyond about <b>${num(D.break_even_km)} km</b>${rngTxt}; your pair is ${num(dist.km)} km.`;
    }
    const lead = `${num(dist.km)} km by ${dist.mode} (${srcTxt}). ${econ}${be}`;

    const sg = cost ? -1 : 1, rg = pt.net_inr_range;
    const rangeTxt = `range ${inr(Math.min(sg * rg[0], sg * rg[1]))} to ${inr(Math.max(sg * rg[0], sg * rg[1]))}`;
    const co2 = pt.co2_net_t;
    const beDisp = D.break_even_km != null
      ? (D.break_even_km_range && D.break_even_km_range[1] > D.break_even_km ? `${num(D.break_even_km)} km (up to ${num(D.break_even_km_range[1])})` : `${num(D.break_even_km)} km`)
      : "n/a";
    const mTonnes = D.annual ? (D.annual.matched_tonnes ?? D.annual.tonnes) : null;
    const mCapped = D.annual && mTonnes < D.annual.tonnes;
    const annNet = D.annual ? (D.annual.matched_net_inr ?? D.annual.net_inr) : null;
    const annRng = D.annual ? (D.annual.matched_net_inr_range ?? D.annual.net_inr_range) : null;
    const k = [
      [cost ? "Haul cost" : "Net per tonne", inr(sg * pt.net_inr) + " /t", rangeTxt],
      co2 < 0 ? ["CO₂ added by hauling", num(-co2, 2) + " t/t", "no CO₂ saving is counted for this material"] : ["CO₂ avoided", num(co2, 2) + " t/t", "after hauling emissions"],
      ["Distance", num(dist.km) + " km", `by ${dist.mode}`],
      D.annual ? [
        cost ? "Haul cost per year" : "Net per year",
        inr(sg * annNet),
        `${mCapped ? `capped at ${tons(mTonnes)} of ${tons(D.annual.tonnes)}` : `for ${tons(mTonnes)}`} · range ${inr(Math.min(sg * annRng[0], sg * annRng[1]))} to ${inr(Math.max(sg * annRng[0], sg * annRng[1]))}`
      ]
               : [cost ? "Share of price" : "Break-even distance", cost ? num(100 * pt.transport_inr / pt.gross_value_inr, 1) + "%" : beDisp, cost ? "haul cost over molasses price" : "base (optimistic in brackets)"],
    ].map((x) => `<div class="kpi"><span>${x[0]}</span><b>${x[1]}</b><small>${x[2]}</small></div>`).join("");

    const chips = FACTORS.map(([key, label]) => { const v = D.factors[key];
      return v === null ? `<span class="score-chip na" title="Not counted: ${key === "utilization" ? "enter both tonnes and the receiver's capacity" : "no saving for this material"}">${label} <b>–</b></span>` : `<span class="score-chip">${label} <b>${num(v * 100, 0)}</b></span>`; }).join("");
    const c = D.confidence;
    const mh = D.maharashtra;
    let fit = "";
    if (D.annual && D.annual.fits_capacity !== null) fit = `<p class="muted">${D.annual.fits_capacity ? "The receiver's stated capacity covers your tonnage." : `The receiver's stated capacity (${tons(D.annual.matched_tonnes)}) is below your tonnage, so matched annual volume is capped there.`}</p>`;
    $("p-hero").innerHTML = `<p class="eyebrow">Pin to pin · ${esc(m.exporter)} to ${esc(m.importer)} · ${esc(m.name)}</p><h2>${esc(t)}</h2><p class="lead">${lead}</p>
      <div class="kpis">${k}</div>${m.value_note ? `<p class="muted">${esc(m.value_note)}</p>` : ""}${fit}
      <div class="badges"><span class="badge high" title="Weighted score from four factors">Match score <b>${num(D.score, 0)} / 100</b></span>${chips}
      <span class="badge ${c.level}">Confidence: <b>${cap(c.level)}</b> (${esc(confSummary(c))})</span><button type="button" class="linkbtn" id="p-why">see why</button></div>
      <p class="muted">Maharashtra context (${esc(D.request.steel_year || "V6")}): about ${tons(mh.supply_t)} a year of ${esc(m.short)} is produced and receivers across the state can absorb about ${tons(mh.receiver_capacity_t)} a year.</p>`;
    $("p-why").onclick = () => { const d = $("p-basis"); d.open = true; d.scrollIntoView({ behavior: "smooth", block: "start" }); };

    // route comparison card (Direct Road vs Multimodal Train + Truck)
    const rts = D.routes;
    if (rts && $("p-routes")) {
      const rr = rts.road, rm = rts.rail_multimodal;
      const recTrain = rts.recommended_mode === "rail_multimodal";
      $("p-routes-rec").textContent = recTrain ? "Recommended: Train + Truck (cheaper freight)" : "Recommended: Direct Road";
      const oT = rm.origin_terminal, dT = rm.dest_terminal;
      const oStatus = oT.direct_rail_accessible ? "Near railhead" : "Not directly on rail → Truck transfer";
      const dStatus = dT.direct_rail_accessible ? "Near railhead" : "Not directly on rail → Truck transfer";
      const diffTxt = rm.same_terminal
        ? "Both plants share the same nearest station"
        : (rm.cheaper_than_road ? `Saves ${inr(-rm.cost_diff_vs_road_inr_t)} /t vs road` : `Costs ${inr(rm.cost_diff_vs_road_inr_t)} /t more than road`);
      const co2DeltaKg = (rm.co2_saved_vs_road_t || 0) * 1000;
      $("p-routes").innerHTML = `
        <div class="route-card ${!recTrain ? "best" : ""}">
          <div class="route-card-head">
            <h3>Direct Road (Door-to-door)</h3>
            ${!recTrain ? '<span class="pill">Recommended</span>' : ""}
          </div>
          <ul class="route-legs">
            <li><span>Truck direct haul<small>${rr.source === "routed" ? "OSRM highway route" : "1.3× straight-line estimate"}</small></span><b>${num(rr.km, 1)} km</b></li>
            <li><span>Truck transfer stops<small>No rail unloading / reloading</small></span><b>0 km</b></li>
          </ul>
          <div class="route-stats">
            <div><span>Haul cost</span><b>${inr(rr.cost_inr_t)}/t</b></div>
            <div><span>${cost ? "Vs price" : "Net / t"}</span><b>${cost ? num(100 * rr.cost_inr_t / pt.gross_value_inr, 1) + "%" : inr(rr.net_inr_t)}</b></div>
            <div><span>Haul CO₂</span><b>${num(rr.co2_transport_t * 1000, 1)} kg/t</b></div>
          </div>
        </div>
        <div class="route-card ${recTrain ? "best" : ""}">
          <div class="route-card-head">
            <h3>Train + Truck Transfer</h3>
            ${recTrain ? '<span class="pill">Recommended</span>' : `<span class="tag">${esc(diffTxt)}</span>`}
          </div>
          <ul class="route-legs">
            <li><span>1. Truck → ${esc(oT.code)} (${esc(oT.name)})<small>${esc(oStatus)} · ${oT.truck_source === "routed" ? "OSRM road" : "1.3× est."}</small></span><b>${num(rm.first_mile_truck_km, 1)} km</b></li>
            <li><span>2. Train ${esc(oT.code)} → ${esc(dT.code)}<small>${rm.available ? rm.path.map((p) => esc(p.code)).join(" → ") : "Same nearest terminal — no rail leg"}</small></span><b>${num(rm.rail_km, 1)} km</b></li>
            <li><span>3. Truck ${esc(dT.code)} (${esc(dT.name)}) → Receiver<small>${esc(dStatus)} · ${dT.truck_source === "routed" ? "OSRM road" : "1.3× est."}</small></span><b>${num(rm.last_mile_truck_km, 1)} km</b></li>
          </ul>
          <div class="route-stats">
            <div><span>Haul cost</span><b>${inr(rm.cost_inr_t)}/t</b></div>
            <div><span>${cost ? "Transfer" : "Net / t"}</span><b>${cost ? inr(rm.truck_transfer_cost_inr_t) + " truck" : inr(rm.net_inr_t)}</b></div>
            <div><span>Haul CO₂</span><b>${num(rm.co2_transport_t * 1000, 1)} kg/t</b></div>
          </div>
          ${co2DeltaKg > 0 && rm.available ? `<small class="muted">Saves ~${num(co2DeltaKg, 1)} kg CO₂/t vs direct road (${num(rm.total_km, 1)} km total door-to-door).</small>` : ""}
        </div>`;
    }

    // chart
    const hasAnnual = Boolean(D.annual && mTonnes > 0);
    const useYr = hasAnnual && (S.chartUnit === "yr" || S.chartUnit === "auto");
    const scale = useYr ? mTonnes : 1;
    if ($("p-unit-yr")) {
      $("p-unit-yr").hidden = !hasAnnual;
      $("p-unit-t").setAttribute("aria-pressed", String(!useYr));
      $("p-unit-yr").setAttribute("aria-pressed", String(useYr));
    }
    const ctx = $("p-chart");
    if (chart) chart.destroy();
    const ylab = cost
      ? (useYr ? "Annual haul cost (₹/yr)" : "Haul cost (₹ per tonne)")
      : (useYr ? "Annual net value (₹/yr)" : "Net value (₹ per tonne)");
    const hasBand = D.curve.length > 0 && D.curve[0].low != null && D.curve[0].high != null;
    const hasRailCurve = D.curve.length > 0 && D.curve[0].rail_value != null;
    const datasets = [];
    if (hasBand) {
      datasets.push({
        label: cost ? "Low freight" : "Optimistic (high)",
        data: D.curve.map((p) => ({ x: p.km, y: p.high * scale })),
        borderColor: "rgba(113,155,112,0.55)",
        backgroundColor: "rgba(37,55,70,0.08)",
        borderDash: [4, 4],
        borderWidth: 1.5,
        pointRadius: 0,
        fill: "+1",
        tension: 0,
      });
      datasets.push({
        label: cost ? "High freight" : "Pessimistic (low)",
        data: D.curve.map((p) => ({ x: p.km, y: p.low * scale })),
        borderColor: "rgba(166,94,56,0.55)",
        borderDash: [4, 4],
        borderWidth: 1.5,
        pointRadius: 0,
        fill: false,
        tension: 0,
      });
    }
    datasets.push({
      label: cost ? "Direct road / V6 haul cost" : "Direct road / V6 net value",
      data: D.curve.map((p) => ({ x: p.km, y: p.value * scale })),
      borderColor: "#253746",
      backgroundColor: "#253746",
      pointRadius: 0,
      borderWidth: 2.5,
      tension: 0,
    });
    if (hasRailCurve) {
      datasets.push({
        label: "Train + this pair's truck transfer",
        data: D.curve.map((p) => ({ x: p.km, y: p.rail_value * scale })),
        borderColor: "#719B70",
        borderDash: [7, 4],
        borderWidth: 2.2,
        pointRadius: 0,
        tension: 0,
      });
    }
    if (!cost && D.curve.length) {
      datasets.push({
        label: "Break-even (₹0)",
        data: [{ x: D.curve[0].km, y: 0 }, { x: D.curve[D.curve.length - 1].km, y: 0 }],
        borderColor: "rgba(83,104,120,0.45)",
        borderDash: [6, 6],
        borderWidth: 1.2,
        pointRadius: 0,
      });
    }
    datasets.push({
      label: "Your pair (Road)",
      data: [{ x: dist.km, y: (cost ? pt.transport_inr : pt.net_inr) * scale }],
      showLine: false,
      pointRadius: 7,
      pointHoverRadius: 9,
      backgroundColor: "#C47B45",
      borderColor: "#F3F0E9",
      borderWidth: 2,
    });
    if (rts && rts.rail_multimodal && rts.rail_multimodal.available) {
      const rm = rts.rail_multimodal;
      datasets.push({
        label: "Your pair (Train + Truck)",
        data: [{ x: rm.rail_km, y: (cost ? rm.cost_inr_t : rm.net_inr_t) * scale }],
        showLine: false,
        pointStyle: "rectRot",
        pointRadius: 7,
        pointHoverRadius: 9,
        backgroundColor: "#719B70",
        borderColor: "#253746",
        borderWidth: 2,
      });
    }
    chart = new Chart(ctx, { type: "line", data: { datasets },
      options: { animation: false, responsive: true, maintainAspectRatio: false, parsing: false,
        scales: {
          x: { type: "linear", title: { display: true, text: "Haul distance (km)" } },
          y: { title: { display: true, text: ylab }, ticks: { callback: (v) => inr(v) } }
        },
        plugins: {
          legend: { position: "bottom" },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${inr(c.parsed.y)} at ${num(c.parsed.x, 0)} km` } }
        } } });
    const railNote = "Freight uses constant INR/t-km rates (switching from road to rail at 500 km where cheaper), so the curve slopes piecewise linearly rather than curving per truckload.";
    $("p-chart-note").textContent = useYr
      ? `Scaled to ${tons(mTonnes)}${mCapped ? ` (capped by receiver capacity from ${tons(D.annual.tonnes)})` : ""}. ${railNote} Shaded band shows optimistic to pessimistic parameter bounds.`
      : (cost
        ? `Molasses is paid for by the distillery at about ₹${num(pt.gross_value_inr)} per tonne; the line shows only haul cost. ${railNote}`
        : `Above ₹0 the exchange pays; below ₹0 it loses money. ${railNote} Shaded band shows Low to High price/freight assumptions.`);

    // pair-level sensitivity table
    const sens = D.sensitivity || [];
    if ($("p-sens-panel")) {
      $("p-sens-panel").hidden = !sens.length;
      if (sens.length) {
        $("p-sens").innerHTML = `<thead><tr><th class="l">Input</th><th>Provenance</th><th>Low → High</th><th>${cost ? "Net /t (Low→High)" : "Net /t (Low→High)"}</th><th>CO₂ /t (Low→High)</th><th>Break-even km</th></tr></thead><tbody>` +
          sens.map((r) => `<tr><td class="l">${esc(r.label)}</td><td><span class="tag ${esc(r.tier)}">${esc(r.tier)}</span></td><td>${num(r.low, 2)} → ${num(r.high, 2)} ${esc(r.unit)}</td><td>${inr(r.net_low_inr_t)} → ${inr(r.net_high_inr_t)}</td><td>${num(r.co2_low_t_t, 3)} → ${num(r.co2_high_t_t, 3)} t</td><td>${r.break_even_low_km != null ? `${num(r.break_even_low_km)} → ${num(r.break_even_high_km)} km` : "–"}</td></tr>`).join("") +
          "</tbody>";
      }
    }

    $("p-questions").innerHTML = D.questions.map((q) => `<li>${esc(q)}</li>`).join("");
    const as = c.assumptions.map((a) => `<tr><td class="l">${esc(a.label)}</td><td>${num(a.value, 2)} ${esc(a.unit)}</td><td>${num(a.range[0], 2)} to ${num(a.range[1], 2)}</td><td>${statusTag(a)}</td><td class="l"><span class="muted">${esc(a.basis || "")}</span></td></tr>`).join("");
    $("p-basis-body").innerHTML = `<p class="assump">${cap(c.level)} confidence for ${esc(m.name.toLowerCase())}: ${esc(confSummary(c))} across ${c.assumptions.length} key inputs. Replace estimated/assumed inputs with your own plant's quotes before relying on any figure.</p>
      <div class="tablewrap"><table><thead><tr><th class="l">Input</th><th>Value used</th><th>Range tested</th><th>Provenance</th><th class="l">Source / Basis</th></tr></thead><tbody>${as}</tbody></table></div>
      <p>Haul cost uses the V6 freight rates (road, or rail when the haul is 500 km or more and rail is cheaper). The match score uses the same four factors and weights as the state-level view: technical fit 30%, economics 25%, CO₂ 25%, use of waste 20%. Use of waste needs both your tonnes and the receiver's capacity; without them it is left out and the other weights scale up.</p>
      <p class="muted">Distance is ${dist.source === "routed" ? "a routed road distance from OSRM" : "an estimate: straight line (" + num(dist.straight_km, 1) + " km) × 1.3"}. The pilot area is Maharashtra's bounding box, not its exact border. Pins are your own locations; no plant register is used.</p>`;
  }

  /* ------------------------------ form ------------------------------ */
  function renderMaterials() {
    $("p-materials").innerHTML = META.materials.map((m) => `<button type="button" class="chip" data-id="${m.id}" aria-pressed="${S.material === m.id}">${esc(m.name)}</button>`).join("");
    $("p-materials").querySelectorAll("button").forEach((b) => (b.onclick = () => { S.material = b.dataset.id; renderMaterials(); run(); }));
    const m = META.materials.find((x) => x.id === S.material);
    $("p-mat-note").textContent = `Sent by a ${m.exporter.toLowerCase()}, received by a ${m.importer.toLowerCase()}.`;
  }
  async function init() {
    $("tab-state").onclick = () => showTab("state");
    $("tab-pin").onclick = () => showTab("pin");
    try { META = await (await fetch("/api/pin/meta")).json(); } catch (e) { $("tab-pin").disabled = true; return; }
    renderMaterials();
    $("p-set-exp").onclick = () => setActive("exp");
    $("p-set-imp").onclick = () => setActive("imp");
    $("p-clear").onclick = () => { S.exp = S.imp = null; setActive("exp"); drawPins(); run(); if (map) map.fitBounds(mhLayer ? mhLayer.getBounds().pad(0.05) : [[META.bbox[0], META.bbox[2]], [META.bbox[1], META.bbox[3]]]); };
    $("p-example").onclick = () => { initMap(); S.exp = [19.095, 74.749]; S.imp = [18.52, 73.86]; setActive("exp"); drawPins(); run(); };
    const numIn = (id, key) => ($(id).oninput = () => { clearTimeout(timer); timer = setTimeout(() => { const v = parseFloat($(id).value); S[key] = v > 0 ? v : null; run(); }, 450); });
    numIn("p-tonnes", "tonnes"); numIn("p-cap", "cap");
    if ($("p-unit-t")) $("p-unit-t").onclick = () => { S.chartUnit = "t"; if (data) render(); };
    if ($("p-unit-yr")) $("p-unit-yr").onclick = () => { S.chartUnit = "yr"; if (data) render(); };
    const setLayer = (mode) => {
      S.mapLayer = mode;
      [["both", "p-layer-both"], ["road", "p-layer-road"], ["rail", "p-layer-rail"]].forEach(([m, id]) => {
        if ($(id)) $(id).setAttribute("aria-pressed", String(m === mode));
      });
      if (S.exp && S.imp && data) {
        const mm = data.routes && data.routes.rail_multimodal;
        drawPins({
          main: cachedOsrm(S.exp, S.imp),
          firstMile: mm && mm.origin_terminal ? cachedOsrm(S.exp, [mm.origin_terminal.lat, mm.origin_terminal.lon]) : null,
          lastMile: mm && mm.dest_terminal ? cachedOsrm([mm.dest_terminal.lat, mm.dest_terminal.lon], S.imp) : null,
        });
      }
    };
    if ($("p-layer-both")) $("p-layer-both").onclick = () => setLayer("both");
    if ($("p-layer-road")) $("p-layer-road").onclick = () => setLayer("road");
    if ($("p-layer-rail")) $("p-layer-rail").onclick = () => setLayer("rail");
    if ($("mode-user")) $("mode-user").addEventListener("click", () => setTimeout(() => map && map.invalidateSize(), 100));
  }
  init();
})();
