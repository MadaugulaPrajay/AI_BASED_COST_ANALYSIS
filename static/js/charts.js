(function () {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["#183b56", "#247ba0", "#2b908f", "#c98200", "#5b5ea6", "#4a7c59", "#9c3828"];

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => node.setAttribute(k, String(attrs[k])));
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatINR(val) {
    const n = Number(val) || 0;
    if (Math.abs(n) >= 10000000) return "₹" + (n / 10000000).toFixed(2) + " Cr";
    if (Math.abs(n) >= 100000) return "₹" + (n / 100000).toFixed(2) + " L";
    return "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 0 });
  }

  function renderHorizontalBar(host, cfg) {
    const items = cfg.items || [];
    if (!items.length) return;
    const maxVal = Math.max(...items.map((x) => Number(x.value) || 0), 1);
    const totalVal = items.reduce((acc, x) => acc + (Number(x.value) || 0), 0) || 1;
    const rowH = 36;
    const w = 600;
    const h = items.length * rowH + 14;
    const labelW = 165;
    const barMaxW = 290;

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart-svg", role: "img", "aria-label": cfg.title || "Bar chart" });
    items.forEach((item, idx) => {
      const y = 8 + idx * rowH;
      const val = Number(item.value) || 0;
      const pct = ((val / totalVal) * 100).toFixed(1);
      const bw = Math.max(4, (val / maxVal) * barMaxW);
      const color = PALETTE[idx % PALETTE.length];

      svg.appendChild(svgEl("text", { x: 4, y: y + 18, class: "chart-lbl" }, (item.label || "").slice(0, 24)));
      svg.appendChild(svgEl("rect", { x: labelW, y: y + 4, width: barMaxW, height: 18, rx: 4, fill: "#edf3f7" }));
      const bar = svgEl("rect", { x: labelW, y: y + 4, width: bw.toFixed(1), height: 18, rx: 4, fill: color });
      bar.appendChild(svgEl("title", {}, `${item.label}: ₹${val.toLocaleString("en-IN")} (${pct}%)`));
      svg.appendChild(bar);
      svg.appendChild(svgEl("text", { x: labelW + barMaxW + 10, y: y + 18, class: "chart-val" }, `${formatINR(val)} (${pct}%)`));
    });
    host.appendChild(svg);
  }

  function renderGroupedBar(host, cfg) {
    const categories = cfg.categories || [];
    const series = cfg.series || [];
    if (!categories.length || !series.length) return;

    const w = 620;
    const h = 240;
    const pad = { top: 24, right: 20, bottom: 48, left: 76 };
    const plotW = w - pad.left - pad.right;
    const plotH = h - pad.top - pad.bottom;

    let maxVal = 1;
    series.forEach((s) => s.values.forEach((v) => { maxVal = Math.max(maxVal, Number(v) || 0); }));

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart-svg", role: "img", "aria-label": cfg.title || "Comparison chart" });

    for (let t = 0; t <= 4; t++) {
      const frac = t / 4;
      const y = pad.top + plotH * (1 - frac);
      svg.appendChild(svgEl("line", { x1: pad.left, y1: y, x2: w - pad.right, y2: y, stroke: "#e4edf2" }));
      svg.appendChild(svgEl("text", { x: pad.left - 8, y: y + 4, "text-anchor": "end", class: "chart-axis" }, formatINR(maxVal * frac)));
    }

    const groupW = plotW / categories.length;
    const barW = Math.min(34, (groupW * 0.68) / series.length);

    categories.forEach((cat, ci) => {
      const groupCenter = pad.left + groupW * (ci + 0.5);
      const startX = groupCenter - (series.length * barW) / 2;
      series.forEach((s, si) => {
        const val = Number(s.values[ci]) || 0;
        const bh = Math.max(2, (val / maxVal) * plotH);
        const bx = startX + si * barW + 1;
        const by = pad.top + plotH - bh;
        const rect = svgEl("rect", {
          x: bx.toFixed(1),
          y: by.toFixed(1),
          width: Math.max(4, barW - 2).toFixed(1),
          height: bh.toFixed(1),
          rx: 3,
          fill: s.color || PALETTE[si % PALETTE.length],
        });
        rect.appendChild(svgEl("title", {}, `${cat} · ${s.name}: ₹${val.toLocaleString("en-IN")}`));
        svg.appendChild(rect);
      });
      svg.appendChild(svgEl("text", { x: groupCenter, y: h - 22, "text-anchor": "middle", class: "chart-lbl" }, cat));
    });

    host.appendChild(svg);
    const legend = document.createElement("div");
    legend.className = "chart-legend";
    series.forEach((s, si) => {
      const item = document.createElement("span");
      item.className = "chart-legend-item";
      const sw = document.createElement("i");
      sw.style.background = s.color || PALETTE[si % PALETTE.length];
      item.appendChild(sw);
      item.appendChild(document.createTextNode(s.name));
      legend.appendChild(item);
    });
    host.appendChild(legend);
  }

  function renderSensitivityLine(host, cfg) {
    const xLabels = cfg.x_labels || [];
    const series = cfg.series || [];
    if (!xLabels.length || !series.length) return;

    const w = 640;
    const h = 240;
    const pad = { top: 20, right: 26, bottom: 40, left: 78 };
    const plotW = w - pad.left - pad.right;
    const plotH = h - pad.top - pad.bottom;

    let minVal = Infinity;
    let maxVal = -Infinity;
    series.forEach((s) => s.values.forEach((v) => {
      const num = Number(v) || 0;
      minVal = Math.min(minVal, num);
      maxVal = Math.max(maxVal, num);
    }));
    const margin = Math.max(1000, (maxVal - minVal) * 0.15);
    minVal = Math.max(0, minVal - margin);
    maxVal = maxVal + margin;
    const span = Math.max(1, maxVal - minVal);

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart-svg", role: "img", "aria-label": cfg.title || "Sensitivity chart" });

    for (let t = 0; t <= 4; t++) {
      const frac = t / 4;
      const y = pad.top + plotH * (1 - frac);
      svg.appendChild(svgEl("line", { x1: pad.left, y1: y, x2: w - pad.right, y2: y, stroke: "#e4edf2" }));
      svg.appendChild(svgEl("text", { x: pad.left - 8, y: y + 4, "text-anchor": "end", class: "chart-axis" }, formatINR(minVal + span * frac)));
    }

    const xStep = xLabels.length > 1 ? plotW / (xLabels.length - 1) : plotW;
    xLabels.forEach((lbl, xi) => {
      const x = pad.left + xi * xStep;
      svg.appendChild(svgEl("text", { x, y: h - 14, "text-anchor": "middle", class: "chart-axis" }, lbl));
    });

    series.forEach((s, si) => {
      const color = s.color || PALETTE[si % PALETTE.length];
      const pts = s.values.map((v, xi) => {
        const x = pad.left + xi * xStep;
        const y = pad.top + plotH * (1 - ((Number(v) || 0) - minVal) / span);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      });
      svg.appendChild(svgEl("polyline", { fill: "none", stroke: color, "stroke-width": 2.5, points: pts.join(" ") }));
      s.values.forEach((v, xi) => {
        const x = pad.left + xi * xStep;
        const y = pad.top + plotH * (1 - ((Number(v) || 0) - minVal) / span);
        const dot = svgEl("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: 4, fill: color });
        dot.appendChild(svgEl("title", {}, `${s.name} (${xLabels[xi]}): ₹${(Number(v) || 0).toLocaleString("en-IN")}`));
        svg.appendChild(dot);
      });
    });

    host.appendChild(svg);
    const legend = document.createElement("div");
    legend.className = "chart-legend";
    series.forEach((s, si) => {
      const item = document.createElement("span");
      item.className = "chart-legend-item";
      const sw = document.createElement("i");
      sw.style.background = s.color || PALETTE[si % PALETTE.length];
      item.appendChild(sw);
      item.appendChild(document.createTextNode(s.name));
      legend.appendChild(item);
    });
    host.appendChild(legend);
  }

  function renderGanttChart(host, cfg) {
    const tasks = cfg.tasks || [];
    const totalDays = Math.max(Number(cfg.total_days) || 1, 1);
    if (!tasks.length) return;

    const w = 680;
    const rowH = 40;
    const pad = { top: 22, right: 115, bottom: 28, left: 220 };
    const h = pad.top + tasks.length * rowH + pad.bottom;
    const plotW = w - pad.left - pad.right;

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart-svg", role: "img", "aria-label": cfg.title || "Schedule Gantt" });

    for (let t = 0; t <= 4; t++) {
      const frac = t / 4;
      const x = pad.left + plotW * frac;
      const dayVal = Math.max(1, Math.round(totalDays * frac));
      svg.appendChild(svgEl("line", { x1: x, y1: pad.top - 4, x2: x, y2: h - pad.bottom, stroke: "#e4edf2" }));
      svg.appendChild(svgEl("text", { x, y: h - 10, "text-anchor": "middle", class: "chart-axis" }, t === 0 ? "Day 1" : `Day ${dayVal}`));
    }

    tasks.forEach((task, idx) => {
      const y = pad.top + idx * rowH;
      const startDay = Math.max(1, Number(task.start_day) || 1);
      const dur = Math.max(1, Number(task.duration_days) || 1);
      const xStart = pad.left + ((startDay - 1) / totalDays) * plotW;
      const bw = Math.max(8, (dur / totalDays) * plotW);
      const color = task.color || PALETTE[idx % PALETTE.length];

      svg.appendChild(svgEl("text", { x: 4, y: y + 21, class: "chart-lbl" }, (task.label || "").slice(0, 32)));
      svg.appendChild(svgEl("rect", { x: pad.left, y: y + 7, width: plotW, height: 20, rx: 4, fill: "#edf3f7" }));
      const bar = svgEl("rect", { x: xStart.toFixed(1), y: y + 7, width: bw.toFixed(1), height: 20, rx: 4, fill: color });
      bar.appendChild(
        svgEl(
          "title",
          {},
          `${task.label}: Day ${startDay}–${startDay + dur - 1} (${dur} days) · ${formatINR(task.cost)}`
        )
      );
      svg.appendChild(bar);
      svg.appendChild(
        svgEl(
          "text",
          { x: pad.left + plotW + 8, y: y + 21, class: "chart-val" },
          `${dur}d · ${formatINR(task.cost)}`
        )
      );
    });

    host.appendChild(svg);
  }

  function renderCashflowLine(host, cfg) {
    const xLabels = cfg.x_labels || [];
    const values = cfg.values || [];
    const weekly = cfg.weekly_values || [];
    if (!xLabels.length || !values.length) return;

    const w = 640;
    const h = 230;
    const pad = { top: 20, right: 26, bottom: 40, left: 78 };
    const plotW = w - pad.left - pad.right;
    const plotH = h - pad.top - pad.bottom;

    const maxVal = Math.max(...values.map((v) => Number(v) || 0), 1);
    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart-svg", role: "img", "aria-label": cfg.title || "Cumulative Cash Flow" });

    for (let t = 0; t <= 4; t++) {
      const frac = t / 4;
      const y = pad.top + plotH * (1 - frac);
      svg.appendChild(svgEl("line", { x1: pad.left, y1: y, x2: w - pad.right, y2: y, stroke: "#e4edf2" }));
      svg.appendChild(svgEl("text", { x: pad.left - 8, y: y + 4, "text-anchor": "end", class: "chart-axis" }, formatINR(maxVal * frac)));
    }

    const xStep = xLabels.length > 1 ? plotW / (xLabels.length - 1) : plotW;
    const labelEvery = Math.max(1, Math.ceil(xLabels.length / 10));
    const pts = [];
    values.forEach((v, xi) => {
      const x = pad.left + (xLabels.length > 1 ? xi * xStep : plotW / 2);
      const y = pad.top + plotH * (1 - (Number(v) || 0) / maxVal);
      pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
      if (xi % labelEvery === 0 || xi === xLabels.length - 1) {
        svg.appendChild(svgEl("text", { x, y: h - 14, "text-anchor": "middle", class: "chart-axis" }, xLabels[xi]));
      }
    });

    svg.appendChild(svgEl("polyline", { fill: "none", stroke: "#247ba0", "stroke-width": 2.8, points: pts.join(" ") }));
    values.forEach((v, xi) => {
      const x = pad.left + (xLabels.length > 1 ? xi * xStep : plotW / 2);
      const y = pad.top + plotH * (1 - (Number(v) || 0) / maxVal);
      const dot = svgEl("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: 3.8, fill: "#183b56" });
      const wk = Number(weekly[xi] || 0);
      dot.appendChild(svgEl("title", {}, `${xLabels[xi]}: Cumulative ${formatINR(v)} (+${formatINR(wk)}/wk)`));
      svg.appendChild(dot);
    });

    host.appendChild(svg);
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-chart]").forEach((host) => {
      let cfg;
      try {
        cfg = JSON.parse(host.getAttribute("data-chart") || "{}");
      } catch (_err) {
        return;
      }
      if (cfg.type === "hbar") renderHorizontalBar(host, cfg);
      else if (cfg.type === "grouped_bar") renderGroupedBar(host, cfg);
      else if (cfg.type === "line_sensitivity") renderSensitivityLine(host, cfg);
      else if (cfg.type === "gantt") renderGanttChart(host, cfg);
      else if (cfg.type === "line_cashflow") renderCashflowLine(host, cfg);
    });
  });
})();
