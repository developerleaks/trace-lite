/* TRACE Lite — интерфейс сайта (без фреймворков). Движок: window.TraceEngine */
(function () {
  "use strict";
  const E = window.TraceEngine;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = E.money;
  const lvlCls = (l) => (l === "высокий" ? "hi" : l === "средний" ? "mid" : "lo");
  const COLORS = { hi: "#ef4444", mid: "#f59e0b", lo: "#3b82f6", merch: "#64748b", chain: "#ff4d4d" };
  function shortMoney(x) {
    if (x >= 1e6) return (x / 1e6).toFixed(x >= 1e7 ? 0 : 2).replace(/\.?0+$/, "").replace(".", ",") + " млн ₸";
    if (x >= 1e3) return (x / 1e3).toFixed(1).replace(/\.0$/, "").replace(".", ",") + " тыс ₸";
    return Math.round(x) + " ₸";
  }
  const ICON = {
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5M8 11h6M11 8v6"/></svg>',
    minus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5M8 11h6"/></svg>',
    fit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>',
  };

  // ---------------------------------------------------------------- состояние
  const S = { res: null, lr: null, file: "transactions.csv", mode: "tx", pill: "all", q: "", sel: null, flags: {}, graphAcc: null, edges: null };
  try { S.flags = JSON.parse(localStorage.getItem("trace_flags") || "{}"); } catch (e) { S.flags = {}; }
  const saveFlags = () => { try { localStorage.setItem("trace_flags", JSON.stringify(S.flags)); } catch (e) { /* хранилище недоступно */ } updateFlagCount(); };
  function toast(t) { const el = $("#toast"); el.textContent = t; el.classList.add("show"); clearTimeout(toast._t); toast._t = setTimeout(() => el.classList.remove("show"), 2200); }
  function updateFlagCount() { const n = Object.keys(S.flags).length; $("#flagCount").innerHTML = n ? `<span class="badge">${n}</span>` : ""; }

  function countUp(el, target, fmt, ms = 1100) {
    const t0 = performance.now();
    const step = (t) => {
      const k = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - k, 3);
      el.textContent = fmt(target * e);
      if (k < 1) requestAnimationFrame(step); else el.textContent = fmt(target);
    };
    requestAnimationFrame(step);
  }
  const fmtInt = (x) => String(Math.round(x)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");

  // ---------------------------------------------------------------- часы UTC+5
  function tick() {
    const d = new Date(Date.now() + 5 * 3600e3), p = (n) => String(n).padStart(2, "0");
    $("#clock").innerHTML = `UTC+5: <b>${p(d.getUTCDate())}.${p(d.getUTCMonth() + 1)}.${d.getUTCFullYear()}, ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}</b> | Актобе`;
  }
  tick(); setInterval(tick, 15000);

  // ---------------------------------------------------------------- вкладки
  function showTab(name) {
    $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
    $$("section.tab").forEach((s) => s.classList.toggle("on", s.id === "tab-" + name));
    if (S.res || name === "data" || name === "ethics") RENDER[name] && RENDER[name]();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  $$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

  // ---------------------------------------------------------------- загрузка данных
  function run(text, name) {
    $("#loader").classList.remove("done");
    $("#loaderText").textContent = "Анализирую транзакции…";
    setTimeout(() => {
      const t0 = performance.now();
      const lr = E.loadTransactions(text);
      S.lr = lr; S.file = name;
      if (!lr.rows) {
        S.res = null;
        $("#btnResults").disabled = true;
        $("#basePill").textContent = "Ошибка файла";
        $("#loader").classList.add("done");
        showTab("data");
        return;
      }
      S.res = E.analyze(lr.rows);
      S.edges = buildEdges(S.res);
      S.sel = null; S.graphAcc = null;
      const firstChain = S.res.chains.find((c) => !c.is_cycle);
      S.defaultAcc = firstChain ? firstChain.intermediaries[0] : (S.res.accounts[0] || {}).account;
      $("#btnResults").disabled = false;
      $("#basePill").textContent = `База: ${name} (${S.res.tx.length} строк)`;
      const wait = Math.max(0, 700 - (performance.now() - t0));
      setTimeout(() => { $("#loader").classList.add("done"); const cur = ($("#tabs button.on") || {}).dataset; RENDER[(cur && cur.tab) || "risks"](); }, wait);
    }, 60);
  }
  function readFile(file) {
    const fr = new FileReader();
    fr.onload = () => {
      const buf = new Uint8Array(fr.result);
      let text = new TextDecoder("utf-8").decode(buf);
      if (text.includes("\uFFFD")) { try { text = new TextDecoder("windows-1251").decode(buf); } catch (e) { /* оставляем utf-8 */ } }
      run(text, file.name);
      toast("Файл загружен: " + file.name);
    };
    fr.readAsArrayBuffer(file);
  }
  $("#fileInput").addEventListener("change", (e) => { if (e.target.files[0]) readFile(e.target.files[0]); e.target.value = ""; });
  function download(name, text, type = "text/csv;charset=utf-8") {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  $("#btnResults").addEventListener("click", () => { download("results.csv", E.resultsCSV(S.res)); toast("results.csv сохранён — те же оценки, что на экране"); });

  // ---------------------------------------------------------------- граф: данные
  function buildEdges(res) {
    const m = new Map();
    for (const t of res.tx) {
      const k = t.sender_account + "→" + t.receiver_account;
      if (!m.has(k)) m.set(k, { from: t.sender_account, to: t.receiver_account, count: 0, total: 0, max: 0, ids: [] });
      const e = m.get(k); e.count++; e.total += t.amount; e.max = Math.max(e.max, t.risk_score); e.ids.push(t.transaction_id);
    }
    return Array.from(m.values());
  }
  const accMap = () => { if (!S._acc || S._accRes !== S.res) { S._acc = new Map(S.res.accounts.map((a) => [a.account, a])); S._accRes = S.res; } return S._acc; };
  function chainEdgeSet(chs) {
    const set = new Set();
    for (const ch of chs) for (const v of ch.tx) set.add(S.res.tx[v].sender_account + "→" + S.res.tx[v].receiver_account);
    return set;
  }
  function ego(center, radius, hideMerch, onlySusp, maxNodes = 90) {
    const A = accMap();
    const ok = (e) => (!onlySusp || e.max >= 40) && (!hideMerch || ((!A.get(e.from).is_merchant || e.from === center) && (!A.get(e.to).is_merchant || e.to === center)));
    const adj = new Map();
    for (const e of S.edges) if (ok(e)) {
      if (!adj.has(e.from)) adj.set(e.from, new Set()); if (!adj.has(e.to)) adj.set(e.to, new Set());
      adj.get(e.from).add(e.to); adj.get(e.to).add(e.from);
    }
    let nodes = new Set([center]), frontier = [center];
    for (let r = 0; r < radius; r++) {
      const nxt = [];
      for (const v of frontier) for (const w of adj.get(v) || []) if (!nodes.has(w)) { nodes.add(w); nxt.push(w); }
      frontier = nxt;
    }
    if (nodes.size > maxNodes) {
      const ranked = Array.from(nodes).filter((x) => x !== center).sort((a, b) => A.get(b).risk_score - A.get(a).risk_score);
      nodes = new Set([center].concat(ranked.slice(0, maxNodes - 1)));
    }
    const edges = S.edges.filter((e) => ok(e) && nodes.has(e.from) && nodes.has(e.to));
    return { nodes: Array.from(nodes), edges };
  }

  // ---------------------------------------------------------------- граф: отрисовка с анимацией
  const networks = new Set();
  function drawGraph(container, nodesIds, edges, opts = {}) {
    const A = accMap();
    const center = opts.center, hl = opts.highlight || new Set(), community = opts.community;
    const palette = ["#22c3b5", "#a78bfa", "#f472b6", "#60a5fa", "#fbbf24", "#34d399", "#fb923c", "#e879f9"];
    const nodes = nodesIds.map((id) => {
      const a = A.get(id), cls = a.is_merchant ? "merch" : lvlCls(a.risk_level);
      let color = COLORS[cls];
      if (community && community.has(id)) color = palette[community.get(id) % palette.length];
      const size = (id === center ? 26 : 15) + Math.min(10, Math.log10(Math.max(a.sum_in + a.sum_out, 10)) - 3);
      return {
        id, label: id + (a.risk_score >= 40 && !a.is_merchant ? `\nриск ${a.risk_score}` : ""),
        shape: a.is_merchant ? "square" : "dot", size,
        color: { background: cls === "hi" ? "rgba(239,68,68,.28)" : cls === "mid" ? "rgba(245,158,11,.22)" : cls === "merch" ? "rgba(100,116,139,.35)" : "rgba(59,130,246,.22)", border: color, highlight: { background: color, border: "#fff" }, hover: { background: color, border: "#fff" } },
        borderWidth: id === center ? 4 : 2.5,
        font: { color: "#dbe4f0", size: 12, face: "Inter, Segoe UI, Arial", strokeWidth: 3, strokeColor: "#0a1120", multi: false },
        shadow: cls === "hi" ? { enabled: true, color: "rgba(239,68,68,.75)", size: 22, x: 0, y: 0 } : { enabled: false },
        title: tipNode(a), _cls: cls, _score: a.risk_score,
      };
    });
    const vedges = edges.map((e, k) => {
      const key = e.from + "→" + e.to, inChain = hl.has(key);
      const col = inChain ? COLORS.chain : e.max >= 70 ? "rgba(239,68,68,.7)" : e.max >= 40 ? "rgba(245,158,11,.7)" : "rgba(148,163,184,.45)";
      return {
        id: "e" + k, from: e.from, to: e.to, label: opts.labels === false || (edges.length > 40 && !inChain) ? undefined : shortMoney(e.total), _chain: inChain,
        arrows: { to: { enabled: true, scaleFactor: inChain ? 0.9 : 0.6 } },
        color: { color: col, highlight: "#fff", hover: "#fff" }, width: inChain ? 4.5 : 1 + Math.min(3, Math.log10(Math.max(e.total, 10)) - 3),
        font: { color: "#9fb0c8", size: 10.5, strokeWidth: 3, strokeColor: "#0a1120", align: "top" },
        shadow: inChain ? { enabled: true, color: "rgba(255,77,77,.7)", size: 14, x: 0, y: 0 } : false,
        smooth: { type: "continuous", roundness: 0.2 }, title: tipEdge(e),
      };
    });
    const data = { nodes: new vis.DataSet(nodes), edges: new vis.DataSet(vedges) };
    const net = new vis.Network(container, data, {
      physics: { solver: "forceAtlas2Based", forceAtlas2Based: { gravitationalConstant: -70, springLength: 130, springConstant: 0.05, avoidOverlap: 0.6 }, stabilization: { iterations: 220 } },
      interaction: { hover: true, tooltipDelay: 80, navigationButtons: false, zoomView: true },
      nodes: { scaling: { min: 10, max: 40 } },
    });
    net._meta = { container, chainEdges: vedges.filter((e) => e._chain), hi: nodes.filter((n) => n._cls === "hi").map((n) => n.id), t0: performance.now() };
    net.once("stabilizationIterationsDone", () => { net.fit({ animation: { duration: 900, easingFunction: "easeInOutCubic" } }); net.setOptions({ physics: { enabled: false } }); });
    // пульсирующие узлы высокого риска
    net.on("beforeDrawing", (ctx) => {
      const t = (performance.now() - net._meta.t0) / 1000;
      const pos = net.getPositions(net._meta.hi);
      for (const id of net._meta.hi) {
        const p = pos[id]; if (!p) continue;
        const ph = (t * 0.9 + (id.charCodeAt(id.length - 1) % 7) / 7) % 1;
        ctx.beginPath(); ctx.arc(p.x, p.y, 18 + ph * 26, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(239,68,68,${0.55 * (1 - ph)})`; ctx.lineWidth = 2; ctx.stroke();
      }
    });
    // «бегущие деньги» вдоль найденной цепочки
    net.on("afterDrawing", (ctx) => {
      const ce = net._meta.chainEdges; if (!ce.length) return;
      const t = (performance.now() - net._meta.t0) / 1000;
      const ids = Array.from(new Set(ce.flatMap((e) => [e.from, e.to])));
      const pos = net.getPositions(ids);
      ce.forEach((e, k) => {
        const a = pos[e.from], b = pos[e.to]; if (!a || !b) return;
        for (let j = 0; j < 3; j++) {
          const f = ((t * 0.45 + j / 3 + k * 0.13) % 1);
          const x = a.x + (b.x - a.x) * f, y = a.y + (b.y - a.y) * f;
          const g = ctx.createRadialGradient(x, y, 0, x, y, 9);
          g.addColorStop(0, "rgba(255,230,140,1)"); g.addColorStop(0.35, "rgba(255,120,80,.8)"); g.addColorStop(1, "rgba(255,77,77,0)");
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 9, 0, Math.PI * 2); ctx.fill();
        }
      });
    });
    networks.add(net);
    return net;
  }
  (function animate() { // перерисовываем только видимые графы
    for (const net of networks) {
      const c = net._meta.container;
      if (!document.body.contains(c)) { try { net.destroy(); } catch (e) { /* уже удалён */ } networks.delete(net); continue; }
      if (c.offsetParent !== null && (net._meta.hi.length || net._meta.chainEdges.length)) net.redraw();
    }
    requestAnimationFrame(animate);
  })();
  function tipNode(a) {
    const d = document.createElement("div");
    d.style.cssText = "max-width:320px;white-space:normal;font:12.5px Inter,Segoe UI,Arial;color:#e6ecf5;background:#13203a;border:1px solid #2c3d5c;border-radius:8px;padding:8px 10px";
    d.innerHTML = `<b>${esc(a.account)}</b> — риск ${a.risk_score} (${a.risk_level})${a.is_merchant ? "<br><i>похоже на магазин/сервис</i>" : ""}<br>Входящих: ${a.n_in} на ${money(a.sum_in)}<br>Исходящих: ${a.n_out} на ${money(a.sum_out)}` + a.reasons.map((r) => `<br>• ${esc(r)}`).join("");
    return d;
  }
  function tipEdge(e) {
    const d = document.createElement("div");
    d.style.cssText = "max-width:320px;white-space:normal;font:12.5px Inter,Segoe UI,Arial;color:#e6ecf5;background:#13203a;border:1px solid #2c3d5c;border-radius:8px;padding:8px 10px";
    d.innerHTML = `<b>${esc(e.from)} → ${esc(e.to)}</b><br>Переводов: ${e.count} на ${money(e.total)}<br>Макс. риск: ${e.max}<br>Операции: ${esc(e.ids.slice(0, 8).join(", "))}${e.ids.length > 8 ? " …" : ""}`;
    return d;
  }
  function graphControls(net, onRadius, radius) {
    const d = document.createElement("div"); d.className = "gctrl noprint";
    d.innerHTML = `<button title="Приблизить">${ICON.plus}</button><button title="Отдалить">${ICON.minus}</button><button title="Показать весь граф">${ICON.fit}</button>` +
      (onRadius ? `<select title="Соседи"><option value="1"${radius === 1 ? " selected" : ""}>1 шаг</option><option value="2"${radius === 2 ? " selected" : ""}>1–2 шага</option></select>` : "");
    const [zi, zo, fit] = d.querySelectorAll("button");
    zi.onclick = () => net.moveTo({ scale: net.getScale() * 1.3, animation: { duration: 300 } });
    zo.onclick = () => net.moveTo({ scale: net.getScale() / 1.3, animation: { duration: 300 } });
    fit.onclick = () => net.fit({ animation: { duration: 500 } });
    if (onRadius) d.querySelector("select").onchange = (e) => onRadius(+e.target.value);
    return d;
  }

  // ---------------------------------------------------------------- общие куски
  function kpiRow() {
    const st = S.res.stats;
    const html = `<div class="grid kpis">
      <div class="card kpi reveal" style="animation-delay:0s"><div class="lab">Транзакций</div><div class="val" data-c="${st.n_tx}">0</div><div class="hint">Всего в выборке</div></div>
      <div class="card kpi reveal" style="animation-delay:.07s"><div class="lab">Уникальных счетов</div><div class="val" data-c="${st.n_accounts}">0</div><div class="hint">Отправители и получатели</div></div>
      <div class="card kpi hi reveal" style="animation-delay:.14s"><div class="lab">Высокий риск (70–100)</div><div class="val" data-c="${st.n_high}">0</div><span class="tag hi">Требуют проверки</span> <span class="tag mid">средний: ${st.n_medium}</span></div>
      <div class="card kpi reveal" style="animation-delay:.21s"><div class="lab">Общая сумма</div><div class="val" data-c="${st.total}" data-m="1">0</div><div class="hint">В обороте</div></div>
    </div>`;
    return html;
  }
  function runCounters(root) { $$(".val[data-c]", root).forEach((el) => countUp(el, +el.dataset.c, el.dataset.m ? (x) => fmtInt(x) + " ₸" : fmtInt)); }
  function flagKey(kind, id) { return (kind === "tx" ? "операция " : "счёт ") + id; }
  function toggleFlag(kind, id, score, on, comment) {
    const k = flagKey(kind, id);
    if (on) S.flags[k] = { type: kind === "tx" ? "операция" : "счёт", score, comment: comment || (S.flags[k] || {}).comment || "", at: new Date().toLocaleString("ru-RU") };
    else delete S.flags[k];
    saveFlags(); toast(on ? `🚩 ${k} — отмечено для проверки` : `${k} — снято с проверки`);
  }

  // ---------------------------------------------------------------- вкладка «Риски» (главный экран)
  const PILLS = [
    ["all", "Все"], ["hi", "Высокий риск (≥70)"], ["mid", "Средний"], ["chain", "Цепочки"], ["transit", "Транзит"],
    ["night", "Ночные"], ["custom", "Свои признаки"],
  ];
  function pillMatch(item) {
    const s = item.signals;
    switch (S.pill) {
      case "hi": return item.risk_score >= 70;
      case "mid": return item.risk_score >= 40 && item.risk_score < 70;
      case "chain": return s.some((c) => ["CHAIN", "CYCLE", "CHAIN_END", "CHAIN_START"].includes(c));
      case "transit": return s.some((c) => ["TRANSIT_IN", "TRANSIT_OUT", "TRANSIT"].includes(c));
      case "night": return s.some((c) => ["NIGHT", "NIGHT_SERIES"].includes(c));
      case "custom": return s.some((c) => E.CUSTOM_CODES.has(c) || c === "COLLECTOR");
      default: return S.mode === "acc" ? true : item.risk_score >= 40;
    }
  }
  function renderRisks() {
    const root = $("#tab-risks");
    root.innerHTML = kpiRow() + `<div class="grid split">
      <div class="card reveal" style="animation-delay:.25s">
        <div class="panelhead"><span id="listTitle">Подозрительные операции (топ по риску)</span>
          <div class="seg"><button data-m="tx" class="${S.mode === "tx" ? "on" : ""}">Операции</button><button data-m="acc" class="${S.mode === "acc" ? "on" : ""}">Счета</button></div></div>
        <div class="toolbar"><div class="search">${ICON.search}<input id="q" placeholder="Поиск по ID или счёту…" value="${esc(S.q)}"></div>
          ${PILLS.map(([k, t]) => `<button class="fpill${S.pill === k ? " on" : ""}" data-p="${k}">${t}</button>`).join("")}</div>
        <div class="tablewrap" id="listWrap"></div>
        <div class="note" style="padding:0 16px 14px" id="listNote"></div>
      </div>
      <div class="card reveal gwrap" style="animation-delay:.32s" id="overviewGraph"></div>
    </div>
    <div class="card pad reveal" style="margin-top:16px;animation-delay:.4s" id="detail"></div>`;
    runCounters(root);
    $$(".seg button", root).forEach((b) => (b.onclick = () => { S.mode = b.dataset.m; S.sel = null; renderRisks(); }));
    $$(".fpill", root).forEach((b) => (b.onclick = () => { S.pill = b.dataset.p; $$(".fpill", root).forEach((x) => x.classList.toggle("on", x === b)); renderList(true); }));
    $("#q").addEventListener("input", (e) => { S.q = e.target.value; renderList(false); });
    renderList(true);
  }
  function currentList() {
    const q = S.q.trim().toUpperCase();
    let items = S.mode === "tx" ? S.res.tx.slice() : S.res.accounts.slice();
    items = items.filter(pillMatch);
    if (q) items = items.filter((x) => S.mode === "tx" ? (x.transaction_id + " " + x.sender_account + " " + x.receiver_account).toUpperCase().includes(q) : x.account.toUpperCase().includes(q));
    if (S.mode === "tx") items.sort((a, b) => b.risk_score - a.risk_score || a.ts - b.ts);
    return items;
  }
  function renderList(animate) {
    const items = currentList(), LIMIT = 300;
    $("#listTitle").textContent = S.mode === "tx" ? "Подозрительные операции (топ по риску)" : "Счета по уровню риска";
    const wrap = $("#listWrap");
    if (!items.length) { wrap.innerHTML = '<div class="empty">Ничего не найдено</div>'; $("#listNote").textContent = ""; return; }
    const rows = items.slice(0, LIMIT).map((x, k) => {
      const delay = animate && k < 30 ? ` style="animation-delay:${k * 0.025}s"` : "";
      const cls = animate && k < 30 ? "row-in" : "";
      if (S.mode === "tx") {
        const flagged = !!S.flags[flagKey("tx", x.transaction_id)];
        return `<tr data-id="${esc(x.transaction_id)}" class="${cls}${S.sel === x.transaction_id ? " sel" : ""}"${delay}>
          <td class="chk"><label class="flagbox" title="Отметить для проверки" onclick="event.stopPropagation()"><input type="checkbox" data-flag="${esc(x.transaction_id)}"${flagged ? " checked" : ""}></label></td>
          <td class="mono nowrap"><b>${esc(x.transaction_id)}</b><div class="tm">${E.fmtTs(x.ts).slice(5, 16).replace("-", ".").replace(/^(\d\d)\.(\d\d)/, "$2.$1")}</div></td>
          <td class="nowrap">${esc(x.sender_account)} <span style="color:var(--dim)">→</span> ${esc(x.receiver_account)}</td>
          <td class="num">${money(x.amount)}</td><td><span class="sc ${lvlCls(x.risk_level)}">${x.risk_score}</span></td>
          <td><div class="why">${esc(x.reasons[0] || "явных признаков риска нет")}</div></td></tr>`;
      }
      const flagged = !!S.flags[flagKey("acc", x.account)];
      return `<tr data-id="${esc(x.account)}" class="${cls}${S.sel === x.account ? " sel" : ""}"${delay}>
        <td class="chk"><label class="flagbox" title="Отметить для проверки" onclick="event.stopPropagation()"><input type="checkbox" data-flag="${esc(x.account)}"${flagged ? " checked" : ""}></label></td>
        <td class="nowrap"><b>${esc(x.account)}</b>${x.is_merchant ? '<div class="tm">магазин?</div>' : ""}</td>
        <td><span class="sc ${lvlCls(x.risk_level)}">${x.risk_score}</span></td>
        <td class="num">${x.n_in} / ${x.n_out}</td><td class="num nowrap">↓ ${shortMoney(x.sum_in)}<div class="tm">↑ ${shortMoney(x.sum_out)}</div></td>
        <td><div class="why">${esc(x.reasons[0] || "явных признаков риска нет")}</div></td></tr>`;
    }).join("");
    const flagTh = '<th title="Отметить для проверки">🚩</th>';
    const head = S.mode === "tx" ? flagTh + "<th>ID / время</th><th>Перевод</th><th>Сумма</th><th>Риск</th><th>Причина</th>"
      : flagTh + "<th>Счёт</th><th>Риск</th><th>Вх./исх.</th><th>Получено / отправлено</th><th>Главная причина</th>";
    wrap.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
    $("#listNote").textContent = `Показано ${Math.min(items.length, LIMIT)} из ${items.length}` + (S.mode === "tx" && S.pill === "all" ? " · в «Все» скрыты операции с низким риском (выберите фильтр или найдите по ID)" : "");
    $$("tbody tr", wrap).forEach((tr) => (tr.onclick = () => select(tr.dataset.id)));
    $$("input[data-flag]", wrap).forEach((cb) => (cb.onchange = () => {
      const id = cb.dataset.flag, item = S.mode === "tx" ? S.res.tx.find((t) => t.transaction_id === id) : accMap().get(id);
      toggleFlag(S.mode, id, item.risk_score, cb.checked);
    }));
    const idOf = (x) => (S.mode === "tx" ? x.transaction_id : x.account);
    if (!S.sel || !items.some((x) => idOf(x) === S.sel)) select(idOf(items[0]), true);
    else if (!$("#ovG")) select(S.sel, true); // вернулись на вкладку: панель графа и детали нужно нарисовать заново
  }
  function select(id, quiet) {
    S.sel = id;
    $$("#listWrap tbody tr").forEach((tr) => tr.classList.toggle("sel", tr.dataset.id === id));
    const isTx = S.mode === "tx";
    const item = isTx ? S.res.tx.find((t) => t.transaction_id === id) : accMap().get(id);
    const acc = isTx ? item.sender_account : item.account;
    // граф справа
    const chs = S.res.chains.filter((c) => (isTx ? c.tx.includes(item.i) : c.accounts.includes(acc)));
    const ch = chs[0];
    const box = $("#overviewGraph");
    const title = ch ? (ch.is_cycle ? `Граф связей: круговая схема #${ch.id}` : `Граф связей: цепочка посредников #${ch.id}`) : `Граф связей счёта ${acc}`;
    box.innerHTML = `<div class="panelhead" style="border:0;padding-bottom:4px">${esc(title)}</div>
      <div class="gtitle" style="padding-top:0;font-weight:600">${ch ? esc(ch.path) : esc(acc)}</div>
      <div class="gsub">${ch ? "Цепочка и ближайшие связи её участников" : "Соседи счёта на 1–2 шага"} · магазины-хабы скрыты · полный граф — во вкладке «Граф»</div>
      <div class="graph" id="ovG"></div>`;
    const centerAcc = acc;
    let g;
    if (ch) {
      const A = accMap(), keep = new Set(ch.accounts);
      const near = S.edges.filter((e) => (keep.has(e.from) || keep.has(e.to)) && !A.get(e.from).is_merchant && !A.get(e.to).is_merchant)
        .sort((x, y) => y.max - x.max || y.total - x.total);
      for (const e of near) { if (keep.size >= 16) break; keep.add(e.from); keep.add(e.to); }
      g = { nodes: Array.from(keep), edges: S.edges.filter((e) => keep.has(e.from) && keep.has(e.to)) };
    } else {
      g = ego(centerAcc, 1, true, false, 22);
      if (g.nodes.length < 6) g = ego(centerAcc, 2, true, false, 22);
    }
    const net = drawGraph($("#ovG"), g.nodes, g.edges, { center: centerAcc, highlight: chainEdgeSet(chs) });
    const ov = document.createElement("div"); ov.className = "overlay";
    ov.innerHTML = ch ? `<b>Выявлена ${ch.is_cycle ? "круговая схема" : "цепочка"}: ${ch.hops} ${ch.hops < 5 ? "звена" : "звеньев"} за ${E.dur(ch.span_min)}</b>${money(ch.start_amount)} → ${money(ch.end_amount)} (дошло ${Math.round(ch.retained * 100)}%)${ch.cashout_atm ? ", в конце банкомат" : ""}<br><span class="l1">● Красный: высокий риск (≥70)</span><br><span class="l2">● Оранжевый: средний</span><br><span class="l3">● Синий: обычный</span>`
      : `<b>Легенда</b><span class="l1">● Красный: высокий риск (≥70)</span><br><span class="l2">● Оранжевый: средний</span><br><span class="l3">● Синий: обычный</span><br><span class="l4">■ Серый квадрат: магазин/сервис</span>`;
    box.appendChild(ov);
    box.appendChild(graphControls(net));
    // детали
    renderDetail(item, isTx);
    if (!quiet) $("#detail").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function renderDetail(item, isTx) {
    const id = isTx ? item.transaction_id : item.account, key = flagKey(isTx ? "tx" : "acc", id), f = S.flags[key];
    const head = isTx
      ? `<h3>${esc(id)}: риск ${item.risk_score}/100 <span class="tag ${lvlCls(item.risk_level)}">${item.risk_level}</span></h3>
         <div class="muted">${E.fmtTs(item.ts)} · <b style="color:var(--ink)">${esc(item.sender_account)} → ${esc(item.receiver_account)}</b> · ${money(item.amount)} · ${esc(item.channel)} · ${esc(item.city)} · возраст счёта отправителя ${isNaN(item.age) ? "—" : Math.trunc(item.age) + " дн."}</div>`
      : `<h3>${esc(id)}: риск ${item.risk_score}/100 <span class="tag ${lvlCls(item.risk_level)}">${item.risk_level}</span></h3>
         <div class="muted">Входящих ${item.n_in} на ${money(item.sum_in)} · исходящих ${item.n_out} на ${money(item.sum_out)} · возраст ${isNaN(item.age_days) ? "нет данных" : Math.trunc(item.age_days) + " дн."}</div>`;
    const reasons = (item.reasons.length ? item.reasons : ["явных признаков риска нет"]).map((r, k) => `<div class="reason" style="animation-delay:${k * 0.08}s">${esc(r)}</div>`).join("");
    const mit = item.mitigations ? item.mitigations.split("; ").map((m) => `<div class="mitig">Снижает риск: ${esc(m)}</div>`).join("") : "";
    const tags = item.signals.filter((c) => E.CODE_TITLES[c]).map((c) => `<span class="tag ${E.CUSTOM_CODES.has(c) ? "custom" : "lo"}">${esc(E.CODE_TITLES[c])}</span>`).join(" ");
    $("#detail").innerHTML = `<div class="two"><div>${head}<div style="margin-top:10px">${reasons}${mit}</div><div style="margin-top:10px">${tags}</div></div>
      <div><h3>Решение аналитика</h3><div class="note" style="margin-bottom:8px">Кнопок «заблокировать» нет: система только подсказывает, где проверить.</div>
        <textarea class="inp" id="cmt" placeholder="Комментарий (необязательно)">${esc(f ? f.comment : "")}</textarea>
        <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">
          <button class="btn" id="flagBtn">${f ? "✓ Отмечено — снять отметку" : "🚩 Отметить для проверки"}</button>
          <button class="btn" id="toGraph">Открыть на большом графе</button>
          <button class="btn" id="toBrief">Справка по счёту</button></div></div></div>`;
    $("#flagBtn").onclick = () => { toggleFlag(isTx ? "tx" : "acc", id, item.risk_score, !S.flags[key], $("#cmt").value); renderDetail(item, isTx); const cb = $(`input[data-flag="${CSS.escape(id)}"]`); if (cb) cb.checked = !!S.flags[key]; };
    const acc = isTx ? item.sender_account : item.account;
    $("#toGraph").onclick = () => { S.graphAcc = acc; showTab("graph"); };
    $("#toBrief").onclick = () => { S.briefAcc = acc; showTab("brief"); };
  }

  // ---------------------------------------------------------------- вкладка «Граф»
  function renderGraph() {
    const root = $("#tab-graph"), A = accMap();
    const acc = S.graphAcc && A.has(S.graphAcc) ? S.graphAcc : S.defaultAcc;
    S.graphAcc = acc;
    S.gOpt = S.gOpt || { radius: 2, hide: true, susp: false };
    const opts = S.res.accounts.map((a) => `<option value="${esc(a.account)}">${esc(a.account)} — риск ${a.risk_score}</option>`).join("");
    root.innerHTML = `<div class="card reveal"><div class="toolbar">
        <div class="search" style="max-width:320px">${ICON.search}<input id="gAcc" list="accList" value="${esc(acc)}" placeholder="Счёт, например ACC0108"></div><datalist id="accList">${opts}</datalist>
        <label class="flagbox"><input type="checkbox" id="gHide"${S.gOpt.hide ? " checked" : ""}>Скрыть магазины-хабы</label>
        <label class="flagbox"><input type="checkbox" id="gSusp"${S.gOpt.susp ? " checked" : ""}>Только подозрительные связи</label>
        <span class="spacer"></span><span class="note">Наведите на узел или стрелку — появятся детали. Колесо мыши — масштаб.</span></div>
        <div class="gwrap"><div class="graph big" id="bigG"></div></div></div>
      <div class="grid split" style="margin-top:16px"><div class="card pad reveal" id="gInfo" style="animation-delay:.1s"></div><div class="card pad reveal" id="gChains" style="animation-delay:.18s"></div></div>`;
    const draw = () => {
      const a = A.get(S.graphAcc);
      const g = ego(S.graphAcc, S.gOpt.radius, S.gOpt.hide, S.gOpt.susp);
      const chs = S.res.chains.filter((c) => c.accounts.includes(S.graphAcc));
      const net = drawGraph($("#bigG"), g.nodes, g.edges, { center: S.graphAcc, highlight: chainEdgeSet(chs) });
      const wrap = $("#bigG").parentElement; $$(".gctrl,.overlay", wrap).forEach((x) => x.remove());
      wrap.appendChild(graphControls(net, (r) => { S.gOpt.radius = r; draw(); }, S.gOpt.radius));
      const ov = document.createElement("div"); ov.className = "overlay";
      ov.innerHTML = `<b>${g.nodes.length} счетов · ${g.edges.length} связей</b><span class="l1">● высокий риск</span> · <span class="l2">● средний</span> · <span class="l3">● обычный</span> · <span class="l4">■ магазин</span>${chs.length ? '<br><span class="l1">━ светящиеся стрелки — найденная цепочка, точки показывают движение денег</span>' : ""}`;
      wrap.appendChild(ov);
      $("#gInfo").innerHTML = `<h3>${esc(a.account)}: риск ${a.risk_score} <span class="tag ${lvlCls(a.risk_level)}">${a.risk_level}</span></h3>` +
        (a.reasons.length ? a.reasons : ["явных признаков риска нет"]).map((r) => `<div class="reason">${esc(r)}</div>`).join("") +
        (a.mitigations ? `<div class="mitig">Снижает риск: ${esc(a.mitigations)}</div>` : "") +
        `<div style="margin-top:10px"><button class="btn" id="gFlag">${S.flags[flagKey("acc", a.account)] ? "✓ Отмечен для проверки" : "🚩 Отметить для проверки"}</button></div>`;
      $("#gFlag").onclick = () => { toggleFlag("acc", a.account, a.risk_score, !S.flags[flagKey("acc", a.account)]); draw(); };
      $("#gChains").innerHTML = chs.length ? chs.map(chainCardShort).join("") : `<h3>Схемы</h3><div class="muted">Через этот счёт цепочек посредников не найдено. Все схемы — на вкладке «Схемы».</div>`;
    };
    draw();
    const inp = $("#gAcc");
    inp.addEventListener("change", () => { const v = inp.value.trim().toUpperCase().split(" ")[0]; if (A.has(v)) { S.graphAcc = v; draw(); } else toast("Счёт не найден"); });
    $("#gHide").onchange = (e) => { S.gOpt.hide = e.target.checked; draw(); };
    $("#gSusp").onchange = (e) => { S.gOpt.susp = e.target.checked; draw(); };
  }
  function flowChips(ch) {
    const A = accMap();
    return '<div class="flow">' + ch.layers.map((l) => l.map((a) => `<span class="node ${A.get(a) && A.get(a).risk_score >= 70 ? "hi" : ""}">${esc(a)}</span>`).join(" ")).join('<span class="arr">→</span>') + "</div>";
  }
  function chainCardShort(ch) {
    return `<h3>${ch.is_cycle ? "🔁 Круговая схема" : "🔗 Цепочка посредников"} #${ch.id}</h3>${flowChips(ch)}
      <div class="muted" style="margin-top:6px">${money(ch.start_amount)} → ${money(ch.end_amount)} (дошло ${Math.round(ch.retained * 100)}%) за ${E.dur(ch.span_min)}${ch.cashout_atm ? " · в конце снятие через банкомат" : ""}</div>
      <div class="note" style="margin:4px 0 12px">Операции: ${esc(ch.tx_ids.join(", "))}</div>`;
  }

  // ---------------------------------------------------------------- вкладка «Схемы»
  function groups() { // группы тесно связанных счетов: Louvain (локальные перемещения), детерминированно
    const A = accMap(), w = new Map(), nb = new Map();
    const addW = (u, v, x) => {
      if (!nb.has(u)) nb.set(u, new Map()); if (!nb.has(v)) nb.set(v, new Map());
      nb.get(u).set(v, (nb.get(u).get(v) || 0) + x); nb.get(v).set(u, (nb.get(v).get(u) || 0) + x);
    };
    for (const e of S.edges) if (e.max >= 40 && !A.get(e.from).is_merchant && !A.get(e.to).is_merchant && e.from !== e.to) addW(e.from, e.to, e.total);
    const nodes = Array.from(nb.keys()).sort();
    if (!nodes.length) return [];
    const k = new Map(nodes.map((v) => [v, Array.from(nb.get(v).values()).reduce((s, x) => s + x, 0)]));
    const m2 = Array.from(k.values()).reduce((s, x) => s + x, 0);
    const com = new Map(nodes.map((v) => [v, v])), tot = new Map(nodes.map((v) => [v, k.get(v)]));
    for (let pass = 0, moved = true; moved && pass < 20; pass++) {
      moved = false;
      for (const v of nodes) {
        const cv = com.get(v), kv = k.get(v), links = new Map();
        for (const [u, x] of nb.get(v)) links.set(com.get(u), (links.get(com.get(u)) || 0) + x);
        tot.set(cv, tot.get(cv) - kv);
        let best = cv, bestGain = (links.get(cv) || 0) - tot.get(cv) * kv / m2;
        for (const [c, x] of Array.from(links.entries()).sort((p, q) => (p[0] < q[0] ? -1 : 1))) {
          const g = x - tot.get(c) * kv / m2;
          if (g > bestGain + 1e-12) { bestGain = g; best = c; }
        }
        tot.set(best, tot.get(best) + kv);
        if (best !== cv) { com.set(v, best); moved = true; }
      }
    }
    const byC = new Map();
    for (const v of nodes) { const c = com.get(v); if (!byC.has(c)) byC.set(c, []); byC.get(c).push(v); }
    const out = [];
    for (const comp of byC.values()) {
      if (comp.length < 3) continue;
      const set = new Set(comp);
      const total = S.edges.filter((e) => set.has(e.from) && set.has(e.to)).reduce((s, e) => s + e.total, 0);
      const types = new Set();
      for (const c of S.res.chains) if (c.accounts.some((a) => set.has(a))) types.add(c.is_cycle ? "круг" : "цепочка");
      for (const c of S.res.collectors) if (c.cashout && set.has(c.account)) types.add("сборщик");
      for (const f of S.res.fanouts) if (set.has(f.account)) types.add("веерная рассылка");
      out.push({ accounts: comp.sort(), total, max: Math.max(...comp.map((a) => A.get(a).risk_score)), types: Array.from(types).join(", ") || "подозрительные переводы" });
    }
    return out.sort((a, b) => b.max - a.max || b.total - a.total);
  }
  function renderSchemes() {
    const r = S.res, nCyc = r.chains.filter((c) => c.is_cycle).length;
    const root = $("#tab-schemes");
    root.innerHTML = `<div class="grid kpis">
      <div class="card kpi reveal"><div class="lab">Цепочки посредников</div><div class="val" data-c="${r.chains.length - nCyc}">0</div><div class="hint">≥2 счёта-посредника</div></div>
      <div class="card kpi reveal" style="animation-delay:.07s"><div class="lab">Круговые схемы</div><div class="val" data-c="${nCyc}">0</div><div class="hint">деньги вернулись к отправителю</div></div>
      <div class="card kpi reveal" style="animation-delay:.14s"><div class="lab">Счета-сборщики</div><div class="val" data-c="${r.collectors.filter((c) => c.cashout).length}">0</div><div class="hint">собрали от многих и вывели</div></div>
      <div class="card kpi reveal" style="animation-delay:.21s"><div class="lab">Веерные рассылки</div><div class="val" data-c="${r.fanouts.filter((f) => !f.payroll_like).length}">0</div><div class="hint">один счёт → много людей за час</div></div></div>
      <h2>Цепочки и круги <span class="note">— нажмите, чтобы раскрыть граф и операции</span></h2>
      ${r.chains.map((ch, k) => `<details class="chain reveal" style="animation-delay:${0.05 * k}s" data-ch="${ch.id}"><summary>
          <span class="tag ${ch.is_cycle ? "custom" : "hi"}">${ch.is_cycle ? "круг" : "цепочка"} #${ch.id}</span><span class="path">${esc(ch.path)}</span>
          <span class="muted">${shortMoney(ch.start_amount)} → ${shortMoney(ch.end_amount)} · ${E.dur(ch.span_min)}${ch.cashout_atm ? " · банкомат" : ""}</span></summary>
          <div class="body">${flowChips(ch)}<div class="mini"></div><div class="tablewrap" style="margin:0"><table><thead><tr><th>ID</th><th>Время</th><th>От</th><th>Кому</th><th>Сумма</th><th>Канал</th><th>Возраст счёта</th><th>Риск</th></tr></thead><tbody>
          ${ch.tx.map((v) => { const t = r.tx[v]; return `<tr><td class="mono">${t.transaction_id}</td><td class="mono nowrap">${E.fmtTs(t.ts)}</td><td>${esc(t.sender_account)}</td><td>${esc(t.receiver_account)}</td><td class="num">${money(t.amount)}</td><td>${esc(t.channel)}</td><td class="num">${isNaN(t.age) ? "—" : Math.trunc(t.age) + " дн."}</td><td><span class="sc ${lvlCls(t.risk_level)}">${t.risk_score}</span></td></tr>`; }).join("")}
          </tbody></table></div></div></details>`).join("") || '<div class="card empty">Цепочек не найдено</div>'}
      <h2>Сборщики и веерные рассылки</h2>
      <div class="card"><div class="tablewrap" style="margin:16px"><table><thead><tr><th>Тип</th><th>Счёт</th><th>Людей</th><th>Получено</th><th>Отправлено</th><th>За</th></tr></thead><tbody>
      ${r.collectors.map((c) => `<tr><td><span class="tag ${c.cashout ? "hi" : "mid"}">${c.cashout ? "сборщик с выводом" : "много входящих, без вывода"}</span></td><td>${esc(c.account)}</td><td class="num">${c.senders}</td><td class="num">${money(c.total_in)}</td><td class="num">${money(c.total_out)}</td><td>${E.dur(c.span_min)}</td></tr>`).join("")}
      ${r.fanouts.map((f) => `<tr><td><span class="tag ${f.payroll_like ? "lo" : "hi"}">${f.payroll_like ? "похоже на зарплату" : "веерная рассылка"}</span></td><td>${esc(f.account)}</td><td class="num">${f.receivers}</td><td class="num">—</td><td class="num">${money(f.total)}</td><td>${E.dur(f.span_min)}</td></tr>`).join("")}
      </tbody></table></div></div>
      <h2>Группы связанных счетов</h2><div class="card"><div class="tablewrap" style="margin:16px"><table><thead><tr><th>Группа</th><th>Счетов</th><th>Что внутри</th><th>Оборот</th><th>Макс. риск</th><th>Счета</th></tr></thead><tbody>
      ${groups().map((g, k) => `<tr data-acc="${esc(g.accounts[0])}"><td>Группа ${k + 1}</td><td class="num">${g.accounts.length}</td><td>${esc(g.types)}</td><td class="num">${shortMoney(g.total)}</td><td><span class="sc ${g.max >= 70 ? "hi" : g.max >= 40 ? "mid" : "lo"}">${g.max}</span></td><td><div class="why">${esc(g.accounts.join(", "))}</div></td></tr>`).join("")}
      </tbody></table></div></div>`;
    runCounters(root);
    $$("details.chain", root).forEach((d) => d.addEventListener("toggle", () => {
      if (!d.open || d._drawn) return; d._drawn = true;
      const ch = r.chains.find((c) => c.id === +d.dataset.ch), set = new Set(ch.accounts);
      drawGraph($(".mini", d), ch.accounts, S.edges.filter((e) => set.has(e.from) && set.has(e.to)), { highlight: chainEdgeSet([ch]) });
    }));
    $$("tr[data-acc]", root).forEach((tr) => (tr.onclick = () => { S.graphAcc = tr.dataset.acc; showTab("graph"); }));
  }

  // ---------------------------------------------------------------- вкладка «Справка»
  function brief(acc) {
    const A = accMap(), a = A.get(acc), r = S.res;
    const mine = r.tx.filter((t) => t.sender_account === acc || t.receiver_account === acc).sort((x, y) => y.risk_score - x.risk_score || x.ts - y.ts);
    const chains = r.chains.filter((c) => c.accounts.includes(acc)), coll = r.collectors.filter((c) => c.account === acc), fan = r.fanouts.filter((f) => f.account === acc);
    let h = `<h3>Справка по счёту ${esc(acc)} — риск ${a.risk_score}/100 <span class="tag ${lvlCls(a.risk_level)}">${a.risk_level}</span></h3>`;
    if (a.risk_level === "низкий") h += "<p>Явных признаков схемы не найдено. Операции счёта похожи на обычную активность.</p>";
    else {
      const story = [];
      for (const c of chains) story.push(`Счёт участвует в ${c.is_cycle ? "круговой схеме" : "цепочке посредников"} #${c.id}: ${c.path} (за ${E.dur(c.span_min)}, на входе ${money(c.start_amount)}, на выходе ${money(c.end_amount)}${c.cashout_atm ? ", в конце — снятие через банкомат" : ""}).`);
      for (const c of coll) story.push(c.cashout ? `Счёт работает как сборщик: за ${E.dur(c.span_min)} получил ${money(c.total_in)} от ${c.senders} разных людей и почти сразу вывел ${money(c.total_out)}.` : `За ${E.dur(c.span_min)} счёт получил переводы от ${c.senders} разных людей, но деньги дальше не ушли — это может быть и обычный сбор (подарок, общая покупка).`);
      for (const f of fan) story.push(`Со счёта за ${E.dur(f.span_min)} ушло ${money(f.total)} на ${f.receivers} разных получателей${f.dormant ? " — до этого счёт не проявлял активности" : ""}.`);
      if (!story.length && a.reasons.length) story.push("Главное: " + a.reasons[0] + ".");
      h += story.map((s) => `<p>${esc(s)}</p>`).join("");
      h += `<h4>Почему система обратила внимание</h4><ul>${a.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}${a.mitigations ? `<li><i>Снижает риск:</i> ${esc(a.mitigations)}</li>` : ""}</ul>`;
    }
    h += `<h4>Ключевые операции</h4><ul>${mine.slice(0, 6).map((t) => `<li>${t.transaction_id} (${E.fmtTs(t.ts).slice(5, 16)}): ${t.sender_account === acc ? "исходящий" : "входящий"} ${money(t.amount)}, контрагент ${esc(t.sender_account === acc ? t.receiver_account : t.sender_account)}, риск ${t.risk_score}</li>`).join("")}</ul>`;
    if (a.risk_level !== "низкий") {
      const checks = ["связаться с владельцем счёта и уточнить назначение крупных переводов"];
      if (chains.length || coll.some((c) => c.cashout)) checks.push("проверить, кто открыл счета-посредники и с каких устройств/IP шли операции");
      if (fan.length) checks.push("проверить, не было ли смены пароля, телефона или входа с нового устройства перед рассылкой");
      if (!isNaN(a.age_days) && a.age_days < 30) checks.push("проверить документы при открытии счёта (счёт новый)");
      checks.push("сравнить с обращениями клиентов о мошенничестве за эти даты");
      h += `<h4>Что проверить аналитику</h4><ul>${checks.map((c) => `<li>${c}</li>`).join("")}</ul>`;
    }
    h += `<div class="draft">⚠️ Черновик, подготовленный автоматически по посчитанным признакам. Это подсказка, а не вывод о виновности: решение принимает аналитик.</div>`;
    return { html: h, mine };
  }
  function renderBrief() {
    const A = accMap(), risky = S.res.accounts.filter((a) => a.risk_score >= 40);
    const list = risky.length ? risky : S.res.accounts;
    const acc = S.briefAcc && A.has(S.briefAcc) ? S.briefAcc : list[0].account;
    S.briefAcc = acc;
    const root = $("#tab-brief");
    root.innerHTML = `<div class="card reveal"><div class="toolbar"><select class="inp" id="bAcc">${list.map((a) => `<option value="${esc(a.account)}"${a.account === acc ? " selected" : ""}>${esc(a.account)} — риск ${a.risk_score}</option>`).join("")}</select>
      <button class="btn export" id="bGo">✨ Объясни этот счёт</button><button class="btn" id="bCsv">Скачать операции (CSV)</button><button class="btn" id="bPrint">Печать / сохранить в PDF</button></div>
      <div class="grid split" style="padding:0 16px 16px"><div class="card pad brief" id="bText"><div class="muted">Нажмите «Объясни этот счёт» — появится короткая справка для аналитика.</div></div><div class="card gwrap"><div class="graph" id="bG" style="height:460px"></div></div></div></div>`;
    const drawG = () => {
      const g = ego(S.briefAcc, 2, true, false, 50), chs = S.res.chains.filter((c) => c.accounts.includes(S.briefAcc));
      drawGraph($("#bG"), g.nodes, g.edges, { center: S.briefAcc, highlight: chainEdgeSet(chs) });
    };
    const typeOut = () => {
      const b = brief(S.briefAcc), el = $("#bText");
      el.innerHTML = b.html;
      const kids = Array.from(el.children); kids.forEach((k, i) => { k.style.opacity = 0; k.style.transform = "translateY(6px)"; k.style.transition = "all .4s cubic-bezier(.2,.8,.2,1)"; setTimeout(() => { k.style.opacity = 1; k.style.transform = "none"; }, 90 * i); });
    };
    drawG();
    $("#bAcc").onchange = (e) => { S.briefAcc = e.target.value; $("#bText").innerHTML = '<div class="muted">Нажмите «Объясни этот счёт».</div>'; drawG(); };
    $("#bGo").onclick = typeOut;
    $("#bCsv").onclick = () => {
      const { mine } = brief(S.briefAcc);
      const rows = [["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "risk_score", "risk_level", "reasons"]]
        .concat(mine.sort((x, y) => x.ts - y.ts).map((t) => [t.transaction_id, E.fmtTs(t.ts), t.sender_account, t.receiver_account, t.amount, t.channel, t.city, t.risk_score, t.risk_level, t.reasons_text]));
      download(`TRACE_${S.briefAcc}.csv`, "\uFEFF" + rows.map((r) => r.map((c) => /[",;\n]/.test(String(c)) ? `"${String(c).replace(/"/g, '""')}"` : c).join(",")).join("\n"));
    };
    $("#bPrint").onclick = () => { if (!$("#bText h3")) typeOut(); root.classList.add("print"); setTimeout(() => { window.print(); root.classList.remove("print"); }, 300); };
  }

  // ---------------------------------------------------------------- вкладка «На проверку»
  function renderReview() {
    const root = $("#tab-review"), items = Object.entries(S.flags);
    root.innerHTML = `<div class="card reveal"><div class="panelhead">Список на проверку<div style="display:flex;gap:8px"><button class="btn small" id="rDl"${items.length ? "" : " disabled"}>Скачать CSV</button><button class="btn small" id="rClr"${items.length ? "" : " disabled"}>Очистить</button></div></div>
      ${items.length ? `<div class="tablewrap" style="margin:16px"><table><thead><tr><th>Объект</th><th>Тип</th><th>Риск</th><th>Комментарий</th><th>Отмечено</th><th></th></tr></thead><tbody>
      ${items.map(([k, v]) => `<tr><td><b>${esc(k)}</b></td><td>${esc(v.type)}</td><td><span class="sc ${v.score >= 70 ? "hi" : v.score >= 40 ? "mid" : "lo"}">${v.score}</span></td><td>${esc(v.comment || "")}</td><td class="nowrap">${esc(v.at)}</td><td><button class="btn small" data-del="${esc(k)}">Убрать</button></td></tr>`).join("")}
      </tbody></table></div>` : '<div class="empty">Пока пусто. Отмечайте операции и счета галочкой «Для проверки».</div>'}</div>`;
    if (items.length) {
      $("#rDl").onclick = () => download("review_list.csv", "\uFEFFobject,type,risk_score,comment,flagged_at\n" + items.map(([k, v]) => [k, v.type, v.score, `"${(v.comment || "").replace(/"/g, '""')}"`, v.at].join(",")).join("\n"));
      $("#rClr").onclick = () => { S.flags = {}; saveFlags(); renderReview(); };
      $$("[data-del]", root).forEach((b) => (b.onclick = () => { delete S.flags[b.dataset.del]; saveFlags(); renderReview(); }));
    }
  }

  // ---------------------------------------------------------------- вкладка «Данные»
  function renderData() {
    const root = $("#tab-data"), lr = S.lr;
    const msgs = (lr ? lr.errors.map((e) => `<div class="msg err">${esc(e)}</div>`).join("") + lr.warnings.map((w) => `<div class="msg warn">${esc(w)}</div>`).join("") : "");
    const drop = `<div class="drop" id="drop">Перетащите сюда CSV с транзакциями или <label for="fileInput" style="color:var(--teal);cursor:pointer;text-decoration:underline">выберите файл</label> ·
      <a href="#" id="demo" style="color:var(--teal)">вернуть демо-файл</a> · <a href="#" id="tpl" style="color:var(--teal)">скачать шаблон</a><div class="note" style="margin-top:6px">Колонки: ${E.REQUIRED.join(", ")}. Разделитель «,» или «;». Файл не покидает ваш браузер.</div></div>`;
    if (!S.res) { root.innerHTML = `<div class="card pad">${drop}${msgs || '<div class="msg err">Файл не удалось проверить.</div>'}</div>`; bindDrop(); return; }
    const tx = S.res.tx;
    const byHour = new Array(24).fill(0); tx.forEach((t) => byHour[new Date(t.ts).getUTCHours()]++);
    const ch = {}; tx.forEach((t) => (ch[t.channel] = (ch[t.channel] || 0) + 1));
    const days = {}; tx.forEach((t) => { const d = E.fmtTs(t.ts).slice(0, 10); days[d] = (days[d] || 0) + 1; });
    const dk = Object.keys(days).sort(), mh = Math.max(...byHour), md = Math.max(...Object.values(days)), mc = Math.max(...Object.values(ch));
    root.innerHTML = kpiRow() + `<div class="card pad reveal" style="animation-delay:.2s">${drop}<div class="msg ok">Колонки проверены: ${E.REQUIRED.join(", ")}${S.lr.hasLabels ? " + разметка (label)" : ""}. Период: ${E.fmtTs(S.res.stats.period[0]).slice(0, 10)} — ${E.fmtTs(S.res.stats.period[1]).slice(0, 10)}.</div>${msgs}</div>
      <div class="grid kpis" style="grid-template-columns:repeat(3,minmax(0,1fr));margin-top:16px">
        <div class="card pad reveal" style="animation-delay:.25s"><h3>Операции по часам</h3><div class="vbars" id="vH">${byHour.map((v, h) => `<div class="${h <= 5 ? "night" : ""}" data-h="${(v / mh) * 100}" title="${h}:00 — ${v}"></div>`).join("")}</div><div class="axis"><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div><div class="note">Фиолетовым — ночь (00–06)</div></div>
        <div class="card pad reveal" style="animation-delay:.3s"><h3>Операции по дням</h3><div class="vbars">${dk.map((d) => `<div data-h="${(days[d] / md) * 100}" title="${d} — ${days[d]}"></div>`).join("")}</div><div class="axis"><span>${dk[0] || ""}</span><span>${dk[dk.length - 1] || ""}</span></div></div>
        <div class="card pad reveal hbars" style="animation-delay:.35s"><h3>Каналы</h3>${Object.entries(ch).sort((a, b) => b[1] - a[1]).map(([k, v]) => `<div class="row"><span>${esc(k)}</span><div><div class="b" data-w="${(v / mc) * 100}"></div></div><span class="num">${v}</span></div>`).join("")}</div>
      </div>
      <div class="card reveal" style="margin-top:16px;animation-delay:.4s"><div class="toolbar"><div class="search">${ICON.search}<input id="dq" placeholder="Поиск по счёту или ID операции"></div></div><div class="tablewrap" id="dTable"></div><div class="note" style="padding:0 16px 14px" id="dNote"></div></div>`;
    runCounters(root);
    requestAnimationFrame(() => setTimeout(() => { $$("[data-h]", root).forEach((b) => (b.style.height = b.dataset.h + "%")); $$("[data-w]", root).forEach((b) => (b.style.width = b.dataset.w + "%")); }, 80));
    const table = (q) => {
      q = q.trim().toUpperCase();
      const rows = tx.filter((t) => !q || (t.transaction_id + " " + t.sender_account + " " + t.receiver_account).toUpperCase().includes(q));
      $("#dTable").innerHTML = `<table><thead><tr><th>ID</th><th>Время</th><th>Отправитель</th><th>Получатель</th><th>Сумма</th><th>Канал</th><th>Город</th><th>Возраст счёта</th></tr></thead><tbody>${rows.slice(0, 300).map((t) => `<tr><td class="mono">${esc(t.transaction_id)}</td><td class="mono nowrap">${E.fmtTs(t.ts)}</td><td>${esc(t.sender_account)}</td><td>${esc(t.receiver_account)}</td><td class="num">${money(t.amount)}</td><td>${esc(t.channel)}</td><td>${esc(t.city)}</td><td class="num">${isNaN(t.age) ? "—" : Math.trunc(t.age)}</td></tr>`).join("")}</tbody></table>`;
      $("#dNote").textContent = `Показано ${Math.min(300, rows.length)} из ${rows.length}`;
    };
    table(""); $("#dq").addEventListener("input", (e) => table(e.target.value));
    bindDrop();
  }
  function bindDrop() {
    const d = $("#drop"); if (!d) return;
    ["dragenter", "dragover"].forEach((ev) => d.addEventListener(ev, (e) => { e.preventDefault(); d.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => d.addEventListener(ev, (e) => { e.preventDefault(); d.classList.remove("over"); }));
    d.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) readFile(f); });
    $("#demo").onclick = (e) => { e.preventDefault(); run(window.DEMO_CSV, "transactions.csv"); toast("Загружен демо-файл"); };
    $("#tpl").onclick = (e) => { e.preventDefault(); download("template.csv", E.REQUIRED.join(",") + "\nT000001,2026-11-14 03:12:45,ACC0042,ACC0187,49900,mobile,Актобе,12\nT000002,2026-11-14 10:05:00,ACC0187,ACC0005,48000,web,Астана,400\n"); };
  }

  // ---------------------------------------------------------------- вкладка «Этика»
  function renderEthics() {
    const rows = Object.entries(E.CODE_TITLES).map(([c, t]) => {
      let w = E.W[c] !== undefined ? E.W[c] : E.W[c + "_MULT"];
      if (c === "SPIKE") w = `${E.W.SPIKE_MIN}–${E.W.SPIKE_MAX}`;
      const kind = c === "MERCHANT" || c === "PAYROLL" ? "смягчает (×)" : ["BIG", "NIGHT", "YOUNG"].includes(c) ? "контекст" : "поведение";
      return `<tr><td>${esc(t)}</td><td class="num">${String(w).replace(".", ",")}</td><td>${kind}</td><td>${E.CUSTOM_CODES.has(c) ? '<span class="tag custom">свой</span>' : ""}</td></tr>`;
    }).join("");
    $("#tab-ethics").innerHTML = `<div class="two">
      <div class="card pad reveal"><h3>Принципы</h3><ul>
        <li><b>Решение принимает человек.</b> Нет кнопок «заблокировать» или «виновен» — только «отметить для проверки».</li>
        <li><b>Объяснимость.</b> У каждой оценки 1–3 причины с цифрами; смягчающие факторы показаны отдельно зелёным.</li>
        <li><b>Без дискриминации.</b> Город не используется вовсе. Возраст счёта, ночное время и размер суммы — только контекст: если сработал лишь он, риск программно ограничен 39.</li>
        <li><b>Только вымышленные данные.</b> Файл обрабатывается в вашем браузере и никуда не отправляется.</li>
        <li><b>Справка — черновик.</b> Текст по счёту собирается из посчитанных признаков и помечается как черновик.</li></ul>
        <h3 style="margin-top:18px">Где система может ошибаться</h3><ul>
        <li>Покупка машины с рук выглядит как «крупный перевод незнакомцу».</li>
        <li>Сбор денег на подарок похож на счёт-сборщик (без вывода денег даём только средний риск).</li>
        <li>Зарплата многим сотрудникам похожа на веерную рассылку (одинаковые суммы со счёта с историей — смягчаем).</li>
        <li>Медленные схемы (раз в несколько дней) не попадают в окна 6 ч / 48 ч.</li>
        <li>Нет данных об устройстве, IP и назначении платежа.</li></ul></div>
      <div class="card pad reveal" style="animation-delay:.1s"><h3>Как считается риск-скор</h3>
        <p>Каждый признак даёт вес от 0 до 1. Итог: <b>риск = 1 − Π(1 − вес)</b> → 0–100. Низкий 0–39, средний 40–69, высокий 70–100. Смягчающие факторы умножают итог.</p>
        <div class="tablewrap" style="margin:10px 0 0;max-height:none"><table><thead><tr><th>Признак</th><th>Вес</th><th>Тип</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></div></div>`;
  }

  const RENDER = { risks: renderRisks, graph: renderGraph, schemes: renderSchemes, brief: renderBrief, review: renderReview, data: renderData, ethics: renderEthics };
  updateFlagCount();
  run(window.DEMO_CSV, "transactions.csv");
})();
