/* Bộ component của thẻ widget (Spec 068 §8.0): script do platform viết, chạy trong khung sandbox của MỌI thẻ (HtmlCard nhúng
   sau nội dung thẻ và sau cầu nối). Phần tử <k-stats>/<k-stat>, <k-bars>, <k-breakdown>, <k-trend>/<k-series>,
   <k-table>/<k-col>, <k-section>, <k-cols> là HTML thường (thẻ có dấu gạch ngang); script đọc thuộc tính của chúng một lần rồi
   vẽ lại phần tử mỗi khi có số liệu mới (caiCard.onData) — không dựng lại khung của thẻ nên state và tab đang mở giữ nguyên.
   Chỉ dựng DOM bằng API DOM và textContent (số liệu không bao giờ thành HTML); không gọi tool hay API nào: số đến từ
   caiCard.data mà platform đã lấy theo quyền của người xem. `bind` là đường dẫn trong caiCard.data (a.b.0.c); `label`, `value`, `key` của dòng là đường dẫn trong dòng đó (vd moc.so_xe).
   Tham chiếu hình ảnh: mockup Widget Card Kit đã duyệt (Project Lead, 14/10/2026). */
(function (win, doc) {
  "use strict";
  var SVGNS = "http://www.w3.org/2000/svg";
  var LANG = String((doc.documentElement && doc.documentElement.lang) || "vi").slice(0, 2) === "en" ? "en" : "vi";
  var T = LANG === "en"
    ? { vs: "vs", prev: "previous", pts: " pts", none: "No data yet", trend: "Trend" }
    : { vs: "so với", prev: "trước", pts: " điểm %", none: "Chưa có số liệu", trend: "Xu hướng" };
  var SERIES = ["var(--fg)", "var(--c2)", "var(--c3)", "var(--c4)"];
  var RAMP = [88, 62, 40, 22, 12, 6];
  var TONES = { good: 1, warn: 1, bad: 1 };
  var NF = {};

  // ---------- giá trị ----------
  function fmt(v, d) {
    if (typeof v !== "number" || !isFinite(v)) return "—";
    d = d || 0;
    if (!NF[d]) NF[d] = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: d, maximumFractionDigits: d });
    return NF[d].format(v);
  }
  function toNum(v) {
    if (typeof v === "number") return isFinite(v) ? v : null;
    if (typeof v === "string" && v.trim() !== "" && isFinite(Number(v))) return Number(v);
    return null;
  }
  function own(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function get(o, path) {
    if (path == null || path === "") return undefined;
    var cur = o, parts = String(path).split(".");
    for (var i = 0; i < parts.length; i++) {
      if (cur === null || typeof cur !== "object" || !own(cur, parts[i])) return undefined;
      cur = cur[parts[i]];
    }
    return cur;
  }
  // `of`, `compare`, `max`: đường dẫn trong số liệu, không có thì nhận số gõ tay.
  function res(spec, data) {
    if (spec == null || spec === "") return undefined;
    var v = get(data, spec);
    if (v !== undefined) return v;
    var n = toNum(spec);
    return n === null ? undefined : n;
  }
  function text(v) { return v == null || typeof v === "object" ? "—" : String(v); }
  // Mẫu "{đường.dẫn}" hoặc "{đường.dẫn:số chữ số thập phân}" theo phạm vi (số liệu của thẻ, hoặc dòng của danh sách).
  function tpl(s, scope) {
    return String(s).replace(/\{([^{}:]+)(?::(\d))?\}/g, function (_, p, d) {
      var v = get(scope, p.trim());
      return typeof v === "number" ? fmt(v, d ? Number(d) : 0) : text(v);
    });
  }
  function int(v, dflt) {
    var n = parseInt(v, 10);
    return isFinite(n) && n >= 0 && n <= 6 ? n : dflt;
  }
  function isObj(x) { return x !== null && typeof x === "object"; }

  // ---------- DOM ----------
  function put(el, attrs, kids, svg) {
    for (var k in attrs) {
      var v = attrs[k];
      if (v == null) continue;
      if (k === "text") el.textContent = v;
      else if (k === "class" && !svg) el.className = v;
      else el.setAttribute(k, String(v));
    }
    for (var i = 0; i < kids.length; i++) {
      var c = kids[i];
      if (c == null) continue;
      el.appendChild(typeof c === "string" ? doc.createTextNode(c) : c);
    }
    return el;
  }
  function h(tag, attrs) { return put(doc.createElement(tag), attrs || {}, Array.prototype.slice.call(arguments, 2), false); }
  function s(tag, attrs, label) {
    var el = put(doc.createElementNS(SVGNS, tag), attrs || {}, [], true);
    if (label != null) el.textContent = label;
    return el;
  }
  function A(el, name) { var v = el.getAttribute(name); return v === null ? undefined : v; }
  function kids(el, tag) { return Array.prototype.filter.call(el.children, function (c) { return c.localName === tag; }); }
  function empty(el) { el.appendChild(h("div", { class: "kc-empty", text: T.none })); }
  function list(data, path) { var v = get(data, path); return Array.isArray(v) ? v.filter(isObj) : []; }

  // ---------- k-stats ----------
  function parseStats(el) {
    return kids(el, "k-stat").slice(0, 6).map(function (c) {
      return { label: A(c, "label"), bind: A(c, "bind"), value: A(c, "value"), unit: A(c, "unit"), decimals: int(A(c, "decimals"), 0),
        of: A(c, "of"), compare: A(c, "compare"), compareLabel: A(c, "compare-label"), better: A(c, "better"), sub: A(c, "sub") };
    });
  }
  function drawStats(el, cfg, data, idx) {
    cfg.forEach(function (it, i) {
      var raw = it.bind !== undefined ? get(data, it.bind) : it.value;
      var v = toNum(raw), d = it.decimals;
      var of = toNum(res(it.of, data));
      var small = (of !== null ? "/" + fmt(of) + (it.unit ? " " : "") : "") + (it.unit || "");
      var value = h("div", { class: "kc-value", "data-k": idx + ".v" + i }, v !== null ? fmt(v, d) : text(raw),
        small ? h("small", { text: small }) : null);
      var c = toNum(res(it.compare, data)), delta = null;
      if (c !== null && v !== null) {
        var p = Math.pow(10, d), diff = Math.round((v - c) * p) / p;
        // Màu theo nghĩa: chỉ khi thẻ khai better; không khai thì chỉ báo chênh lệch, không tô tốt/xấu.
        var tone = diff === 0 || (it.better !== "up" && it.better !== "down") ? "flat"
          : ((diff > 0) === (it.better === "up") ? "good" : "bad");
        var unit = it.unit === "%" ? T.pts : (it.unit ? " " + it.unit : "");
        delta = h("div", { class: "kc-delta" },
          h("b", { class: tone, "data-k": idx + ".d" + i, text: (diff === 0 ? "=" : diff > 0 ? "▲" : "▼") + " " + fmt(Math.abs(diff), d) + unit }),
          h("span", { text: T.vs + " " + (it.compareLabel || T.prev) }));
      }
      var sub = it.sub ? h("div", { class: "kc-sub", "data-k": idx + ".u" + i, text: tpl(it.sub, data) }) : null;
      el.appendChild(h("div", { class: "kc-stat" }, h("div", { class: "kc-label", text: it.label || "" }), value, delta, sub));
    });
  }

  // ---------- k-bars ----------
  function parseBars(el) {
    return { bind: A(el, "bind"), label: A(el, "label") || "label", value: A(el, "value") || "value", unit: A(el, "unit"),
      decimals: int(A(el, "decimals"), 0), max: A(el, "max"), flag: A(el, "flag"), sub: A(el, "sub") };
  }
  function drawBars(el, cfg, data, idx) {
    var rows = list(data, cfg.bind).map(function (it) { return { it: it, v: toNum(get(it, cfg.value)) }; })
      .filter(function (r) { return r.v !== null; }).sort(function (a, b) { return b.v - a.v; }).slice(0, 8);
    if (!rows.length) return empty(el);
    var max = toNum(res(cfg.max, data));
    if (!(max > 0)) max = Math.max.apply(null, rows.map(function (r) { return r.v; }));
    if (!(max > 0)) max = 1;
    var flagged = cfg.flag === "min" ? rows[rows.length - 1] : cfg.flag === "max" ? rows[0] : null;
    var suffix = cfg.unit === "%" ? "%" : (cfg.unit ? " " + cfg.unit : "");
    rows.forEach(function (r) {
      var label = text(get(r.it, cfg.label));
      el.appendChild(h("div", { class: "kc-bar" + (r === flagged ? " flag" : "") },
        h("span", { class: "lab", text: label }),
        h("span", { class: "trk" }, h("i", { style: "--v:" + Math.max(2, Math.min(100, 100 * r.v / max)).toFixed(1) + "%" })),
        h("span", { class: "num" }, h("b", { "data-k": idx + ".b" + label, text: fmt(r.v, cfg.decimals) + suffix }),
          cfg.sub ? h("small", { text: tpl(cfg.sub, r.it) }) : null)));
    });
  }

  // ---------- k-breakdown ----------
  function parseBreakdown(el) {
    return { bind: A(el, "bind"), label: A(el, "label") || "label", value: A(el, "value") || "value", unit: A(el, "unit") };
  }
  function drawBreakdown(el, cfg, data, idx) {
    var rows = list(data, cfg.bind).map(function (it) { return { it: it, v: toNum(get(it, cfg.value)) }; })
      .filter(function (r) { return r.v !== null && r.v >= 0; }).sort(function (a, b) { return b.v - a.v; }).slice(0, 6);
    if (!rows.length) return empty(el);
    var total = rows.reduce(function (a, r) { return a + r.v; }, 0) || 1;
    var stack = h("div", { class: "kc-stack", role: "img",
      "aria-label": rows.map(function (r) { return text(get(r.it, cfg.label)) + " " + r.v; }).join(", ") });
    var ul = h("ul", { class: "kc-break" });
    rows.forEach(function (r, i) {
      var color = "color-mix(in oklch, var(--fg) " + RAMP[i] + "%, transparent)";
      stack.appendChild(h("i", { style: "flex:" + r.v + " 0 0;background:" + color }));
      ul.appendChild(h("li", {}, h("span", { class: "sw", style: "background:" + color }), h("span", { class: "lab", text: text(get(r.it, cfg.label)) }),
        h("b", { "data-k": idx + ".r" + i, text: fmt(r.v) + (cfg.unit ? " " + cfg.unit : "") }),
        h("span", { class: "pct", text: fmt(100 * r.v / total) + "%" })));
    });
    el.appendChild(stack);
    el.appendChild(ul);
  }

  // ---------- k-trend ----------
  function parseTrend(el) {
    var label = A(el, "title");
    el.removeAttribute("title");
    return { labels: A(el, "labels"), unit: A(el, "unit"), decimals: int(A(el, "decimals"), 0), height: Math.min(600, Math.max(120, parseInt(A(el, "height"), 10) || 220)),
      step: toNum(A(el, "step")), title: label,
      series: kids(el, "k-series").slice(0, 4).map(function (c) { return { name: A(c, "name"), nameBind: A(c, "name-bind"), bind: A(c, "bind") }; }) };
  }
  function niceStep(lo, hi) {
    var raw = ((hi - lo) || 1) / 4, p = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), f = raw / p;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
  }
  function drawTrend(el, cfg, data) {
    var series = [];
    cfg.series.forEach(function (c) {
      var values = get(data, c.bind);
      if (!Array.isArray(values)) return;
      var name = c.nameBind ? text(get(data, c.nameBind)) : (c.name || "");
      series.push({ name: name, values: values.map(toNum), slot: series.length });
    });
    var longest = series.reduce(function (m, x) { return Math.max(m, x.values.length); }, 0);
    var all = [];
    series.forEach(function (x) { x.values.forEach(function (v) { if (v !== null) all.push(v); }); });
    if (!all.length) return empty(el);
    var rawLabels = get(data, cfg.labels);
    var labels = [];
    for (var i = 0; i < longest; i++) labels.push(Array.isArray(rawLabels) && rawLabels[i] != null ? text(rawLabels[i]) : String(i + 1));
    var wrap = h("div", { class: "kc-trend" });
    var W = Math.max(240, Math.round(el.clientWidth || 340)), H = cfg.height;
    var L = 30, R = 46, T0 = 8, B = 22;
    var min = Math.min.apply(null, all), max = Math.max.apply(null, all);
    var step = cfg.step > 0 ? cfg.step : niceStep(min, max);
    var lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
    if (hi === lo) hi = lo + step;
    var axisDec = step < 1 ? 1 : 0;
    var X = function (n) { return L + (W - L - R) * (labels.length === 1 ? 0.5 : n / (labels.length - 1)); };
    var Y = function (v) { return T0 + (H - T0 - B) * (1 - (v - lo) / (hi - lo)); };
    var svg = s("svg", { viewBox: "0 0 " + W + " " + H, height: H, role: "img", "aria-label": cfg.title || T.trend });
    for (var t = lo; t <= hi + 1e-9; t += step) {
      svg.appendChild(s("line", { "class": "gridl", x1: L, x2: W - R, y1: Y(t), y2: Y(t) }));
      svg.appendChild(s("text", { "class": "axis", x: L - 6, y: Y(t) + 3.5, "text-anchor": "end" }, fmt(t, axisDec)));
    }
    // Nhãn trục x thưa dần khi khung hẹp (~56px mỗi nhãn) để không chồng lên nhau; nhãn đầu và nhãn cuối luôn hiện.
    var every = Math.ceil(labels.length / Math.max(2, Math.floor((W - L - R) / 56)));
    labels.forEach(function (lab, n) {
      var lastLabel = n === labels.length - 1;
      if (!lastLabel && (n % every !== 0 || labels.length - 1 - n < every)) return;
      svg.appendChild(s("text", { "class": "axis", x: X(n), y: H - 6, "text-anchor": n === 0 ? "start" : n === labels.length - 1 ? "end" : "middle" }, lab));
    });
    series.slice().reverse().forEach(function (x) {
      var d = "";
      x.values.forEach(function (v, n) { if (v === null) return; d += (d ? "L" : "M") + X(n).toFixed(1) + " " + Y(v).toFixed(1); });
      if (!d) return;
      if (x.slot === 0) {
        var first = x.values.findIndex(function (v) { return v !== null; });
        var lastIdx = x.values.length - 1 - x.values.slice().reverse().findIndex(function (v) { return v !== null; });
        svg.appendChild(s("path", { d: d + "L" + X(lastIdx).toFixed(1) + " " + (H - B) + "L" + X(first).toFixed(1) + " " + (H - B) + "Z",
          fill: "color-mix(in oklch, var(--fg) 6%, transparent)", stroke: "none" }));
      }
      svg.appendChild(s("path", { d: d, fill: "none", stroke: SERIES[x.slot], "stroke-width": x.slot === 0 ? 2.5 : 1.75,
        "stroke-linejoin": "round", "stroke-linecap": "round", opacity: x.slot === 0 ? 1 : 0.85 }));
    });
    var main = series[0].values, li = -1;
    for (var m = main.length - 1; m >= 0; m--) { if (main[m] !== null) { li = m; break; } }
    var suffix = cfg.unit === "%" ? "%" : "";
    if (li >= 0) {
      svg.appendChild(s("circle", { cx: X(li), cy: Y(main[li]), r: 3.5, fill: "var(--fg)", stroke: "var(--card)", "stroke-width": 2 }));
      svg.appendChild(s("text", { "class": "end", x: X(li) + 7, y: Y(main[li]) + 4 }, fmt(main[li], cfg.decimals) + suffix));
    }
    var hair = s("line", { "class": "hair", y1: T0, y2: H - B, x1: -10, x2: -10 });
    svg.appendChild(hair);
    var hit = s("rect", { x: L, y: T0, width: W - L - R, height: H - T0 - B, fill: "transparent" });
    svg.appendChild(hit);
    var tip = h("div", { class: "kc-tip", hidden: "" });
    function point(e) {
      var r = svg.getBoundingClientRect(), x = (e.clientX - r.left) * W / (r.width || W);
      var n = Math.max(0, Math.min(labels.length - 1, Math.round((x - L) / ((W - L - R) / Math.max(1, labels.length - 1)))));
      hair.setAttribute("x1", X(n)); hair.setAttribute("x2", X(n));
      tip.textContent = "";
      tip.appendChild(h("div", { class: "d", text: labels[n] }));
      series.forEach(function (x2) {
        tip.appendChild(h("div", {}, h("span", { style: "color:" + SERIES[x2.slot], text: "● " + x2.name }), h("b", { text: fmt(x2.values[n], cfg.decimals) })));
      });
      tip.hidden = false;
      tip.style.left = Math.min(Math.max(0, r.width - 150), Math.max(0, X(n) * r.width / W + 10)) + "px";
      tip.style.top = "4px";
    }
    function leave() { tip.hidden = true; hair.setAttribute("x1", -10); hair.setAttribute("x2", -10); }
    hit.addEventListener("mousemove", point);
    hit.addEventListener("mouseleave", leave);
    wrap.appendChild(svg);
    wrap.appendChild(tip);
    var legend = h("div", { class: "kc-legend" });
    series.forEach(function (x) {
      legend.appendChild(h("span", {}, h("i", { style: "background:" + SERIES[x.slot] }), x.name + " ",
        h("b", { "data-k": "t" + x.slot, text: fmt(x.values[x.values.length - 1], cfg.decimals) + suffix })));
    });
    wrap.appendChild(legend);
    el.appendChild(wrap);
  }

  // ---------- k-table ----------
  function parseChips(raw) {
    var map = {};
    String(raw || "").split(",").forEach(function (pair) {
      var cut = pair.lastIndexOf(":");
      if (cut > 0 && own(TONES, pair.slice(cut + 1).trim())) map[pair.slice(0, cut).trim()] = pair.slice(cut + 1).trim();
    });
    return map;
  }
  // `names="mã:Tên,true:Nghẽn"`: tên hiện thay cho mã/giá trị thô của ô (chip và cột chữ); màu chip vẫn theo giá trị thô.
  function parseNames(raw) {
    var map = {};
    String(raw || "").split(",").forEach(function (pair) {
      var cut = pair.indexOf(":");
      if (cut > 0) map[pair.slice(0, cut).trim()] = pair.slice(cut + 1).trim();
    });
    return map;
  }
  function named(c, v) { return c.names && v != null && own(c.names, String(v)) ? c.names[String(v)] : null; }
  function parseTable(el) {
    return { bind: A(el, "bind"), cols: kids(el, "k-col").slice(0, 5).map(function (c) {
      return { key: A(c, "key") || "", label: A(c, "label") || "", num: c.hasAttribute("num"), unit: A(c, "unit"), decimals: int(A(c, "decimals"), 0),
        text: A(c, "text"), chips: c.hasAttribute("chips") ? parseChips(A(c, "chips")) : null,
        names: c.hasAttribute("names") ? parseNames(A(c, "names")) : null };
    }) };
  }
  function drawTable(el, cfg, data, idx) {
    var rows = list(data, cfg.bind).slice(0, 6);
    if (!rows.length) return empty(el);
    var head = h("tr");
    cfg.cols.forEach(function (c) { head.appendChild(h("th", { class: c.num ? "n" : "", text: c.label })); });
    var body = h("tbody");
    rows.forEach(function (r, ri) {
      var tr = h("tr");
      cfg.cols.forEach(function (c, ci) {
        var v = get(r, c.key), key = idx + ".c" + ri + "." + ci;
        if (c.chips) {
          var tone = own(c.chips, String(v)) ? c.chips[String(v)] : "";
          tr.appendChild(h("td", {}, h("span", { class: "kc-chip" + (tone ? " " + tone : ""), "data-k": key, text: named(c, v) || text(v) })));
        } else if (c.num) {
          var n = toNum(v);
          tr.appendChild(h("td", { class: "n" }, h("span", { class: "v", "data-k": key,
            text: fmt(n, c.decimals) + (n !== null && c.unit ? (c.unit === "%" ? "%" : " " + c.unit) : "") })));
        } else if (c.text) {
          tr.appendChild(h("td", {}, h("span", { class: "v", "data-k": key, text: tpl(c.text, r) })));
        } else {
          tr.appendChild(h("td", { text: named(c, v) || (typeof v === "number" ? fmt(v, c.decimals) : text(v)) }));
        }
      });
      body.appendChild(tr);
    });
    el.appendChild(h("div", { class: "kc-tablewrap" }, h("table", { class: "kc-table" }, h("thead", {}, head), body)));
  }

  // ---------- vẽ ----------
  var KINDS = {
    "k-stats": { parse: parseStats, draw: drawStats }, "k-bars": { parse: parseBars, draw: drawBars },
    "k-breakdown": { parse: parseBreakdown, draw: drawBreakdown }, "k-trend": { parse: parseTrend, draw: drawTrend },
    "k-table": { parse: parseTable, draw: drawTable },
  };
  var store = new WeakMap();
  var counter = 0;
  var latest = {};

  function snapshot(el) {
    var out = {};
    Array.prototype.forEach.call(el.querySelectorAll("[data-k]"), function (n) { out[n.getAttribute("data-k")] = n.textContent; });
    return out;
  }
  function flash(el, before) {
    Array.prototype.forEach.call(el.querySelectorAll("[data-k]"), function (n) {
      var k = n.getAttribute("data-k");
      if (own(before, k) && before[k] !== n.textContent) {
        n.classList.remove("kc-flash");
        void n.offsetWidth;
        n.classList.add("kc-flash");
      }
    });
  }
  function redraw(el, entry) {
    var before = entry.drawn ? snapshot(el) : null;
    el.textContent = "";
    try { entry.kind.draw(el, entry.cfg, latest, entry.idx); } catch (e) { el.textContent = ""; empty(el); }
    if (before) flash(el, before);
    entry.drawn = true;
  }
  function watch(el, entry) {
    if (entry.kind !== KINDS["k-trend"] || entry.watching || typeof win.ResizeObserver !== "function") return;
    entry.watching = true;
    entry.width = el.clientWidth;
    new win.ResizeObserver(function () {
      if (el.clientWidth === entry.width) return;
      entry.width = el.clientWidth;
      redraw(el, entry);
    }).observe(el);
  }
  function renderAll(data) {
    latest = isObj(data) ? data : {};
    Array.prototype.forEach.call(doc.querySelectorAll("k-stats,k-bars,k-breakdown,k-trend,k-table,k-section"), function (el) {
      var entry = store.get(el);
      if (!entry) {
        if (el.localName === "k-section") {
          store.set(el, { section: true });
          var heading = A(el, "title");
          el.removeAttribute("title");  // `title` là thuộc tính tooltip của trình duyệt: không để hiện khi rê chuột cả phần
          if (heading) el.insertBefore(h("div", { class: "kc-title", text: heading }), el.firstChild);
          return;
        }
        var kind = KINDS[el.localName];
        entry = { kind: kind, cfg: kind.parse(el), idx: counter++, drawn: false, watching: false };
        store.set(el, entry);
      }
      if (entry.section) return;
      redraw(el, entry);
      watch(el, entry);
    });
  }

  var card = win.caiCard;
  if (card && typeof card.onData === "function") card.onData(function (data) { renderAll(data); });
  if (!card || !card.data) renderAll({});
})(window, document);
