"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  kids.forEach((k) => e.append(k));
  return e;
};
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const sig = (v, n = 4) => (v === null || v === undefined ? "-" : v === 0 ? "0" : Math.abs(v) >= 1e5 || Math.abs(v) < 1e-3 ? v.toExponential(2) : String(+v.toPrecision(n)));
let META, RUN = 0, SPECS = [], CUR = null, ENVFLAV = {}, LAST_VERIFY = null, viewSeq = 0;

async function api(path, body) {
  const r = await fetch("/api/" + path, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Request failed");
  return j;
}
let toastTimer;
function toast(text) {
  $("toast").textContent = text; $("toast").hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => ($("toast").hidden = true), 7000);
}
const guard = (f) => async (...a) => { try { return await f(...a); } catch (e) { toast(e.message); } };

// ---- charts ----------------------------------------------------------------------
function layout(x, y, extra = {}) {
  const ax = (o) => ({ gridcolor: css("--grid"), linecolor: css("--line"), zeroline: false, ticks: "", automargin: true,
    titlefont: { size: 12 }, tickformat: "~g", ...o });
  return { margin: { l: 52, r: 12, t: 10, b: 42 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: "system-ui, sans-serif", size: 12, color: css("--ink2") }, xaxis: ax(x), yaxis: ax(y),
    hoverlabel: { bgcolor: css("--surface"), bordercolor: css("--line"), font: { color: css("--ink") } },
    legend: { orientation: "h", y: 1.12, x: 0, font: { color: css("--ink2") } }, ...extra };
}
const CONF = { displayModeBar: false, responsive: true };
const sized = new ResizeObserver((list) => list.forEach((o) => { if (o.contentRect.width && o.target.data) Plotly.Plots.resize(o.target); }));
function draw(id, data, lay) { Plotly.react($(id), data, lay, CONF); sized.observe($(id)); }
// Length is an ordered quantity, so it gets one hue from light (short) to dark (long).
const RAMP = { light: ["#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96", "#0a2c5c"], dark: ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac"] };
const dark = () => document.documentElement.dataset.theme === "dark";
const ramp = (i, n) => RAMP[dark() ? "dark" : "light"][n === 1 ? 2 : Math.round((i * 5) / (n - 1))];

// ---- transistor page -------------------------------------------------------------
let CURVES = [], POINT = null;
const AXES = {
  gmid: ["gm/ID (1/V)", 1, "linear"], jd: ["ID/W (uA/um)", 1e6, "log"], av: ["gm/gds", 1, "linear"],
  ft: ["fT (GHz)", 1e-9, "log"], vdsat: ["VDSAT (mV)", 1e3, "linear"],
};
const loadCurves = guard(async () => {
  const L = [...$("d-L").querySelectorAll('[aria-pressed="true"]')].map((b) => +b.dataset.L);
  if (!L.length) return;
  CURVES = await api("curves", { dev: $("d-dev").value, wf: +$("d-wf").value, vds: +$("d-vds").value, vsb: +$("d-vsb").value, L });
  drawDevices();
});
function drawDevices() {
  const xk = $("d-x").value;
  // the length buttons double as the legend for all four charts
  $("d-L").querySelectorAll("button").forEach((b) => {
    const i = CURVES.findIndex((c) => c.L === +b.dataset.L);
    b.style.boxShadow = i < 0 ? "" : `inset 0 -3px 0 ${ramp(i, CURVES.length)}`;
  });
  for (const [id, x, y] of [["c-jd", "jd", "gmid"], ["c-av", xk, "av"], ["c-ft", xk, "ft"], ["c-vdsat", xk, "vdsat"]]) {
    const [xt, xs, xl] = AXES[x], [yt, ys, yl] = AXES[y];
    const data = CURVES.map((c, i) => ({ x: c[x].map((v) => v * xs), y: c[y].map((v) => v * ys), name: `L = ${c.L}`, mode: "lines",
      line: { width: 2, color: ramp(i, CURVES.length) }, hovertemplate: "%{y:.4~g}" }));
    if (POINT && POINT.dev === $("d-dev").value)
      data.push({ x: [POINT[x] * xs], y: [POINT[y] * ys], name: "Your transistor", mode: "markers", hovertemplate: "%{y:.4~g}",
        marker: { size: 11, color: css("--s2"), line: { width: 2, color: css("--surface") } } });
    draw(id, data, layout({ title: xt, type: xl }, { title: yt, type: yl }, { hovermode: "x unified", showlegend: false }));
  }
}
function fillLengths() {
  const Ls = META.devices[$("d-dev").value].L, on = Ls.filter((x) => [0.15, 0.35, 0.5, 1, 2].includes(x));
  $("d-L").replaceChildren(...Ls.map((L) => {
    const b = el("button", { type: "button", textContent: L });
    b.dataset.L = L; b.setAttribute("aria-pressed", on.includes(L));
    b.onclick = () => {
      const was = b.getAttribute("aria-pressed") === "true";
      if (!was && $("d-L").querySelectorAll('[aria-pressed="true"]').length >= 6) return toast("Six lengths at most. Turn one off first.");
      b.setAttribute("aria-pressed", !was); loadCurves();
    };
    return b;
  }));
  const keep = $("k-L").value;
  $("k-L").replaceChildren(...Ls.map((L) => el("option", { value: L, textContent: L })));
  $("k-L").value = Ls.includes(+keep) ? keep : 0.5;
}
function table(head, rows, left = [0]) {
  const cell = (t, v, i) => { const c = el(t); if (v instanceof Node) c.append(v); else c.textContent = v; if (left.includes(i)) c.className = "l"; return c; };
  return el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h, i) => cell("th", h, i)))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((v, i) => cell("td", v, i))))));
}
const calculate = guard(async () => {
  const scale = { gmid: 1, vstar: 1e-3, jd: 1e-6, vgs: 1, ft: 1e9, ID: 1e-6, gm: 1e-6, W: 1 };
  const q = { dev: $("d-dev").value, wf: +$("d-wf").value, vds: +$("d-vds").value, vsb: +$("d-vsb").value };
  q[$("k-inv").value] = +$("k-invv").value * scale[$("k-inv").value];
  q[$("k-mag").value] = +$("k-magv").value * scale[$("k-mag").value];
  if ($("k-len").value === "L") q.L = +$("k-L").value; else q.gain = +$("k-gain").value;
  const r = await api("size", q);
  POINT = r; drawDevices();
  const f = [["W (exact)", r.W, "um"], ["Fingers", `${r.nf} x ${r.wf}`, "um"], ["L", r.L, "um"], ["ID", r.ID * 1e6, "uA"], ["ID/W", r.jd * 1e6, "uA/um"],
    ["gm/ID", r.gmid, "1/V"], ["V*", r.vstar * 1e3, "mV"], ["gm", r.gm * 1e6, "uS"], ["gmb", r.gmb * 1e6, "uS"], ["ro", r.ro * 1e-3, "kohm"],
    ["gm/gds", r.av, ""], ["fT", r.ft * 1e-9, "GHz"], ["VGS", r.vgs, "V"], ["VTH", r.vth, "V"], ["VDSAT", r.vdsat * 1e3, "mV"],
    ["Cgg", r.cgg * 1e15, "fF"], ["Cgs", r.cgs * 1e15, "fF"], ["Cgd", r.cgd * 1e15, "fF"], ["Cdb", r.cdb * 1e15, "fF"],
    ["Noise, white", r.vn_white * 1e9, "nV/rtHz"], ["Noise at 1 kHz", r.vn_1k * 1e9, "nV/rtHz"], ["Flicker corner", r.fco * 1e-6, "MHz"], ["Active area", r.area, "um2"]];
  $("k-out").replaceChildren(el("p", { className: "hint mark", textContent: "Marked on the charts with an orange dot." }), table(["Result", "Value", "Unit"], f.map(([a, b, c]) => [a, typeof b === "string" ? b : sig(b), c]), [0, 2]));
});

