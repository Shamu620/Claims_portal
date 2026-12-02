/* Dashboard + Reports behaviour: sortable tables, Chart.js charts (loaded only
 * when a page has charts), PNG download, drawer links. No inline scripts. */
(function () {
  "use strict";
  var doc = document;
  function $(s, c) { return (c || doc).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); }
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  var charts = [];

  /* ---- "Needs attention" rows open the claim drawer (link fallback without JS) ---- */
  doc.addEventListener("click", function (e) {
    var link = e.target.closest("[data-open-claim]");
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
    if (window.portal && window.portal.openClaim) { e.preventDefault(); window.portal.openClaim(link.dataset.openClaim); }
  });

  /* ---- Client-side table sort ---- */
  doc.addEventListener("click", function (e) {
    var btn = e.target.closest("table[data-sortable] .sort-btn");
    if (!btn) return;
    var table = btn.closest("table");
    var th = btn.closest("th");
    var col = parseInt(btn.dataset.col, 10);
    var numeric = btn.dataset.sort === "num";
    var dir = th.getAttribute("aria-sort") === "descending" ? "ascending" : "descending";
    if (!th.hasAttribute("aria-sort") && !numeric) dir = "ascending";
    $$("thead th", table).forEach(function (h) { h.removeAttribute("aria-sort"); });
    th.setAttribute("aria-sort", dir);
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows).filter(function (r) { return r.cells.length > 1; });
    rows.sort(function (a, b) {
      var x = a.cells[col].dataset.v || a.cells[col].textContent.trim();
      var y = b.cells[col].dataset.v || b.cells[col].textContent.trim();
      var cmp = numeric ? parseFloat(x) - parseFloat(y) : x.localeCompare(y);
      return dir === "ascending" ? cmp : -cmp;
    });
    rows.forEach(function (r) { body.appendChild(r); });
  });

  /* ---- Charts ---- */
  function token(name) { return getComputedStyle(doc.documentElement).getPropertyValue(name).trim(); }
  function palette() {
    return [1, 2, 3, 4, 5, 6, 7, 8].map(function (i) { return token("--chart-" + i); });
  }
  function loadChartJs(src) {
    if (window.Chart) return Promise.resolve();
    if (loadChartJs.p) return loadChartJs.p;
    loadChartJs.p = new Promise(function (resolve, reject) {
      var s = doc.createElement("script");
      s.src = src; s.defer = true; s.onload = resolve; s.onerror = reject;
      doc.head.appendChild(s);
    });
    return loadChartJs.p;
  }

  function baseOptions(unit) {
    var text = token("--text-muted"), grid = token("--chart-grid");
    return {
      responsive: true, maintainAspectRatio: false,
      animation: reduceMotion.matches ? false : { duration: 400 },
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: text, boxWidth: 12, usePointStyle: true } },
        tooltip: { callbacks: { label: function (ctx) {
          var v = ctx.parsed.y;
          return " " + ctx.dataset.label + ": " + (v === null || v === undefined ? "no data" : v.toLocaleString() + (unit || ""));
        } } },
      },
      scales: {
        x: { ticks: { color: text }, grid: { display: false } },
        y: { beginAtZero: true, ticks: { color: text }, grid: { color: grid } },
      },
    };
  }

  function make(id, config) {
    var canvas = doc.getElementById(id);
    if (!canvas) return;
    charts.push(new window.Chart(canvas, config));
  }

  function renderTrends() {
    var box = $("#trends");
    var data = window.portal && window.portal.readJson ? window.portal.readJson("trends-data") : null;
    if (!box || !data) return;
    loadChartJs(box.dataset.chartSrc).then(function () {
      destroyCharts();
      var c = palette();
      var line = function (label, values, color) {
        return { label: label, data: values, borderColor: color, backgroundColor: color, cubicInterpolationMode: "monotone", spanGaps: true,
          pointRadius: 3, pointHoverRadius: 5, borderWidth: 2 };
      };
      make("chart-lodged-closed", { type: "bar", options: baseOptions(""), data: { labels: data.labels, datasets: [
        { label: "Lodged", data: data.lodged, backgroundColor: c[0], borderRadius: 4 },
        { label: "Closed", data: data.closed, backgroundColor: c[1], borderRadius: 4 },
      ] } });
      var pct = baseOptions("%");
      pct.scales.y.suggestedMax = 100;
      make("chart-settlement", { type: "line", options: pct, data: { labels: data.labels,
        datasets: [line("Settlement ratio", data.settlement_ratio, c[2])] } });
      make("chart-tat", { type: "line", options: baseOptions(" days"), data: { labels: data.labels,
        datasets: [line("Avg. DV turnaround", data.avg_tat_dv, c[4])] } });
      var pct2 = baseOptions("%");
      pct2.scales.y.suggestedMax = 100;
      make("chart-per-uw", { type: "line", options: pct2, data: { labels: data.labels,
        datasets: data.per_underwriter.map(function (s, i) { return line(s.name, s.data, c[i % c.length]); }) } });
    }).catch(function () {
      if (window.portal && window.portal.toast) window.portal.toast({ type: "error", message: "The charts could not be loaded. The data downloads still work." });
    });
  }

  function destroyCharts() {
    charts.forEach(function (ch) { ch.destroy(); });
    charts = [];
  }

  /* ---- Download a chart as PNG (white background, so it prints well) ---- */
  doc.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-chart-png]");
    if (!btn) return;
    var canvas = doc.getElementById(btn.dataset.chartPng);
    var chart = canvas && window.Chart ? window.Chart.getChart(canvas) : null;
    if (!chart) {
      if (window.portal && window.portal.toast) window.portal.toast({ type: "warning", message: "The chart is still loading. Please try again in a moment." });
      return;
    }
    // Finish any running animation and draw the final frame before copying it.
    chart.stop();
    chart.update("none");
    var out = doc.createElement("canvas");
    out.width = canvas.width; out.height = canvas.height;
    var ctx = out.getContext("2d");
    ctx.fillStyle = token("--surface") || "white";
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(canvas, 0, 0);
    var a = doc.createElement("a");
    a.href = out.toDataURL("image/png");
    a.download = btn.dataset.chartPng.replace(/^chart-/, "") + ".png";
    doc.body.appendChild(a); a.click(); a.remove();
  });

  doc.addEventListener("htmx:beforeSwap", function (e) {
    if (e.detail.target && e.detail.target.id === "main") destroyCharts();
  });
  doc.addEventListener("htmx:afterSettle", function () { if ($("#trends") && !charts.length) renderTrends(); });
  if (doc.readyState !== "loading") renderTrends(); else doc.addEventListener("DOMContentLoaded", renderTrends);
})();
