const $ = (s) => document.querySelector(s);
const root = document.querySelector(".viz-root");
const css = (v) => getComputedStyle(root).getPropertyValue(v).trim();

const SERIES_ORDER = ["DEP_1M", "DEP_3M", "DEP_6M", "DEP_12M", "DEP_12P", "DEP_TOT"];
const colorOf = (k) => (k === "POLICY" ? css("--policy") : css(`--series-${SERIES_ORDER.indexOf(k) + 1}`));

const nf2 = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf1 = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf0 = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });
const pct = (x) => (x == null ? "—" : "%" + nf2.format(x));
const bp = (x) => (x == null ? "—" : (x > 0 ? "+" : "") + nf0.format(x) + " bp");
const mn = (x) => (x == null ? "—" : (x > 0 ? "+" : "") + nf1.format(x) + " mn TL");
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.font.size = 12;
const baseOpts = () => ({
  responsive: true, maintainAspectRatio: false, animation: false,
  interaction: { mode: "index", intersect: false },
  plugins: {
    legend: { position: "bottom", labels: { color: css("--text-secondary"), boxWidth: 10, boxHeight: 10, usePointStyle: true } },
    tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${pct(c.parsed.y)}` } },
  },
  scales: {
    x: { grid: { display: false }, ticks: { color: css("--text-secondary"), maxRotation: 0, autoSkipPadding: 18 } },
    y: { grid: { color: css("--grid") }, border: { display: false },
         ticks: { color: css("--text-secondary"), callback: (v) => "%" + nf0.format(v) } },
  },
});

const charts = {};
function draw(id, cfg) {
  charts[id]?.destroy();
  charts[id] = new Chart(document.getElementById(id), cfg);
}

async function loadOverview() {
  const o = await api("/api/overview");
  const s = o.snapshot;
  const badge = $("#srcBadge");
  badge.textContent = o.source === "demo" ? "DEMO · sentetik veri" : "TCMB EVDS";
  badge.className = "badge " + (o.source === "demo" ? "demo" : "evds");
  $("#asOf").textContent = "Veri tarihi: " + s.as_of;

  const tot = s.rows.find((r) => r.key === "DEP_TOT");
  const anomN = s.rows.filter((r) => r.anomaly).length;
  const tiles = [
    ["Politika göstergesi", pct(s.policy_rate), "4 hafta: " + bp(s.policy_chg_4w_bp)],
    ["Toplam mevduat faizi", pct(tot?.rate), "Haftalık: " + bp(tot?.chg_1w_bp)],
    ["Mevduat − politika", bp(tot?.spread_policy_bp), "Toplam vade için"],
    ["13 haftalık değişim", bp(tot?.chg_13w_bp), "Toplam vade için"],
    ["Bu hafta anomali", String(anomN), anomN ? "⚠ inceleme gerekli" : "✓ olağan"],
  ];
  $("#tiles").innerHTML = tiles.map(([k, v, d]) =>
    `<div class="tile"><div class="k">${k}</div><div class="v">${v}</div><div class="d">${d}</div></div>`).join("");

  $("#snapNote").textContent = `${s.as_of} haftası`;
  $("#snapTable").innerHTML =
    `<tr><th>Vade</th><th>Oran</th><th>1 hafta</th><th>4 hafta</th><th>13 hafta</th><th>Politikaya fark</th><th>z (1h)</th><th>Durum</th></tr>` +
    s.rows.map((r) => `<tr>
      <td><span class="sw" style="background:${colorOf(r.key)}"></span>${r.label}</td>
      <td>${pct(r.rate)}</td><td>${bp(r.chg_1w_bp)}</td><td>${bp(r.chg_4w_bp)}</td><td>${bp(r.chg_13w_bp)}</td>
      <td>${bp(r.spread_policy_bp)}</td><td>${r.zscore_1w == null ? "—" : nf2.format(r.zscore_1w)}</td>
      <td>${r.anomaly ? '<span class="flag">⚠ Anomali</span>' : '<span class="ok">✓ Olağan</span>'}</td></tr>`).join("");
  return o;
}

async function loadHistory(weeks) {
  const h = await api("/api/history" + (weeks ? `?weeks=${weeks}` : ""));
  const keys = [...SERIES_ORDER.filter((k) => k in h.series && k !== "DEP_TOT"), "POLICY"].filter((k) => k in h.series);
  draw("histChart", {
    type: "line",
    data: {
      labels: h.dates,
      datasets: keys.map((k) => ({
        label: h.labels[k], data: h.series[k], borderColor: colorOf(k), backgroundColor: colorOf(k),
        borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.15, spanGaps: true,
        borderDash: k === "POLICY" ? [6, 4] : [], stepped: k === "POLICY",
      })),
    },
    options: baseOpts(),
  });
}

async function loadCurve() {
  const c = await api("/api/curve");
  const names = { 0: "Bugün", 4: "4 hafta önce", 13: "13 hafta önce", 52: "52 hafta önce" };
  const alpha = { 0: 1, 4: 0.7, 13: 0.45, 52: 0.25 };
  const base = css("--series-1");
  const withA = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
  draw("curveChart", {
    type: "line",
    data: {
      datasets: c.map((cv) => ({
        label: `${names[cv.lag_weeks]} (${cv.date})`,
        data: cv.points.map((p) => ({ x: p.maturity_months, y: p.rate, label: p.label })),
        borderColor: withA(base, alpha[cv.lag_weeks]), backgroundColor: withA(base, alpha[cv.lag_weeks]),
        borderWidth: cv.lag_weeks === 0 ? 2.5 : 2, pointRadius: 4, pointHoverRadius: 6,
        borderDash: cv.lag_weeks === 0 ? [] : [4, 3],
      })),
    },
    options: (() => {
      const o = baseOpts();
      o.interaction = { mode: "nearest", intersect: false };
      o.scales.x = { type: "linear", grid: { display: false }, ticks: { color: css("--text-secondary"), callback: (v) => v + " ay" } };
      o.plugins.tooltip.callbacks.label = (ctx) => ` ${ctx.dataset.label} · ${ctx.raw.label}: ${pct(ctx.parsed.y)}`;
      return o;
    })(),
  });
}

async function loadPassThrough() {
  const pts = await api("/api/pass-through");
  draw("ptChart", {
    type: "bar",
    data: {
      labels: pts.map((p) => p.label),
      datasets: [
        { label: "Aynı hafta", data: pts.map((p) => p.beta_impact), backgroundColor: css("--series-1"), borderRadius: 4, borderSkipped: "start" },
        { label: "8 hafta kümülatif", data: pts.map((p) => p.beta_cum), backgroundColor: css("--series-2"), borderRadius: 4, borderSkipped: "start" },
      ],
    },
    options: (() => {
      const o = baseOpts();
      o.scales.y.ticks.callback = (v) => nf2.format(v);
      o.plugins.tooltip.callbacks.label = (c) => ` ${c.dataset.label}: ${nf2.format(c.parsed.y)}`;
      return o;
    })(),
  });
  $("#ptTable").innerHTML = `<tr><th>Vade</th><th>Aynı hafta</th><th>8h kümülatif</th><th>Yarılanma (hafta)</th><th>R²</th><th>Gözlem</th></tr>` +
    pts.map((p) => `<tr><td>${p.label}</td><td>${nf2.format(p.beta_impact)}</td><td>${nf2.format(p.beta_cum)}</td>
      <td>${p.half_life_weeks ?? "—"}</td><td>${nf2.format(p.r2)}</td><td>${p.n_obs}</td></tr>`).join("");
}

async function loadAnomalies() {
  const a = await api("/api/anomalies");
  $("#anomTable").innerHTML = a.length
    ? `<tr><th>Tarih</th><th>Vade</th><th>Haftalık değişim</th><th>z-skor</th></tr>` +
      a.map((r) => `<tr><td>${r.date}</td><td>${r.label}</td><td>${bp(r.chg_bp)}</td><td class="flag">⚠ ${nf2.format(r.zscore)}</td></tr>`).join("")
    : `<tr><td>✓ Son 26 haftada anomali yok.</td></tr>`;
}

async function loadPricing(data) {
  const p = data || (await api("/api/pricing"));
  $("#bookTable").innerHTML =
    `<tr><th>Vade</th><th>Banka %</th><th>Bakiye (mn TL)</th><th>Piyasa</th><th>Fark</th><th>Yıllık maliyet farkı</th></tr>` +
    p.rows.map((r) => `<tr data-key="${r.key}">
      <td><span class="sw" style="background:${colorOf(r.key)}"></span>${r.label}</td>
      <td><input type="number" step="0.05" class="in-rate" value="${r.bank_rate}"></td>
      <td><input type="number" step="500" class="in-vol" value="${r.volume_mn}"></td>
      <td>${pct(r.market_rate)}</td><td>${bp(r.gap_bp)}</td><td>${mn(r.annual_cost_vs_market_mn)}</td></tr>`).join("");
  $("#bookSummary").innerHTML =
    `Banka ağırlıklı ort.: <b>${pct(p.bank_wavg_rate)}</b> · Aynı vade dağılımında piyasa: <b>${pct(p.market_wavg_rate_same_mix)}</b> · ` +
    `Piyasaya göre yıllık faiz gideri farkı: <b>${mn(p.annual_cost_vs_market_mn)}</b> ` +
    `<span class="muted">(toplam bakiye ${nf0.format(p.total_volume_mn)} mn TL)</span>`;
}

async function saveBook() {
  const items = [...document.querySelectorAll("#bookTable tr[data-key]")].map((tr) => ({
    series_key: tr.dataset.key,
    rate: parseFloat(tr.querySelector(".in-rate").value),
    volume_mn: parseFloat(tr.querySelector(".in-vol").value),
  }));
  const btn = $("#btnSaveBook"); btn.disabled = true;
  try { await loadPricing(await api("/api/pricing", { method: "PUT", body: JSON.stringify(items) })); await loadScenario(); }
  catch (e) { alert("Kaydedilemedi: " + e.message); }
  finally { btn.disabled = false; }
}

let scenTimer;
async function loadScenario() {
  const shock = $("#shock").value, hz = $("#horizon").value;
  $("#shockVal").textContent = bp(+shock).replace("-", "−");
  $("#horizonVal").textContent = hz + " hafta";
  const s = await api(`/api/scenario?shock_bp=${shock}&horizon_weeks=${hz}`);
  $("#scenTable").innerHTML =
    `<tr><th>Vade</th><th>Aktarım</th><th>Piyasa şimdi</th><th>Piyasa beklenen</th><th>Sabit tutarsak fark</th><th>Takip edersek oran</th><th>Takip maliyet etkisi</th></tr>` +
    s.rows.map((r) => `<tr><td>${r.label}</td><td>${nf2.format(r.pass_through)}</td><td>${pct(r.market_now)}</td>
      <td>${pct(r.market_expected)}</td><td>${bp(r.hold_gap_bp)}</td><td>${pct(r.follow_rate)}</td><td>${mn(r.follow_annual_cost_chg_mn)}</td></tr>`).join("");
  $("#scenSummary").innerHTML =
    `Politika göstergesi ${pct(s.policy_expected)} olursa, ${s.horizon_weeks} hafta içinde piyasayı takip etmenin ` +
    `yıllık faiz giderine etkisi: <b>${mn(s.follow_total_annual_cost_chg_mn)}</b>. ` +
    `<span class="muted">Tahmin tarihsel aktarım katsayılarına dayanır.</span>`;
}

function mdToHtml(md, ungrounded) {
  let html = esc(md);
  for (const u of ungrounded || []) {
    const raw = esc(u.raw).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    html = html.replace(new RegExp(`(^|[^\\d,.])(${raw})(?![\\d])`), `$1<mark class="ungrounded" title="Olgularda karşılığı yok">$2</mark>`);
  }
  html = html.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|\s)_(.+?)_(\s|$)/g, "$1<i>$2</i>$3");
  const out = []; let inList = false;
  for (const line of html.split("\n")) {
    if (/^\s*[-•*]\s+/.test(line)) { if (!inList) { out.push("<ul>"); inList = true; } out.push("<li>" + line.replace(/^\s*[-•*]\s+/, "") + "</li>"); }
    else { if (inList) { out.push("</ul>"); inList = false; } if (line.trim()) out.push("<p>" + line.replace(/^#+\s*/, "") + "</p>"); }
  }
  if (inList) out.push("</ul>");
  return out.join("");
}

function renderNote(n) {
  if (!n) return;
  const v = n.validation;
  $("#noteMeta").textContent = `Motor: ${n.engine} · Veri tarihi: ${n.as_of}${n.created_at ? " · Üretim: " + n.created_at : ""}`;
  $("#noteBody").innerHTML = mdToHtml(n.text, v.ungrounded);
  const status = v.passed
    ? `<span class="ok">✓ Doğrulandı</span> — metindeki ${v.numbers_checked} sayının tamamı olgu setiyle eşleşti.`
    : `<span class="badc">✗ Doğrulanmadı</span> — ${v.numbers_checked} sayıdan ${v.ungrounded.length} tanesinin olgularda karşılığı yok (işaretli). İnsan incelemesi gerekli.`;
  $("#noteValidation").innerHTML = `<div class="val-box">${status}
    ${v.attempts > 1 ? `<div class="muted">Düzeltme turu: ${v.attempts - 1}</div>` : ""}
    ${v.fallback_reason ? `<div class="muted">Kural tabanlı yedek kullanıldı: ${esc(v.fallback_reason)}</div>` : ""}</div>`;
}

async function makeNote() {
  const btn = $("#btnNote"); btn.disabled = true; btn.textContent = "Üretiliyor…";
  try { renderNote(await api("/api/commentary?mode=" + $("#noteMode").value, { method: "POST" })); }
  catch (e) { alert("Not üretilemedi: " + e.message); }
  finally { btn.disabled = false; btn.textContent = "Not üret"; }
}

async function loadRuns() {
  const runs = await api("/api/runs?n=8");
  const cls = { ok: "ok", warning: "warnc", failed: "badc", running: "muted" };
  const icon = { ok: "✓", warning: "⚠", failed: "✗", running: "…" };
  $("#runsTable").innerHTML = `<tr><th>#</th><th>Başlangıç</th><th>Kaynak</th><th>Durum</th><th>Gelen</th><th>Yazılan</th><th>Hata/Uyarı</th><th>Detay</th></tr>` +
    runs.map((r) => {
      const q = r.quality || {};
      const issues = (q.issues || []).slice(0, 8).map((i) => `<div>${i.level === "error" ? "✗" : "⚠"} [${i.check}] ${i.series_key ?? ""} ${esc(i.detail)}</div>`).join("");
      return `<tr><td>${r.id}</td><td>${r.started_at.replace("T", " ").slice(0, 19)}</td><td>${r.source}</td>
        <td class="${cls[r.status]}">${icon[r.status]} ${r.status}</td><td>${r.rows_in}</td><td>${r.rows_upserted}</td>
        <td>${q.errors ?? 0} / ${q.warnings ?? 0}</td>
        <td style="text-align:left">${r.error ? `<span class="badc">${esc(r.error)}</span>` : issues ? `<details><summary>göster</summary>${issues}</details>` : "—"}</td></tr>`;
    }).join("");
}

let currentWeeks = 52;
async function loadAll() {
  const o = await loadOverview();
  await Promise.all([loadHistory(currentWeeks), loadCurve(), loadPassThrough(), loadAnomalies(), loadPricing(), loadScenario(), loadRuns()]);
  const last = await api("/api/commentary/latest");
  if (last && last.as_of === o.snapshot.as_of) renderNote(last);
}

$("#rangeSeg").addEventListener("click", (e) => {
  if (e.target.tagName !== "BUTTON") return;
  document.querySelectorAll("#rangeSeg button").forEach((b) => b.classList.toggle("on", b === e.target));
  currentWeeks = e.target.dataset.w ? +e.target.dataset.w : null;
  loadHistory(currentWeeks);
});
["shock", "horizon"].forEach((id) => $("#" + id).addEventListener("input", () => { clearTimeout(scenTimer); scenTimer = setTimeout(loadScenario, 150); }));
$("#btnSaveBook").addEventListener("click", saveBook);
$("#btnNote").addEventListener("click", makeNote);
$("#btnRefresh").addEventListener("click", async () => {
  const b = $("#btnRefresh"); b.disabled = true; b.textContent = "Güncelleniyor…";
  const src = $("#srcBadge").classList.contains("evds") ? "evds" : "demo";
  try { await api(`/api/ingest?source=${src}`, { method: "POST" }); await loadAll(); }
  catch (e) { alert(e.message); await loadRuns(); }
  finally { b.disabled = false; b.textContent = "Veriyi güncelle"; }
});
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", loadAll);

loadAll().catch((e) => { document.querySelector("#tiles").innerHTML = `<div class="tile badc">Yüklenemedi: ${esc(e.message)}</div>`; });