// ---- design space page -----------------------------------------------------------
const topo = () => META.topologies[$("s-topo").value];
function num(id, value, label, onchange) {
  const i = el("input", { type: "number", step: "any", id, value }); i.setAttribute("aria-label", label);
  if (onchange) i.onchange = onchange; return i;
}
function setTopology() {
  const t = topo();
  $("s-blurb").textContent = t.blurb;
  const env = [["vdd", "VDD (V)"], ["vcm", "Input common mode (V)"], ["vout", "Output DC level (V)"], ["CL", "Load CL (pF)"], ["iref", "Reference current (uA)"]];
  $("s-env").replaceChildren(...env.map(([k, l]) => el("label", { textContent: l }, num("e-" + k, t.env[k], l))));
  $("s-flav").replaceChildren(...Object.entries(t.groups).map(([g, x]) => {
    const s = el("select", { id: "f-" + g }, ...x.options.map((d) => el("option", { value: d, textContent: META.devices[d].label.replace(" 1.8 V", "") })));
    s.value = x.flavor; return el("label", { textContent: x.label }, s);
  }));
  $("s-knobs").replaceChildren(...t.knobs.map((k) => el("div", { className: "knob" },
    el("span", { textContent: k.label + " " }, el("small", { textContent: k.unit })),
    num("lo-" + k.key, k.lo, k.label + " low"), num("hi-" + k.key, k.hi, k.label + " high"))));
  const opts = () => [...Object.entries(META.metrics).map(([k, m]) => el("option", { value: k, textContent: `${m.label} (${m.unit})` })),
    ...t.knobs.map((k) => el("option", { value: k.key, textContent: `${k.label} (${k.unit})` }))];
  for (const [id, d] of [["s-x", "power"], ["s-y", "ugf"], ["s-c", "gain_db"]]) {
    const keep = $(id).value; $(id).replaceChildren(...opts()); $(id).value = keep || d; if (!$(id).value) $(id).value = d;
  }
}
const sweepBody = () => {
  const t = topo(), v = (id) => +$(id).value;
  return { topo: $("s-topo").value, mode: $("s-mode").value, n: v("s-n"),
    env: Object.fromEntries(["vdd", "vcm", "vout", "CL", "iref"].map((k) => [k, v("e-" + k)])),
    flavors: Object.fromEntries(Object.keys(t.groups).map((g) => [g, $("f-" + g).value])),
    ranges: Object.fromEntries(t.knobs.map((k) => [k.key, [v("lo-" + k.key), v("hi-" + k.key)]])) };
};
async function waitJob() {
  const buttons = [$("s-run"), $("s-refine")]; buttons.forEach((b) => (b.disabled = true)); $("s-prog").hidden = false;
  try {
    for (;;) {
      const j = await api("job");
      $("s-prog").value = j.total ? j.done / j.total : 0;
      if (j.state === "error") throw new Error(j.error);
      if (j.state === "done") { RUN = j.run; return; }
      await new Promise((r) => setTimeout(r, 150));
    }
  } finally { buttons.forEach((b) => (b.disabled = false)); $("s-prog").hidden = true; }
}
const runSweep = guard(async () => { await api("sweep", sweepBody()); await waitJob(); $("s-design").hidden = true; CUR = null; await refreshView(); });
const refineRun = guard(async () => {
  if (!RUN) throw new Error("Build the design database first.");
  await api("refine", { run: RUN, specs: SPECS, goal: $("s-goal").value, n: 5000 }); await waitJob(); await refreshView();
});
function drawSpecs(alone, valid) {
  $("s-specs").replaceChildren(...SPECS.map((s, i) => {
    const m = META.metrics[s[0]];
    const op = el("select", {}, ...[[">=", "at least"], ["<=", "at most"]].map(([v, t]) => el("option", { value: v, textContent: t }))); op.value = s[1];
    op.setAttribute("aria-label", m.label + " direction");
    op.onchange = () => { s[1] = op.value; refreshView(); };
    const val = num("", s[2], m.label + " limit", () => { s[2] = +val.value; refreshView(); });
    const share = el("span", { className: "share" });
    if (alone && valid) {
      const p = (100 * alone[i]) / valid, bar = el("i"); bar.style.width = p + "%";
      share.append(el("span", { className: "meter" }, bar), `${p < 10 ? p.toFixed(1) : p.toFixed(0)}% meet this alone`);
    }
    const x = el("button", { className: "quiet", textContent: "×", title: "Remove this spec" }); x.setAttribute("aria-label", "Remove " + m.label);
    x.onclick = () => { SPECS.splice(i, 1); refreshView(); };
    return el("div", { className: "spec" }, el("span", { textContent: m.label }), op, val, el("small", { textContent: m.unit }), share, x);
  }));
}
const axisName = (k) => { const m = META.metrics[k] || topo().knobs.find((x) => x.key === k); return `${m.label} (${m.unit})`; };
const LOGS = new Set(["ugf", "power", "idd", "area", "vn1k", "vn100k", "vnrms", "sr", "fom", "vos_abs", "iss"]);
let VIEW = null;
const refreshView = guard(async () => {
  if (!RUN) return drawSpecs();
  const seq = ++viewSeq;
  const v = await api("view", { run: RUN, specs: SPECS, x: $("s-x").value, y: $("s-y").value, color: $("s-c").value, goal: $("s-goal").value });
  if (seq !== viewSeq) return;               // a newer request is on its way
  VIEW = v; drawSpecs(v.alone, v.valid);
  const n = (x) => x.toLocaleString("en");
  $("s-count").textContent = `${n(v.total)} designs, ${n(v.valid)} with a valid operating point, ${n(v.passing)} meet every spec.` +
    (v.passing ? "" : " Loosen the spec with the smallest share, widen the ranges, or refine.");
  drawSpace();
});
function drawSpace() {
  if (!VIEW) return;
  const v = VIEW, cn = axisName($("s-c").value), xk = $("s-x").value, yk = $("s-y").value;
  const tip = "%{x:.4~g}, %{y:.4~g}<br>" + cn + ": %{customdata[1]:.4~g}";
  const mk = (p) => ({ x: p.x, y: p.y, customdata: p.i.map((i, j) => [i, p.c[j]]), type: "scattergl", mode: "markers", hovertemplate: tip + "<extra></extra>" });
  const scale = dark() ? [[0, "#0f4a96"], [1, "#cce3fd"]] : [[0, "#b6d5f8"], [1, "#0e3d7e"]];
  const data = [
    { ...mk(v.rest), name: "Misses a spec", marker: { size: 4, color: css("--rest"), opacity: 0.55 }, visible: SPECS.length ? true : "legendonly",
      // plotly gives the pointer to the smallest marker, so grey points would steal clicks from the good ones
      ...(v.passing ? { hoverinfo: "skip", hovertemplate: null } : {}) },
    { ...mk(v.good), name: SPECS.length ? "Meets every spec" : "Valid design", marker: { size: 6, color: v.good.c, colorscale: scale, showscale: true,
      colorbar: { title: { text: cn, side: "right", font: { size: 11 } }, thickness: 10, outlinewidth: 0 } } },
    { ...mk(v.front), name: "Pareto front", mode: "lines+markers", line: { color: css("--s2"), width: 2, shape: "linear" },
      marker: { size: 8, color: css("--s2"), line: { width: 1.5, color: css("--surface") } } }];
  if (CUR && CUR.metrics) {
    const val = (k) => (k in CUR.metrics ? CUR.metrics[k] : CUR.knobs[k]);
    data.push({ x: [val(xk)], y: [val(yk)], type: "scattergl", mode: "markers", name: "Selected", hoverinfo: "skip",
      marker: { size: 17, symbol: "circle-open", color: css("--ink"), line: { width: 2.5 } } });
  }
  draw("s-plot", data, layout({ title: axisName(xk), type: LOGS.has(xk) ? "log" : "linear" }, { title: axisName(yk), type: LOGS.has(yk) ? "log" : "linear" },
    { hovermode: "closest", showlegend: true, uirevision: xk + yk + RUN }));
  if (!$("s-plot").dataset.on) {
    $("s-plot").dataset.on = 1;
    $("s-plot").on("plotly_click", (e) => { const p = e.points.find((q) => q.customdata); if (p) openDesign(p.customdata[0]); });
  }
}
const openDesign = guard(async (i) => {
  const d = await api("design", { run: RUN, i });
  CUR = { run: RUN, i, ...d };
  $("s-design").hidden = false; $("s-dtitle").textContent = `${d.title}, design ${i}`;
  $("s-schem").replaceChildren(schematic(META.topologies[d.topo], d));
  $("s-devs").replaceChildren(table(["Device", "Type", "Fingers", "L um", "ID uA", "gm/ID", "gm/gds", "Sat. margin mV"], d.devices.map((m) =>
    [m.name, META.devices[m.dev].short, `${m.nf} x ${m.wf}`, m.L, sig(m.id * 1e6, 3), sig(m.gmid, 3), sig(m.av, 3), sig((m.vds - m.vdsat) * 1e3, 3)]), [0, 1]));
  $("s-mets").replaceChildren(table(["Prediction", "Value", "Unit"], Object.entries(META.metrics).map(([k, m]) => [m.label, sig(d.metrics[k]), m.unit]), [0, 2]));
  drawSpace(); setTitle("space");
});
const pickBest = guard(async () => {
  if (!VIEW) throw new Error("Build the design database first.");
  if (VIEW.best === null) throw new Error(SPECS.length ? "No design meets every spec yet." : "Add a spec, or choose a metric under \"Best means\".");
  await openDesign(VIEW.best);
});

