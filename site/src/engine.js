/* TRACE Lite — движок риска для браузера.
 * Точный перенос trace_lite/engine.py: те же правила, веса и тексты причин,
 * поэтому оценки на сайте совпадают с results.csv (это проверяет site/test_parity.js).
 */
(function (root) {
  "use strict";

  const LOW_MAX = 39, MEDIUM_MAX = 69;
  const CONFIG = {
    night_hours: [0, 5], spike_ratio: 5, spike_strong_ratio: 10, big_amount_mult: 10,
    series_gap_min: 30, series_min_count: 3, burst_gap_min: 15,
    fanout_min_receivers: 8, fanout_max_duration_min: 120,
    thresholds: [50000, 100000, 200000, 500000, 1000000, 2000000, 5000000],
    structuring_band: 0.02, structuring_min_count: 3, structuring_window_h: 48,
    transit_window_h: 6, transit_min_share: 0.8, transit_max_share: 1.02, transit_min_amount_mult: 3,
    collector_window_h: 48, collector_min_senders: 8, collector_cashout_h: 24, collector_cashout_share: 0.8,
    merchant_min_senders: 12, merchant_min_days: 10, young_days: 30, dormant_min_age: 180,
  };
  const W = {
    SPIKE_MIN: 0.30, SPIKE_MAX: 0.62, P2P_NEW: 0.60, BIG: 0.15, NIGHT: 0.10, NIGHT_SERIES: 0.70,
    BURST: 0.35, FANOUT: 0.70, DORMANT: 0.30, STRUCT_SINGLE: 0.15, STRUCT_REPEAT: 0.72,
    TRANSIT_IN: 0.55, TRANSIT_OUT: 0.55, CHAIN: 0.60, CYCLE: 0.75, CASHOUT: 0.30, YOUNG: 0.12,
    COLLECTOR_IN: 0.75, COLLECTOR_OUT: 0.85, FAN_IN: 0.45, MERCHANT_MULT: 0.80, PAYROLL_MULT: 0.55,
  };
  const CONTEXT_CODES = new Set(["BIG", "NIGHT", "YOUNG", "ML", "FROM_FANOUT"]);
  const CUSTOM_CODES = new Set(["FANOUT", "DORMANT", "CYCLE", "COLLECTOR_IN", "COLLECTOR_OUT", "P2P_NEW", "CHAIN"]);
  const CODE_TITLES = {
    SPIKE: "Сумма выше обычной", P2P_NEW: "Крупный перевод новому частному лицу", BIG: "Крупная сумма",
    NIGHT: "Ночная операция", NIGHT_SERIES: "Ночная серия переводов", BURST: "Серия переводов за минуты",
    FANOUT: "Веерная рассылка (свой признак)", DORMANT: "Спящий счёт проснулся (свой признак)",
    STRUCT_SINGLE: "Сумма чуть ниже порога", STRUCT_REPEAT: "Дробление: серия сумм ниже порога",
    TRANSIT_IN: "Получатель — транзитный счёт", TRANSIT_OUT: "Отправитель — транзитный счёт",
    CHAIN: "Цепочка посредников", CYCLE: "Деньги ходят по кругу (свой признак)",
    CASHOUT: "Обналичивание в конце цепочки", YOUNG: "Новый счёт",
    COLLECTOR_IN: "Перевод на счёт-сборщик (свой признак)", COLLECTOR_OUT: "Вывод с счёта-сборщика (свой признак)",
    FAN_IN: "Много входящих от разных людей", MERCHANT: "Получатель похож на магазин (снижает риск)",
    PAYROLL: "Похоже на выплату зарплаты (снижает риск)",
  };
  const PRIORITY = {
    CYCLE: 100, CHAIN: 95, COLLECTOR_OUT: 92, COLLECTOR_IN: 90, FANOUT: 88, NIGHT_SERIES: 86,
    STRUCT_REPEAT: 85, TRANSIT_IN: 80, TRANSIT_OUT: 79, P2P_NEW: 75, DORMANT: 72, FAN_IN: 70,
    CASHOUT: 65, SPIKE: 60, BURST: 50, STRUCT_SINGLE: 40,
    COLLECTOR: 92, TRANSIT: 80, CHAIN_END: 90, CHAIN_START: 70, COLLECTOR_DEST: 85, STRUCT_RECV: 60, P2P_RECV: 55,
  };
  const REQUIRED = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city",
    "sender_account_age_days"];
  const ALIASES = {
    id: "transaction_id", tx_id: "transaction_id", transactionid: "transaction_id", datetime: "timestamp",
    date: "timestamp", time: "timestamp", sender: "sender_account", from_account: "sender_account",
    receiver: "receiver_account", to_account: "receiver_account", sum: "amount",
    account_age_days: "sender_account_age_days", sender_age_days: "sender_account_age_days",
  };
  const LABELS = ["is_suspicious", "label", "is_fraud", "suspicious", "fraud"];

  // ---------------------------------------------------------- округление как в Python
  function pyRound(x) { // round-half-even, как round() в Python
    const f = Math.floor(x), d = x - f;
    if (d > 0.5) return f + 1;
    if (d < 0.5) return f;
    return f % 2 === 0 ? f : f + 1;
  }
  function fmt0(x) { return String(pyRound(x)); }
  function money(x) {
    const s = String(Math.abs(pyRound(x)));
    return (x < 0 ? "-" : "") + s.replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " ₸";
  }
  function plural(n, one, few, many) {
    n = Math.abs(Math.trunc(n));
    let w;
    if (n % 10 === 1 && n % 100 !== 11) w = one;
    else if (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) w = few;
    else w = many;
    return n + " " + w;
  }
  function dur(minutes) {
    minutes = pyRound(minutes);
    if (minutes < 60) return minutes + " мин";
    let h = Math.floor(minutes / 60); const m = minutes % 60;
    if (h < 48) return m ? `${h} ч ${m} мин` : `${h} ч`;
    const d = Math.floor(h / 24); h = h % 24;
    return `${d} дн ${h} ч`;
  }
  function levelOf(s) { return s >= MEDIUM_MAX + 1 ? "высокий" : s >= LOW_MAX + 1 ? "средний" : "низкий"; }
  const pad = (n) => String(n).padStart(2, "0");
  function hhmm(ms) { const d = new Date(ms); return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()); }
  function fmtTs(ms) {
    const d = new Date(ms);
    return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
  }
  function median(arr) {
    const a = Array.from(arr).sort((x, y) => x - y), n = a.length;
    if (!n) return NaN;
    return n % 2 ? a[(n - 1) / 2] : (a[n / 2 - 1] + a[n / 2]) / 2;
  }
  const sum = (arr) => arr.reduce((s, x) => s + x, 0);
  const uniq = (arr) => new Set(arr).size;
  const sortedUniq = (arr) => Array.from(new Set(arr)).sort();

  // ---------------------------------------------------------- загрузка CSV
  function parseTimestamp(s) {
    s = String(s).trim();
    let m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?$/);
    if (m) return Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
    m = s.match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$/);
    if (m) return Date.UTC(+m[3], +m[2] - 1, +m[1], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
    return NaN;
  }
  function toNumber(s) {
    const c = String(s).replace(/\u00a0/g, "").replace(/ /g, "").replace(/₸/g, "").replace(/,/g, ".").trim();
    if (c === "" || !/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(c)) return NaN;
    return parseFloat(c);
  }
  function parseCSV(text) { // простой парсер CSV с кавычками
    const first = text.split(/\r?\n/)[0] || "";
    const sep = (first.split(";").length > first.split(",").length) ? ";" : ",";
    const rows = []; let row = [], cell = "", q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) {
        if (ch === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; }
        else cell += ch;
      } else if (ch === '"') q = true;
      else if (ch === sep) { row.push(cell); cell = ""; }
      else if (ch === "\n" || ch === "\r") {
        if (ch === "\r" && text[i + 1] === "\n") i++;
        row.push(cell); cell = ""; if (row.length > 1 || row[0] !== "") rows.push(row); row = [];
      } else cell += ch;
    }
    if (cell !== "" || row.length) { row.push(cell); if (row.length > 1 || row[0] !== "") rows.push(row); }
    return rows;
  }
  function loadTransactions(text) {
    const res = { rows: null, errors: [], warnings: [], hasLabels: false };
    if (!text || !text.trim()) { res.errors.push("Файл пустой."); return res; }
    if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
    let rows;
    try { rows = parseCSV(text); } catch (e) { res.errors.push("Это не похоже на CSV: " + e); return res; }
    if (!rows.length) { res.errors.push("Файл пустой."); return res; }
    const header = rows[0].map((c) => { const k = String(c).trim().toLowerCase().replace(/ /g, "_"); return ALIASES[k] || k; });
    const missing = REQUIRED.filter((c) => !header.includes(c));
    if (missing.length) {
      res.errors.push("Не хватает колонок: " + missing.join(", "));
      res.errors.push("Нужны колонки: " + REQUIRED.join(", "));
      return res;
    }
    const body = rows.slice(1);
    if (!body.length) { res.errors.push("В файле есть заголовок, но нет ни одной строки."); return res; }
    const idx = Object.fromEntries(header.map((h, i) => [h, i]).reverse());
    const labelCol = LABELS.find((l) => l in idx);
    const out = []; let bad = 0, noAge = 0, dup = 0; const seen = new Set();
    for (const r of body) {
      const g = (c) => (r[idx[c]] === undefined ? "" : String(r[idx[c]]).trim());
      const t = {
        transaction_id: g("transaction_id"), ts: parseTimestamp(g("timestamp")),
        sender_account: g("sender_account"), receiver_account: g("receiver_account"),
        amount: toNumber(g("amount")), channel: g("channel").toLowerCase(), city: g("city"),
        age: toNumber(g("sender_account_age_days")),
      };
      if (isNaN(t.ts) || isNaN(t.amount) || t.amount <= 0 || !t.transaction_id || !t.sender_account || !t.receiver_account) { bad++; continue; }
      if (isNaN(t.age)) noAge++;
      if (seen.has(t.transaction_id)) { dup++; continue; }
      seen.add(t.transaction_id);
      if (labelCol) t.label = ["1", "true", "yes", "да", "suspicious", "fraud"].includes(g(labelCol).toLowerCase()) ? 1 : 0;
      if ("pattern" in idx) t.pattern = g("pattern");
      out.push(t);
    }
    const n0 = body.length;
    if (bad) res.warnings.push(`Пропущено строк с ошибками: ${bad} из ${n0} (неверная дата, пустой счёт или сумма ≤ 0).`);
    if (noAge) res.warnings.push(`У ${noAge} строк нет возраста счёта — признак возраста для них не используется.`);
    if (dup) res.warnings.push(`Повторяющиеся transaction_id: ${dup} — оставлена первая запись.`);
    if (!out.length) { res.errors.push("После проверки не осталось ни одной корректной строки."); return res; }
    out.sort((a, b) => a.ts - b.ts || (a.transaction_id < b.transaction_id ? -1 : a.transaction_id > b.transaction_id ? 1 : 0));
    res.rows = out; res.hasLabels = !!labelCol;
    return res;
  }

  // ---------------------------------------------------------- объединение сигналов
  function combine(signals) {
    const risk = signals.filter((s) => s.kind !== "mitigation");
    let p = 1;
    for (const s of risk) p *= 1 - Math.min(Math.max(s.weight, 0), 0.99);
    let score = 100 * (1 - p);
    if (!risk.some((s) => s.kind === "behavior")) score = Math.min(score, LOW_MAX);
    for (const s of signals) if (s.kind === "mitigation") score *= s.weight;
    score = pyRound(Math.min(Math.max(score, 0), 100));
    const ordered = risk.slice().sort((a, b) =>
      ((a.kind !== "behavior") - (b.kind !== "behavior")) || ((PRIORITY[b.code] || 0) - (PRIORITY[a.code] || 0)) || (b.weight - a.weight));
    const reasons = [], seen = new Set();
    for (const s of ordered) if (!seen.has(s.text)) { reasons.push(s.text); seen.add(s.text); }
    return { score, reasons, mitig: signals.filter((s) => s.kind === "mitigation").map((s) => s.text) };
  }
  function makeAdder(store) { // store: Map, порядок ключей как у defaultdict в Python
    return function add(key, code, w, text, kind) {
      const k = kind || (CONTEXT_CODES.has(code) ? "context" : "behavior");
      if (!store.has(key)) store.set(key, []);
      const list = store.get(key);
      for (const s of list) if (s.code === code) { if (w > s.weight) { s.weight = w; s.text = text; } return; }
      list.push({ code, weight: w, text, kind: k });
    };
  }

  // ---------------------------------------------------------- анализ
  function analyze(rows) {
    const cfg = CONFIG, n = rows.length;
    const amt = rows.map((r) => r.amount), snd = rows.map((r) => r.sender_account), rcv = rows.map((r) => r.receiver_account);
    const chan = rows.map((r) => r.channel), age = rows.map((r) => r.age), ts = rows.map((r) => r.ts);
    const hours = ts.map((t) => new Date(t).getUTCHours());
    const t0 = ts[0];
    const mins = ts.map((t) => (t - t0) / 60000);
    const gm = n ? median(amt) : 1;
    const bigAmount = cfg.big_amount_mult * gm;
    const outBy = new Map(), inBy = new Map();
    for (let i = 0; i < n; i++) {
      if (!outBy.has(snd[i])) outBy.set(snd[i], []); outBy.get(snd[i]).push(i);
      if (!inBy.has(rcv[i])) inBy.set(rcv[i], []); inBy.get(rcv[i]).push(i);
    }
    const sig = new Map();
    const add = makeAdder(sig);
    const touch = (i) => { if (!sig.has(i)) sig.set(i, []); return sig.get(i); };

    // 0. магазины
    const merchants = new Map(), maxSendersWindow = new Map();
    const win = cfg.collector_window_h * 60;
    for (const [acc, idx] of inBy) {
      const t = idx.map((i) => mins[i]);
      let best = 0, j = 0;
      for (let k = 0; k < idx.length; k++) {
        while (t[k] - t[j] > win) j++;
        best = Math.max(best, uniq(idx.slice(j, k + 1).map((i) => snd[i])));
      }
      maxSendersWindow.set(acc, best);
      const u = uniq(idx.map((i) => snd[i]));
      const spanDays = t.length ? (Math.max(...t) - Math.min(...t)) / 1440 : 0;
      const concentrated = best >= cfg.collector_min_senders && best / Math.max(u, 1) >= 0.5;
      if (u >= cfg.merchant_min_senders && spanDays >= cfg.merchant_min_days && !concentrated) merchants.set(acc, u);
    }

    // 1. обычная сумма и всплеск
    const base = new Array(n), baseOwn = new Array(n).fill(false);
    for (const [, idx] of outBy) {
      const a = idx.map((i) => amt[i]);
      idx.forEach((i, pos) => {
        const others = a.filter((_, q) => q !== pos);
        if (others.length >= 3) { base[i] = median(others); baseOwn[i] = true; } else base[i] = gm;
      });
    }
    const ratio = amt.map((a, i) => a / Math.max(base[i], 1));
    const paidBefore = new Set();
    for (let i = 0; i < n; i++) {
      const key = snd[i] + "\u0000" + rcv[i];
      const isNew = !paidBefore.has(key); if (isNew) paidBefore.add(key);
      const r = ratio[i];
      if (r >= cfg.spike_ratio && amt[i] >= 3 * gm) {
        const w = Math.min(W.SPIKE_MAX, W.SPIKE_MIN + 0.12 * Math.log2(r / cfg.spike_ratio));
        const what = baseOwn[i] ? "обычной для этого счёта" : "типичной суммы по базе";
        add(i, "SPIKE", w, `сумма ${money(amt[i])} в ${fmt0(r)} раз выше ${what} (${money(base[i])})`);
        if (r >= cfg.spike_strong_ratio && amt[i] >= bigAmount && !merchants.has(rcv[i]) && isNew)
          add(i, "P2P_NEW", W.P2P_NEW, "крупный разовый перевод частному получателю, которому раньше не платили " +
            "(похоже на схему «переведите на безопасный счёт»)");
      }
      if (amt[i] >= bigAmount) add(i, "BIG", W.BIG, `крупная сумма: в ${fmt0(amt[i] / gm)} раз больше медианы по базе`);
      if (hours[i] >= cfg.night_hours[0] && hours[i] <= cfg.night_hours[1]) add(i, "NIGHT", W.NIGHT, `операция ночью (${hhmm(ts[i])})`);
      if (!isNaN(age[i]) && age[i] < cfg.young_days) add(i, "YOUNG", W.YOUNG, `счёт отправителя открыт всего ${Math.trunc(age[i])} дн. назад`);
    }

    // 2. серии, веерные рассылки
    const fanouts = [];
    const isNight = (i) => hours[i] >= cfg.night_hours[0] && hours[i] <= cfg.night_hours[1];
    function clusters(idx, gap) {
      const res = []; let cur = [idx[0]];
      for (let q = 1; q < idx.length; q++) {
        if (mins[idx[q]] - mins[idx[q - 1]] <= gap) cur.push(idx[q]); else { res.push(cur); cur = [idx[q]]; }
      }
      res.push(cur); return res;
    }
    for (const [acc, idx] of outBy) {
      if (idx.length < cfg.series_min_count) continue;
      for (const cl of clusters(idx, cfg.series_gap_min)) {
        if (cl.length < cfg.series_min_count) continue;
        const span = mins[cl[cl.length - 1]] - mins[cl[0]];
        const receivers = uniq(cl.map((i) => rcv[i]));
        const total = sum(cl.map((i) => amt[i]));
        const nNight = cl.filter(isNight).length;
        const noHistory = idx.length - cl.length === 0 && !(inBy.get(acc) || []).length;
        const ages = cl.map((i) => age[i]).filter((x) => !isNaN(x));
        const accAge = ages.length ? Math.max(...ages) : NaN;
        const isFanout = receivers >= cfg.fanout_min_receivers && span <= cfg.fanout_max_duration_min && total >= 20 * gm;
        const ac = cl.map((i) => amt[i]); const mean = sum(ac) / ac.length;
        const std = Math.sqrt(sum(ac.map((x) => (x - mean) ** 2)) / ac.length);
        const payroll = isFanout && !noHistory && std / Math.max(mean, 1) < 0.05;
        if (isFanout) fanouts.push({ account: acc, tx: cl.slice(), receivers, total, span_min: span, start: ts[cl[0]], dormant: noHistory, payroll_like: payroll });
        for (const i of cl) {
          if (payroll) add(i, "PAYROLL", W.PAYROLL_MULT, `одинаковые суммы по ${money(mean)} многим людям от счёта с обычной историей — похоже на выплату зарплаты или премий`, "mitigation");
          if (isFanout) add(i, "FANOUT", W.FANOUT, `веерная рассылка: ${plural(receivers, "получатель", "получателя", "получателей")} за ${dur(span)}, всего ${money(total)}`);
          else if (nNight >= cfg.series_min_count) add(i, "NIGHT_SERIES", W.NIGHT_SERIES, `ночная серия: ${plural(cl.length, "перевод", "перевода", "переводов")} разным людям за ${dur(span)} (${hhmm(ts[cl[0]])}–${hhmm(ts[cl[cl.length - 1]])})`);
          else {
            let ok = true; for (let q = 1; q < cl.length; q++) if (mins[cl[q]] - mins[cl[q - 1]] > cfg.burst_gap_min) ok = false;
            if (ok) add(i, "BURST", W.BURST, `серия из ${cl.length} переводов за ${dur(span)}`);
          }
          if ((isFanout || nNight >= 3) && noHistory && !isNaN(accAge) && accAge >= cfg.dormant_min_age)
            add(i, "DORMANT", W.DORMANT, `счёт существует ${Math.trunc(accAge)} дн., но других операций в выгрузке нет — внезапная активность (возможен захват аккаунта)`);
        }
      }
    }

    // 3. дробление
    const nearThr = amt.map((a) => { for (const T of cfg.thresholds) if (T * (1 - cfg.structuring_band) <= a && a < T) return T; return 0; });
    for (const [, idx] of outBy) {
      const cand = idx.filter((i) => nearThr[i] > 0);
      for (const i of cand) {
        const same = cand.filter((j) => nearThr[j] === nearThr[i] && Math.abs(mins[j] - mins[i]) <= cfg.structuring_window_h * 60);
        const T = nearThr[i];
        if (same.length >= cfg.structuring_min_count) {
          const span = mins[Math.max(...same)] - mins[Math.min(...same)];
          const one = uniq(same.map((j) => rcv[j])) === 1;
          add(i, "STRUCT_REPEAT", W.STRUCT_REPEAT, `${plural(same.length, "перевод", "перевода", "переводов")} чуть ниже порога ${money(T)} за ${dur(span)}` + (one ? " одному получателю" : "") + " — похоже на дробление суммы");
        } else add(i, "STRUCT_SINGLE", W.STRUCT_SINGLE, `сумма ${money(amt[i])} чуть ниже круглого порога ${money(T)}`);
      }
    }

    // 4. транзит
    const trMin = cfg.transit_min_amount_mult * gm, trWin = cfg.transit_window_h * 60;
    const links = [];
    for (const [acc, ins] of inBy) {
      const outs = outBy.get(acc) || [];
      if (!outs.length) continue;
      for (const i of ins) {
        if (amt[i] < trMin) continue;
        const cands = outs.filter((o) => mins[o] - mins[i] > 0 && mins[o] - mins[i] <= trWin && !merchants.has(rcv[o]));
        if (!cands.length) continue;
        let chosen = null;
        const singles = cands.filter((o) => cfg.transit_min_share <= amt[o] / amt[i] && amt[o] / amt[i] <= cfg.transit_max_share);
        if (singles.length) chosen = [singles[0]];
        else {
          let cum = 0; const pick = [];
          for (const o of cands) {
            if (amt[o] < 0.1 * amt[i]) continue;
            cum += amt[o]; pick.push(o);
            if (cum >= cfg.transit_min_share * amt[i]) { if (cum <= cfg.transit_max_share * amt[i]) chosen = pick; break; }
          }
        }
        if (chosen) {
          const share = sum(chosen.map((o) => amt[o])) / amt[i];
          const delay = mins[chosen[chosen.length - 1]] - mins[i];
          for (const o of chosen) links.push({ in: i, out: o, via: acc, share, delay, n_out: chosen.length });
          const split = chosen.length > 1 ? `разбил на ${plural(chosen.length, "перевод", "перевода", "переводов")} и ` : "";
          add(i, "TRANSIT_IN", W.TRANSIT_IN, `получатель ${split}переслал ${fmt0(share * 100)}% суммы дальше через ${dur(delay)} (транзитный счёт)`);
          for (const o of chosen) add(o, "TRANSIT_OUT", W.TRANSIT_OUT, `отправитель получил ${money(amt[i])} всего за ${dur(mins[o] - mins[i])} до этого и сразу переслал дальше`);
        }
      }
    }

    // 5. цепочки и круги (граф «операция → операция»)
    const nodeOrder = [], succ = new Map(), pred = new Map();
    const addNode = (v) => { if (!succ.has(v)) { succ.set(v, []); pred.set(v, []); nodeOrder.push(v); } };
    for (const l of links) {
      addNode(l.in); addNode(l.out);
      if (!succ.get(l.in).includes(l.out)) { succ.get(l.in).push(l.out); pred.get(l.out).push(l.in); }
    }
    const chains = [], seenNode = new Set();
    for (const v0 of nodeOrder) {
      if (seenNode.has(v0)) continue;
      const comp = [], stack = [v0]; seenNode.add(v0);
      while (stack.length) {
        const v = stack.pop(); comp.push(v);
        for (const w of succ.get(v).concat(pred.get(v))) if (!seenNode.has(w)) { seenNode.add(w); stack.push(w); }
      }
      const topo = comp.slice().sort((a, b) => mins[a] - mins[b] || a - b);
      const depth = new Map();
      for (const v of topo) { const ps = pred.get(v); depth.set(v, ps.length ? Math.max(...ps.map((p) => depth.get(p))) + 1 : 0); }
      const longest = Math.max(...depth.values()) + 1;
      const sources = comp.filter((v) => !pred.get(v).length), sinks = comp.filter((v) => !succ.get(v).length);
      const startAccs = sortedUniq(sources.map((v) => snd[v])), endAccs = sortedUniq(sinks.map((v) => rcv[v]));
      const isCycle = startAccs.some((a) => endAccs.includes(a));
      if (longest < 3 && !isCycle) continue;
      const layers = [startAccs];
      const maxD = Math.max(...depth.values());
      for (let d = 0; d <= maxD; d++) layers.push(sortedUniq(comp.filter((v) => depth.get(v) === d).map((v) => rcv[v])));
      const path = layers.map((l) => (l.length === 1 ? l[0] : "[" + l.join(", ") + "]")).join(" → ");
      const txs = topo;
      const startAmount = sum(sources.map((v) => amt[v])), endAmount = sum(sinks.map((v) => amt[v]));
      const span = mins[txs[txs.length - 1]] - mins[txs[0]];
      const inter = sortedUniq(layers.slice(1, -1).flat());
      chains.push({
        id: chains.length + 1, tx: txs, path, layers, start_accounts: startAccs, end_accounts: endAccs,
        intermediaries: inter, accounts: sortedUniq(layers.flat()), start_amount: startAmount, end_amount: endAmount,
        retained: startAmount ? endAmount / startAmount : 0, span_min: span, start: ts[txs[0]], hops: layers.length - 1,
        is_cycle: isCycle, cashout_atm: sinks.some((v) => chan[v] === "atm"),
      });
    }
    const linkIns = new Set(links.map((l) => l.in));
    for (const ch of chains) {
      for (const v of ch.tx) {
        if (ch.is_cycle) add(v, "CYCLE", W.CYCLE, `деньги вернулись к исходному счёту по кругу: ${ch.path} за ${dur(ch.span_min)}`);
        else add(v, "CHAIN", W.CHAIN, `звено цепочки посредников #${ch.id}: ${ch.path} (${plural(ch.hops, "шаг", "шага", "шагов")} за ${dur(ch.span_min)})`);
      }
      for (const v of ch.tx) if (!linkIns.has(v) && chan[v] === "atm") add(v, "CASHOUT", W.CASHOUT, "обналичивание через банкомат в конце цепочки");
    }

    // 6. счета-сборщики
    const collectors = [];
    for (const [acc, idx] of inBy) {
      if (merchants.has(acc) || (maxSendersWindow.get(acc) || 0) < cfg.collector_min_senders) continue;
      const t = idx.map((i) => mins[i]);
      let best = [0, 0, 0], j = 0;
      for (let k = 0; k < idx.length; k++) {
        while (t[k] - t[j] > win) j++;
        const u = uniq(idx.slice(j, k + 1).map((i) => snd[i]));
        if (u > best[0]) best = [u, j, k];
      }
      const [u, bj, bk] = best;
      const winIdx = idx.slice(bj, bk + 1);
      const wIn = sum(winIdx.map((i) => amt[i]));
      const wStart = mins[winIdx[0]], wEnd = mins[winIdx[winIdx.length - 1]];
      const outs = (outBy.get(acc) || []).filter((o) => wStart < mins[o] && mins[o] <= wEnd + cfg.collector_cashout_h * 60 && amt[o] >= 0.3 * wIn);
      const outSum = outs.length ? sum(outs.map((o) => amt[o])) : 0;
      const biggest = outs.length ? Math.max(...outs.map((o) => amt[o])) : 0;
      const cashout = outSum >= cfg.collector_cashout_share * wIn && biggest >= 0.6 * wIn;
      const sameAmount = uniq(winIdx.map((i) => amt[i])) === 1;
      const span = wEnd - wStart;
      collectors.push({ account: acc, senders: u, tx_in: winIdx, tx_out: cashout ? outs : [], total_in: wIn, total_out: outSum, cashout, span_min: span, same_amount: sameAmount });
      for (const x of winIdx) {
        if (cashout) add(x, "COLLECTOR_IN", W.COLLECTOR_IN, `перевод на счёт-сборщик ${acc}: за ${dur(span)} он получил деньги от ${u} разных людей и вывел ${fmt0(outSum / wIn * 100)}% одной суммой`);
        else add(x, "FAN_IN", W.FAN_IN, `получатель за ${dur(span)} получил переводы от ${u} разных людей` + (sameAmount ? ` одинаковыми суммами по ${money(amt[x])}` : ""));
      }
      if (cashout) for (const o of outs) add(o, "COLLECTOR_OUT", W.COLLECTOR_OUT, `вывод собранных денег: счёт получил ${money(wIn)} от ${u} отправителей и через ${dur(Math.max(mins[o] - wEnd, 0))} перевёл ${money(amt[o])} одной операцией`);
    }

    // 8. смягчение: получатель похож на магазин
    const strong = new Set(["TRANSIT_IN", "TRANSIT_OUT", "CHAIN", "CYCLE", "COLLECTOR_IN", "COLLECTOR_OUT"]);
    for (let i = 0; i < n; i++) {
      if (!merchants.has(rcv[i])) continue;
      const l = touch(i);
      if (!l.some((s) => strong.has(s.code)) && l.length)
        add(i, "MERCHANT", W.MERCHANT_MULT, `счёту ${rcv[i]} платят ${merchants.get(rcv[i])} разных людей в течение месяца — похоже на магазин или сервис, крупная сумма может быть обычной покупкой`, "mitigation");
    }

    // 9. итог по операциям
    const tx = rows.map((r, i) => {
      const c = combine(touch(i));
      const reasons = c.reasons.slice(0, 3);
      return Object.assign({}, r, {
        i, risk_score: c.score, risk_level: levelOf(c.score), reasons,
        reasons_text: reasons.length ? reasons.join("; ") : "явных признаков риска нет",
        mitigations: c.mitig.join("; "), signals: sortedUniq(sig.get(i).map((s) => s.code)),
      });
    });
    const accounts = scoreAccounts(tx, sig, links, chains, collectors, fanouts, merchants);
    const accSet = new Set(snd.concat(rcv));
    const stats = {
      n_tx: n, n_accounts: accSet.size, total: sum(amt), median: gm, period: [ts[0], ts[n - 1]],
      n_high: tx.filter((t) => t.risk_score >= 70).length,
      n_medium: tx.filter((t) => t.risk_score >= 40 && t.risk_score < 70).length,
      merchants,
    };
    for (const ch of chains) ch.tx_ids = ch.tx.map((v) => tx[v].transaction_id);
    return { tx, accounts, chains, links, collectors, fanouts, stats };
  }

  function scoreAccounts(tx, sig, links, chains, collectors, fanouts, merchants) {
    const asig = new Map(); const add = makeAdder(asig);
    const snd = tx.map((t) => t.sender_account), rcv = tx.map((t) => t.receiver_account), amt = tx.map((t) => t.amount);
    const byVia = new Map();
    for (const l of links) { if (!byVia.has(l.via)) byVia.set(l.via, []); byVia.get(l.via).push(l); }
    for (const [acc, ls] of byVia) {
      let best = ls[0]; for (const l of ls) if (amt[l.in] > amt[best.in]) best = l;
      const nIn = new Set(ls.map((l) => l.in)).size;
      add(acc, "TRANSIT", 0.60, `транзитный счёт: получил ${money(amt[best.in])} и через ${dur(best.delay)} переслал ${fmt0(best.share * 100)}% дальше` + (nIn > 1 ? ` (таких случаев: ${nIn})` : ""));
    }
    for (const ch of chains) {
      const label = ch.is_cycle ? "круговой схемы" : "цепочки посредников";
      for (const acc of ch.accounts) {
        if (ch.is_cycle) add(acc, "CYCLE", W.CYCLE, `участник круговой схемы: ${ch.path}`);
        else if (ch.intermediaries.includes(acc)) add(acc, "CHAIN", 0.65, `посредник в цепочке #${ch.id}: ${ch.path}`);
        else if (ch.end_accounts.includes(acc)) add(acc, "CHAIN_END", 0.65, `конечная точка ${label} #${ch.id}: сюда пришли ${money(ch.end_amount)} после ${ch.intermediaries.length} посредников`);
        else if (ch.start_accounts.includes(acc)) add(acc, "CHAIN_START", 0.35, `с этого счёта начинается ${label} #${ch.id} — это может быть жертва или организатор`);
      }
    }
    for (const c of collectors) {
      if (c.cashout) {
        add(c.account, "COLLECTOR", 0.85, `счёт-сборщик: за ${dur(c.span_min)} получил деньги от ${c.senders} разных людей (${money(c.total_in)}) и вывел ${money(c.total_out)}`);
        for (const o of c.tx_out) add(rcv[o], "COLLECTOR_DEST", 0.60, `сюда счёт-сборщик ${c.account} вывел собранные деньги: ${money(amt[o])} одной операцией`);
      } else add(c.account, "FAN_IN", 0.45, `за ${dur(c.span_min)} получил переводы от ${c.senders} разных людей` + (c.same_amount ? " одинаковыми суммами" : "") + ", но деньги дальше не ушли");
    }
    for (const f of fanouts) {
      if (f.payroll_like) add(f.account, "PAYROLL", W.PAYROLL_MULT, "рассылка одинаковых сумм от счёта с обычной историей — похоже на выплату зарплаты", "mitigation");
      add(f.account, "FANOUT", 0.75, `веерная рассылка: ${plural(f.receivers, "получатель", "получателя", "получателей")} за ${dur(f.span_min)}, всего ${money(f.total)}`);
      if (f.dormant) add(f.account, "DORMANT", W.DORMANT, "кроме этой рассылки, у счёта нет операций — внезапная активность (возможен захват аккаунта)");
      for (const i of f.tx) add(rcv[i], "FROM_FANOUT", 0.15, `получил перевод из веерной рассылки счёта ${f.account}`);
    }
    const senderCodes = { NIGHT_SERIES: 0.70, BURST: 0.35, STRUCT_REPEAT: 0.72, SPIKE: null, P2P_NEW: 0.55 };
    for (const [i, sl] of sig) {
      for (const s of sl) {
        if (!(s.code in senderCodes)) continue;
        const w = senderCodes[s.code] !== null ? senderCodes[s.code] : Math.min(s.weight, 0.45);
        let txt = s.text;
        if (s.code === "P2P_NEW") txt = `отправил ${money(amt[i])} новому частному получателю ${rcv[i]} — сумма нетипична для счёта`;
        else if (s.code === "SPIKE") {
          txt = `исходящий перевод ${tx[i].transaction_id}: ${s.text}`;
          if (sl.some((x) => x.code === "MERCHANT")) txt += " — но получатель похож на магазин, возможно это крупная покупка";
        }
        add(snd[i], s.code, w, txt);
        if (s.code === "STRUCT_REPEAT") add(rcv[i], "STRUCT_RECV", 0.45, `получал серию переводов чуть ниже порога от ${snd[i]}`);
        if (s.code === "P2P_NEW") add(rcv[i], "P2P_RECV", 0.30, `получил разовый крупный перевод ${money(amt[i])} от ${snd[i]}, который раньше ему не платил`);
      }
    }
    const ages = new Map();
    for (const t of tx) {
      if (!ages.has(t.sender_account)) ages.set(t.sender_account, NaN);
      if (!isNaN(t.age)) ages.set(t.sender_account, isNaN(ages.get(t.sender_account)) ? t.age : Math.max(ages.get(t.sender_account), t.age));
    }
    for (const acc of Array.from(ages.keys()).sort()) {
      const a = ages.get(acc);
      if (!isNaN(a) && a < CONFIG.young_days) add(acc, "YOUNG", W.YOUNG, `счёт открыт всего ${Math.trunc(a)} дн. назад`);
    }
    for (const [acc, m] of merchants) if ((asig.get(acc) || []).length) add(acc, "MERCHANT", W.MERCHANT_MULT, `похоже на магазин или сервис: ${m} разных плательщиков за месяц`, "mitigation");

    const all = sortedUniq(snd.concat(rcv));
    const agg = new Map(all.map((a) => [a, { n_out: 0, sum_out: 0, n_in: 0, sum_in: 0, senders: new Set() }]));
    for (const t of tx) {
      const s = agg.get(t.sender_account); s.n_out++; s.sum_out += t.amount;
      const r = agg.get(t.receiver_account); r.n_in++; r.sum_in += t.amount; r.senders.add(t.sender_account);
    }
    const rows = all.map((acc) => {
      const c = combine(asig.get(acc) || []);
      const g = agg.get(acc);
      return {
        account: acc, risk_score: c.score, risk_level: levelOf(c.score), reasons: c.reasons.slice(0, 3),
        reasons_text: c.reasons.length ? c.reasons.slice(0, 3).join("; ") : "явных признаков риска нет",
        mitigations: c.mitig.join("; "), signals: sortedUniq((asig.get(acc) || []).map((s) => s.code)),
        age_days: ages.has(acc) ? ages.get(acc) : NaN, is_merchant: merchants.has(acc),
        n_out: g.n_out, sum_out: g.sum_out, n_in: g.n_in, sum_in: g.sum_in, senders: g.senders.size,
      };
    });
    rows.sort((a, b) => b.risk_score - a.risk_score || (a.account < b.account ? -1 : 1));
    return rows;
  }

  function resultsCSV(res) {
    const lines = res.tx.map((t) => [t.transaction_id, t.risk_score]).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    return "transaction_id,risk_score\n" + lines.map((l) => l.join(",")).join("\n") + "\n";
  }

  const api = { CONFIG, W, CODE_TITLES, CUSTOM_CODES, PRIORITY, REQUIRED, loadTransactions, analyze, resultsCSV, money, dur, plural, levelOf, fmtTs, hhmm };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TraceEngine = api;
})(typeof window !== "undefined" ? window : globalThis);