// Draw the circuit from grid coordinates; PMOS-input circuits are the same drawing upside down.
function schematic(t, d) {
  const g = t.draw, NS = "http://www.w3.org/2000/svg";
  const Y = (y) => (t.flip ? g.h - y : y);
  const s = (tag, a, text) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); if (text !== undefined) e.textContent = text; return e; };
  const [x0, x1] = g.w, svg = s("svg", { viewBox: `${x0 - 2.2} -0.9 ${x1 - x0 + 4.4} ${g.h + 1.8}`, role: "img", "aria-label": d.title + " schematic with sizes" });
  const path = (p, c) => svg.append(s("polyline", { points: p.map((q) => q.join(",")).join(" "), class: c }));
  const txt = (x, y, v, anchor = "middle", c = "") => svg.append(s("text", { x, y, "text-anchor": anchor, class: c }, v));
  const e = d.env, dev = Object.fromEntries(d.devices.map((m) => [m.name, m]));
  for (const [y, name] of [[Y(0), t.flip ? "GND" : "VDD"], [Y(g.h), t.flip ? "VDD" : "GND"]]) {
    path([[x0 - 0.6, y], [x1 + 0.4, y]], "w"); txt(x0 - 0.8, y + 0.14, name === "VDD" ? `VDD ${e.vdd} V` : name, "end", "sub");
  }
  for (const w of g.wires) { const p = []; for (let i = 0; i < w.length; i += 2) p.push([w[i], Y(w[i + 1])]); path(p, "w"); }
  for (const [x, y] of g.dots) svg.append(s("circle", { cx: x, cy: Y(y), r: 0.09, fill: "currentColor" }));
  for (const [x, y, v, a] of g.labels) txt(x, Y(y) + 0.14, v, a);
  const passive = (n, v) => (n[0] === "c" ? `Cc ${sig(v * 1e12, 3)} pF` : `Rz ${sig(v / 1e3, 3)} k`);
  for (const [n, a, y, b] of g.r || []) {
    const p = [[a, Y(y)]]; for (let i = 0; i < 6; i++) p.push([a + ((b - a) * (i + 0.5)) / 6, Y(y) + (i % 2 ? 0.18 : -0.18)]);
    path([...p, [b, Y(y)]], "m"); txt((a + b) / 2, Y(y) - 0.4, passive(n, d.passives[n]), "middle", "sub");
  }
  for (const [n, a, y, b] of g.c || []) {
    const m = (a + b) / 2; path([[a, Y(y)], [m - 0.1, Y(y)]], "w"); path([[m + 0.1, Y(y)], [b, Y(y)]], "w");
    for (const x of [m - 0.1, m + 0.1]) path([[x, Y(y) - 0.32], [x, Y(y) + 0.32]], "m");
    txt(m, Y(y) + 0.75, passive(n, d.passives[n]), "middle", "sub");
  }
  for (const [n, [x, yy, side]] of Object.entries(g.mos)) {
    const y = Y(yy), m = dev[n], pmos = META.devices[m.dev].pol < 0;
    path([[x, y - 1], [x, y - 0.4], [x + side * 0.3, y - 0.4]], "w"); path([[x, y + 1], [x, y + 0.4], [x + side * 0.3, y + 0.4]], "w");
    path([[x + side * 0.3, y - 0.55], [x + side * 0.3, y + 0.55]], "m"); path([[x + side * 0.48, y - 0.42], [x + side * 0.48, y + 0.42]], "m");
    if (pmos) svg.append(s("circle", { cx: x + side * 0.6, cy: y, r: 0.1, class: "w" }));
    path([[x + side * (pmos ? 0.7 : 0.48), y], [x + side, y]], "w");
    const a = side < 0 ? "start" : "end", tx = x - side * 0.2;
    txt(tx, y - 0.12, n, a); txt(tx, y + 0.3, `${sig(m.nf * m.wf, 3)}/${m.L}`, a, "sub"); txt(tx, y + 0.68, `${sig(m.id * 1e6, 3)} uA`, a, "sub");
  }
  return svg;
}

// ---- verify page -----------------------------------------------------------------
let verifySeq = 0;
const verify = guard(async (again) => {
  // Keep the design with its request: another one may be picked before ngspice answers.
  const d = again === true && LAST_VERIFY ? LAST_VERIFY.design : CUR;
  if (!d) return;
  const seq = ++verifySeq;
  show("check"); $("v-empty").hidden = false; $("v-body").hidden = true;
  $("v-empty").textContent = "Simulating in ngspice. This takes a few seconds, or longer if other simulations are already running.";
  let res;
  try {
    res = await api("verify", { run: d.run, i: d.i, corner: $("v-corner").value });
  } catch (e) { if (seq === verifySeq) $("v-empty").textContent = "The simulation failed: " + e.message; return; }
  if (seq !== verifySeq) return;
  LAST_VERIFY = { ...res, design: d };
  $("v-netlist").hidden = true; $("v-net").textContent = "Show netlist";
  $("v-empty").hidden = true; $("v-body").hidden = false; $("v-title").textContent = `${d.title}, design ${d.i}`;
  drawVerify(); setTitle("check");
});
function drawVerify() {
  const v = LAST_VERIFY; if (!v || $("v-body").hidden) return;
  $("v-note").textContent = (v.corner === "tt" ? "Red marks an error above 10%, 1 dB, 2 degrees or 20 mV." :
    `The prediction is for the typical corner, the simulation is for ${v.corner}. The differences show process variation.`) + (v.note ? " " + v.note : "");
  const LIM = { "%": 10, dB: 1, deg: 2, V: 0.02, mV: 20 };
  const err = (e, u) => {
    if (e === null || e === undefined) return "-";
    const d = u === "%" ? 1 : u === "dB" ? 2 : u === "V" ? 3 : 1;
    const t = e.toFixed(d);
    return `${+t === 0 ? (0).toFixed(d) : (e > 0 ? "+" : "") + t} ${u}`;
  };
  const t = table(["Quantity", "Predicted", "ngspice", "Unit", v.corner === "tt" ? "Error" : "Difference", "Hand formula", v.corner === "tt" ? "Hand error" : "Hand diff."], v.rows.map((r) =>
    [r.label, sig(r.pred), sig(r.sim), r.unit, err(r.err, r.err_unit), sig(r.hand), err(r.hand_err, r.err_unit)]), [0, 3]);
  t.querySelectorAll("tbody tr").forEach((tr, i) => {
    const r = v.rows[i];
    for (const [j, e] of [[4, r.err], [6, r.hand_err]]) if (e !== null && Math.abs(e) > LIM[r.err_unit]) tr.children[j].classList.add("off");
  });
  $("v-rows").replaceChildren(t);
  const pair = (id, x, a, b, xt, yt) => draw(id, [
    { x, y: b, name: "ngspice", mode: "lines", line: { width: 6, color: css("--rest") }, hovertemplate: "%{y:.4~g}" },
    { x, y: a, name: "Predicted", mode: "lines", line: { width: 2, color: css("--s1") }, hovertemplate: "%{y:.4~g}" }],
    layout({ title: xt, type: "log", tickformat: "~s" }, { title: yt }, { hovermode: "x unified", showlegend: true }));
  pair("v-mag", v.curves.f, v.pred.mag, v.curves.mag, "Frequency (Hz)", "dB");
  pair("v-ph", v.curves.f, v.pred.ph, v.curves.ph, "Frequency (Hz)", "degrees");
  $("v-stepbox").hidden = !v.step;
  if (v.step) draw("v-step", [
    { x: v.step.t.map((q) => q * 1e6), y: v.step.vin, name: "Input", mode: "lines", line: { width: 2, color: css("--rest") }, hovertemplate: "%{y:.4~g}" },
    { x: v.step.t.map((q) => q * 1e6), y: v.step.v, name: "Output (ngspice)", mode: "lines", line: { width: 2, color: css("--s1") }, hovertemplate: "%{y:.4~g}" }],
    layout({ title: "Time (us)" }, { title: "V" }, { hovermode: "x unified", showlegend: true }));
  $("v-dev").replaceChildren(table(["Device", "ID uA", "ngspice", "gm uS", "ngspice", "gds uS", "ngspice", "VDS V", "ngspice", "gm/ID", "ngspice"], v.design.devices.map((m) => {
    const s = v.dev[m.name];
    return [m.name, sig(m.id * 1e6), sig(s.id * 1e6), sig(m.gm * 1e6), sig(s.gm * 1e6), sig(m.gds * 1e6), sig(s.gds * 1e6), sig(m.vds), sig(s.vds), sig(m.gmid), sig(s.gmid)];
  })));
}

// ---- start -----------------------------------------------------------------------
function show(tab) {
  document.querySelectorAll("main").forEach((m) => (m.hidden = m.id !== tab));
  document.querySelectorAll("nav button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === tab));
  window.dispatchEvent(new Event("resize"));
  setTitle(tab);
}
// The window title says which page and which design is open.
function setTitle(tab) {
  const page = document.querySelector(`nav button[data-tab="${tab}"]`).textContent;
  const d = tab === "check" ? LAST_VERIFY && !$("v-body").hidden && LAST_VERIFY.design : CUR && !$("s-design").hidden && tab === "space" ? CUR : null;
  document.title = `Mizan - ${page}` + (d ? ` - ${d.title}, design ${d.i} - SKY130` : " - SKY130");
}
const CORNER_NAMES = { tt: " (typical)", ss: " (both slow)", ff: " (both fast)", sf: " (NMOS fast, PMOS slow)", fs: " (NMOS slow, PMOS fast)" };
// Example specs: the Miller set when a Miller OTA is chosen, else the 5T set.
const EXAMPLES = {
  ota5t: { topo: "ota5t_p", env: { vdd: 1.8, vcm: 0.5, vout: 0.55, CL: 5, iref: 10 },
    specs: [["gain_db", ">=", 32], ["ugf", ">=", 5], ["pm", ">=", 70], ["idd", "<=", 20], ["cmrr_db", ">=", 70], ["cm_lo", "<=", 0.2], ["cm_hi", ">=", 1.1], ["satm", ">=", 30]] },
  miller: { topo: "miller_n", env: { vdd: 1.8, vcm: 1.1, vout: 0.9, CL: 5, iref: 10 },
    specs: [["gain_db", ">=", 70], ["ugf", ">=", 10], ["pm", ">=", 60], ["sr", ">=", 8], ["cmrr_db", ">=", 70], ["swing", ">=", 1.4], ["vn100k", "<=", 150], ["satm", ">=", 50]] },
};
guard(async () => {
  document.documentElement.dataset.theme = localStorage.getItem("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  META = await api("meta");
  $("d-dev").append(...Object.entries(META.devices).map(([k, d]) => el("option", { value: k, textContent: d.label })));
  $("d-wf").append(...META.fingers.map((f) => el("option", { value: f, textContent: f + " um" }))); $("d-wf").value = 2;
  $("s-topo").append(...Object.entries(META.topologies).map(([k, t]) => el("option", { value: k, textContent: t.title })));
  $("s-add").append(el("option", { value: "", textContent: "Add a spec..." }), ...Object.entries(META.metrics).map(([k, m]) => el("option", { value: k, textContent: m.label })));
  $("s-goal").append(el("option", { value: "margin", textContent: "Most margin on every spec" }),
    ...Object.entries(META.metrics).map(([k, m]) => el("option", { value: k, textContent: `${m.better === "max" ? "Highest" : "Lowest"} ${m.label}` })));
  if (!META.has_sim) {          // tables from another simulator: nothing to run here
    $("tagline").textContent = `gm/ID design explorer, ${META.tech}`;
    $("s-verify").hidden = true;
    document.querySelectorAll('nav [data-tab="check"]').forEach((b) => { b.hidden = true; });
  }
  $("v-corner").append(...META.corners.map((c) => el("option", { value: c, textContent: c + CORNER_NAMES[c] })));
  SPECS = [["gain_db", ">=", 35], ["ugf", ">=", 5], ["pm", ">=", 60], ["satm", ">=", 50]];
  fillLengths(); setTopology(); drawSpecs(); loadCurves(); calculate();

  document.querySelectorAll("nav button").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
  $("theme").onclick = () => { const t = dark() ? "light" : "dark"; document.documentElement.dataset.theme = t; localStorage.setItem("theme", t); drawDevices(); drawSpace(); drawVerify(); };
  $("d-dev").onchange = () => { POINT = null; $("k-out").replaceChildren(); fillLengths(); loadCurves(); };
  ["d-wf", "d-vds", "d-vsb"].forEach((i) => ($(i).onchange = loadCurves)); $("d-x").onchange = drawDevices;
  $("k-len").onchange = () => { const g = $("k-len").value === "gain"; $("k-gain").hidden = !g; $("k-L").hidden = g; };
  $("calc").onsubmit = (e) => { e.preventDefault(); calculate(); };
  $("s-topo").onchange = setTopology; $("s-run").onclick = runSweep; $("s-refine").onclick = refineRun; $("s-best").onclick = pickBest;
  ["s-x", "s-y", "s-c", "s-goal"].forEach((i) => ($(i).onchange = refreshView));
  $("s-add").onchange = () => { const k = $("s-add").value, m = META.metrics[k]; if (m) SPECS.push([k, m.better === "max" ? ">=" : "<=", m.spec]); $("s-add").value = ""; refreshView(); };
  $("s-example").onclick = () => {
    const x = EXAMPLES[$("s-topo").value.split("_")[0]] || EXAMPLES.ota5t;
    $("s-topo").value = x.topo; setTopology();
    for (const k in x.env) $("e-" + k).value = x.env[k];
    SPECS = x.specs.map((v) => [...v]); refreshView();
    toast(`Specs loaded for the ${topo().title}. Press "Build design database".`);
  };
  $("s-verify").onclick = () => { $("v-corner").value = "tt"; verify(); }; $("v-corner").onchange = () => verify(true);
  $("v-net").onclick = () => { $("v-netlist").textContent = LAST_VERIFY.design.netlist; const h = ($("v-netlist").hidden = !$("v-netlist").hidden); $("v-net").textContent = h ? "Show netlist" : "Hide netlist"; };
  $("v-save").onclick = guard(async () => { const r = await api("save", { run: LAST_VERIFY.design.run, i: LAST_VERIFY.design.i, name: $("v-name").value, specs: SPECS }); toast(`Saved ${r.files.length} files in ${r.path}`); });
})();
