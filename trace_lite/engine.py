"""TRACE Lite — движок поиска подозрительных операций.

Как считается риск
------------------
Каждое правило выдаёт «сигнал»: вес от 0 до 1 и причину простыми словами.
Сигналы объединяются по формуле noisy-OR:  риск = 1 − Π(1 − вес_i),
то есть каждый следующий признак повышает риск, но не может вывести его за 100.

Сигналы трёх видов:
  * behavior   — поведение денег (цепочки, транзит, серии, дробление, всплеск суммы…);
  * context    — контекст (ночь, возраст счёта, крупная сумма, ML-аномалия);
  * mitigation — смягчающие факторы (получатель похож на магазин).

Этическое правило: если сработал только контекст (ночь, молодой счёт, канал),
риск не может быть выше 39 — такие признаки не бывают единственной причиной.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

LOW_MAX = 39
MEDIUM_MAX = 69

CONFIG = {
    "night_hours": (0, 5),            # 00:00–05:59
    "spike_ratio": 5,                 # во сколько раз сумма выше обычной для счёта
    "spike_strong_ratio": 10,
    "big_amount_mult": 10,            # «крупная сумма» = 10 × медиана по базе
    "series_gap_min": 30,             # переводы с разрывом ≤ 30 мин считаются одной серией
    "series_min_count": 3,
    "burst_gap_min": 15,
    "fanout_min_receivers": 8,
    "fanout_max_duration_min": 120,
    "thresholds": [50_000, 100_000, 200_000, 500_000, 1_000_000, 2_000_000, 5_000_000],
    "structuring_band": 0.02,         # «чуть ниже порога» = до 2% ниже
    "structuring_min_count": 3,
    "structuring_window_h": 48,
    "transit_window_h": 6,
    "transit_min_share": 0.80,
    "transit_max_share": 1.02,
    "transit_min_amount_mult": 3,     # транзит ищем для сумм ≥ 3 × медиана по базе
    "collector_window_h": 48,
    "collector_min_senders": 8,
    "collector_cashout_h": 24,
    "collector_cashout_share": 0.80,
    "merchant_min_senders": 12,
    "merchant_min_days": 10,
    "young_days": 30,
    "dormant_min_age": 180,
    "if_top_share": 0.02,
}

# Веса сигналов. Подобраны так, чтобы один «сильный» поведенческий признак
# давал высокий риск, а слабые — только в сочетании.
W = {
    "SPIKE_MIN": 0.30, "SPIKE_MAX": 0.62,
    "P2P_NEW": 0.60,
    "BIG": 0.15,
    "NIGHT": 0.10,
    "NIGHT_SERIES": 0.70,
    "BURST": 0.35,
    "FANOUT": 0.70,
    "DORMANT": 0.30,
    "STRUCT_SINGLE": 0.15,
    "STRUCT_REPEAT": 0.72,
    "TRANSIT_IN": 0.55,
    "TRANSIT_OUT": 0.55,
    "CHAIN": 0.60,
    "CYCLE": 0.75,
    "CASHOUT": 0.30,
    "YOUNG": 0.12,
    "COLLECTOR_IN": 0.75,
    "COLLECTOR_OUT": 0.85,
    "FAN_IN": 0.45,
    "ML": 0.15,
    "MERCHANT_MULT": 0.80,
    "PAYROLL_MULT": 0.55,
}

CONTEXT_CODES = {"BIG", "NIGHT", "YOUNG", "ML", "FROM_FANOUT"}

# Какие признаки «свои» (их нет в примерах организаторов)
CUSTOM_CODES = {"FANOUT", "DORMANT", "CYCLE", "COLLECTOR_IN", "COLLECTOR_OUT", "P2P_NEW", "CHAIN"}

CODE_TITLES = {
    "SPIKE": "Сумма выше обычной",
    "P2P_NEW": "Крупный перевод новому частному лицу",
    "BIG": "Крупная сумма",
    "NIGHT": "Ночная операция",
    "NIGHT_SERIES": "Ночная серия переводов",
    "BURST": "Серия переводов за минуты",
    "FANOUT": "Веерная рассылка (свой признак)",
    "DORMANT": "Спящий счёт проснулся (свой признак)",
    "STRUCT_SINGLE": "Сумма чуть ниже порога",
    "STRUCT_REPEAT": "Дробление: серия сумм ниже порога",
    "TRANSIT_IN": "Получатель — транзитный счёт",
    "TRANSIT_OUT": "Отправитель — транзитный счёт",
    "CHAIN": "Цепочка посредников",
    "CYCLE": "Деньги ходят по кругу (свой признак)",
    "CASHOUT": "Обналичивание в конце цепочки",
    "YOUNG": "Новый счёт",
    "COLLECTOR_IN": "Перевод на счёт-сборщик (свой признак)",
    "COLLECTOR_OUT": "Вывод с счёта-сборщика (свой признак)",
    "FAN_IN": "Много входящих от разных людей",
    "MERCHANT": "Получатель похож на магазин (снижает риск)",
    "PAYROLL": "Похоже на выплату зарплаты (снижает риск)",
}


# ---------------------------------------------------------------- helpers
def money(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") + " ₸"


def dur(minutes: float) -> str:
    minutes = int(round(minutes))
    if minutes < 60:
        return f"{minutes} мин"
    h, m = divmod(minutes, 60)
    if h < 48:
        return f"{h} ч {m} мин" if m else f"{h} ч"
    d, h = divmod(h, 24)
    return f"{d} дн {h} ч"


def plural(n: int, one: str, few: str, many: str) -> str:
    """Склонение: 1 перевод, 2 перевода, 5 переводов."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        w = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = few
    else:
        w = many
    return f"{n} {w}"


# Порядок показа причин: сначала «картина целиком» (схема), потом детали
PRIORITY = {
    "CYCLE": 100, "CHAIN": 95, "COLLECTOR_OUT": 92, "COLLECTOR_IN": 90, "FANOUT": 88, "NIGHT_SERIES": 86,
    "STRUCT_REPEAT": 85, "TRANSIT_IN": 80, "TRANSIT_OUT": 79, "P2P_NEW": 75, "DORMANT": 72, "FAN_IN": 70,
    "CASHOUT": 65, "SPIKE": 60, "BURST": 50, "STRUCT_SINGLE": 40,
    # счета
    "COLLECTOR": 92, "TRANSIT": 80, "CHAIN_END": 90, "CHAIN_START": 70, "COLLECTOR_DEST": 85,
    "STRUCT_RECV": 60, "P2P_RECV": 55,
}


def level_of(score: float) -> str:
    if score >= MEDIUM_MAX + 1:
        return "высокий"
    if score >= LOW_MAX + 1:
        return "средний"
    return "низкий"


@dataclass
class Signal:
    code: str
    weight: float
    text: str
    kind: str = "behavior"  # behavior | context | mitigation


def combine(signals: list[Signal]) -> tuple[int, list[str], list[str]]:
    """noisy-OR + этическое ограничение + смягчающие факторы."""
    risk_parts = [s for s in signals if s.kind != "mitigation"]
    p = 1.0
    for s in risk_parts:
        p *= 1.0 - min(max(s.weight, 0.0), 0.99)
    score = 100.0 * (1.0 - p)
    has_behavior = any(s.kind == "behavior" for s in risk_parts)
    if not has_behavior:
        score = min(score, LOW_MAX)
    for s in signals:
        if s.kind == "mitigation":
            score *= s.weight
    score = int(round(min(max(score, 0), 100)))
    ordered = sorted(risk_parts, key=lambda s: (s.kind != "behavior", -PRIORITY.get(s.code, 0), -s.weight))
    reasons, seen = [], set()
    for s in ordered:
        if s.text not in seen:
            reasons.append(s.text)
            seen.add(s.text)
    mitig = [s.text for s in signals if s.kind == "mitigation"]
    return score, reasons, mitig


@dataclass
class AnalysisResult:
    tx: pd.DataFrame
    accounts: pd.DataFrame
    chains: list[dict]
    links: list[dict]
    collectors: list[dict]
    fanouts: list[dict]
    stats: dict
    tx_signals: dict = field(default_factory=dict)
    acc_signals: dict = field(default_factory=dict)


# ---------------------------------------------------------------- main
def analyze(df: pd.DataFrame, config: dict | None = None) -> AnalysisResult:
    cfg = {**CONFIG, **(config or {})}
    df = df.sort_values(["timestamp", "transaction_id"]).reset_index(drop=True).copy()
    n = len(df)
    ts = df["timestamp"].to_numpy()
    amt = df["amount"].to_numpy(dtype=float)
    snd = df["sender_account"].to_numpy()
    rcv = df["receiver_account"].to_numpy()
    chan = df["channel"].to_numpy()
    age = df["sender_account_age_days"].to_numpy(dtype=float)
    hours = df["timestamp"].dt.hour.to_numpy()
    minutes_abs = (df["timestamp"] - df["timestamp"].min()).dt.total_seconds().to_numpy() / 60.0

    gm = float(np.median(amt)) if n else 1.0
    big_amount = cfg["big_amount_mult"] * gm

    out_by: dict[str, list[int]] = defaultdict(list)
    in_by: dict[str, list[int]] = defaultdict(list)
    for i in range(n):
        out_by[snd[i]].append(i)
        in_by[rcv[i]].append(i)

    sig: dict[int, list[Signal]] = defaultdict(list)

    def add(i: int, code: str, w: float, text: str, kind: str | None = None):
        k = kind or ("context" if code in CONTEXT_CODES else "behavior")
        # один и тот же код на операции — оставляем сильнейший
        for s in sig[i]:
            if s.code == code:
                if w > s.weight:
                    s.weight, s.text = w, text
                return
        sig[i].append(Signal(code, w, text, k))

    # ---------- 0. «Магазины»: много разных плательщиков, равномерно во времени
    merchants: dict[str, int] = {}
    max_senders_window: dict[str, int] = {}
    win = cfg["collector_window_h"] * 60
    for acc, idx in in_by.items():
        senders = snd[idx]
        t = minutes_abs[idx]
        best, j = 0, 0
        for k in range(len(idx)):
            while t[k] - t[j] > win:
                j += 1
            best = max(best, len(set(senders[j : k + 1])))
        max_senders_window[acc] = best
        uniq = len(set(senders))
        span_days = (t.max() - t.min()) / 1440 if len(t) else 0
        # магазин: много плательщиков, и они распределены по месяцу, а не собраны за пару дней
        concentrated = best >= cfg["collector_min_senders"] and best / max(uniq, 1) >= 0.5
        if (
            uniq >= cfg["merchant_min_senders"]
            and span_days >= cfg["merchant_min_days"]
            and not concentrated
        ):
            merchants[acc] = uniq

    # ---------- 1. Обычная сумма для счёта и всплеск
    base = np.empty(n)
    base_is_own = np.zeros(n, dtype=bool)
    for acc, idx in out_by.items():
        a = amt[idx]
        for pos, i in enumerate(idx):
            others = np.delete(a, pos)
            if len(others) >= 3:
                base[i] = float(np.median(others))
                base_is_own[i] = True
            else:
                base[i] = gm
    ratio = amt / np.maximum(base, 1.0)

    paid_before: dict[tuple[str, str], float] = {}
    for i in range(n):
        key = (snd[i], rcv[i])
        first_time = paid_before.get(key)
        is_new_pair = first_time is None
        if is_new_pair:
            paid_before[key] = minutes_abs[i]
        r = ratio[i]
        if r >= cfg["spike_ratio"] and amt[i] >= 3 * gm:
            w = min(W["SPIKE_MAX"], W["SPIKE_MIN"] + 0.12 * math.log2(r / cfg["spike_ratio"]))
            what = "обычной для этого счёта" if base_is_own[i] else "типичной суммы по базе"
            add(i, "SPIKE", w, f"сумма {money(amt[i])} в {r:.0f} раз выше {what} ({money(base[i])})")
            if (
                r >= cfg["spike_strong_ratio"]
                and amt[i] >= big_amount
                and rcv[i] not in merchants
                and is_new_pair
            ):
                add(i, "P2P_NEW", W["P2P_NEW"],
                    "крупный разовый перевод частному получателю, которому раньше не платили "
                    "(похоже на схему «переведите на безопасный счёт»)")
        if amt[i] >= big_amount:
            add(i, "BIG", W["BIG"], f"крупная сумма: в {amt[i] / gm:.0f} раз больше медианы по базе")
        if cfg["night_hours"][0] <= hours[i] <= cfg["night_hours"][1]:
            add(i, "NIGHT", W["NIGHT"], f"операция ночью ({pd.Timestamp(ts[i]):%H:%M})")
        if not np.isnan(age[i]) and age[i] < cfg["young_days"]:
            add(i, "YOUNG", W["YOUNG"], f"счёт отправителя открыт всего {int(age[i])} дн. назад")

    # ---------- 2. Серии, ночные серии, веерные рассылки, спящие счета
    fanouts: list[dict] = []

    def clusters(idx: list[int], gap: float) -> list[list[int]]:
        res, cur = [], [idx[0]]
        for a, b in zip(idx, idx[1:]):
            if minutes_abs[b] - minutes_abs[a] <= gap:
                cur.append(b)
            else:
                res.append(cur)
                cur = [b]
        res.append(cur)
        return res

    for acc, idx in out_by.items():
        if len(idx) < cfg["series_min_count"]:
            continue
        for cl in clusters(idx, cfg["series_gap_min"]):
            if len(cl) < cfg["series_min_count"]:
                continue
            t0, t1 = minutes_abs[cl[0]], minutes_abs[cl[-1]]
            span = t1 - t0
            receivers = set(rcv[cl])
            total = float(amt[cl].sum())
            n_night = sum(cfg["night_hours"][0] <= hours[i] <= cfg["night_hours"][1] for i in cl)
            others_out = len(idx) - len(cl)
            no_history = others_out == 0 and len(in_by.get(acc, [])) == 0
            acc_age = np.nanmax(age[cl]) if not np.all(np.isnan(age[cl])) else np.nan
            is_fanout = (
                len(receivers) >= cfg["fanout_min_receivers"]
                and span <= cfg["fanout_max_duration_min"]
                and total >= 20 * gm
            )
            amounts_cl = amt[cl]
            payroll_like = (
                is_fanout and not no_history
                and float(np.std(amounts_cl)) / max(float(np.mean(amounts_cl)), 1.0) < 0.05
            )
            if is_fanout:
                fanouts.append({"account": acc, "tx": [int(i) for i in cl], "receivers": len(receivers),
                                "total": total, "span_min": span,
                                "start": pd.Timestamp(ts[cl[0]]), "dormant": bool(no_history),
                                "payroll_like": bool(payroll_like)})
            for i in cl:
                if payroll_like:
                    add(i, "PAYROLL", W["PAYROLL_MULT"],
                        f"одинаковые суммы по {money(amounts_cl.mean())} многим людям от счёта с обычной историей — "
                        "похоже на выплату зарплаты или премий", kind="mitigation")
                if is_fanout:
                    add(i, "FANOUT", W["FANOUT"],
                        f"веерная рассылка: {plural(len(receivers), 'получатель', 'получателя', 'получателей')} "
                        f"за {dur(span)}, всего {money(total)}")
                elif n_night >= cfg["series_min_count"]:
                    add(i, "NIGHT_SERIES", W["NIGHT_SERIES"],
                        f"ночная серия: {plural(len(cl), 'перевод', 'перевода', 'переводов')} разным людям за {dur(span)} "
                        f"({pd.Timestamp(ts[cl[0]]):%H:%M}–{pd.Timestamp(ts[cl[-1]]):%H:%M})")
                else:
                    gaps_ok = all(minutes_abs[b] - minutes_abs[a] <= cfg["burst_gap_min"] for a, b in zip(cl, cl[1:]))
                    if gaps_ok:
                        add(i, "BURST", W["BURST"], f"серия из {len(cl)} переводов за {dur(span)}")
                if (is_fanout or n_night >= 3) and no_history and not np.isnan(acc_age) and acc_age >= cfg["dormant_min_age"]:
                    add(i, "DORMANT", W["DORMANT"],
                        f"счёт существует {int(acc_age)} дн., но других операций в выгрузке нет — "
                        "внезапная активность (возможен захват аккаунта)")

    # ---------- 3. Дробление: суммы чуть ниже порога
    band = cfg["structuring_band"]
    near_thr = np.full(n, 0.0)
    for i in range(n):
        for T in cfg["thresholds"]:
            if T * (1 - band) <= amt[i] < T:
                near_thr[i] = T
                break
    for acc, idx in out_by.items():
        cand = [i for i in idx if near_thr[i] > 0]
        for i in cand:
            same = [j for j in cand if near_thr[j] == near_thr[i]
                    and abs(minutes_abs[j] - minutes_abs[i]) <= cfg["structuring_window_h"] * 60]
            T = near_thr[i]
            if len(same) >= cfg["structuring_min_count"]:
                span = minutes_abs[max(same)] - minutes_abs[min(same)]
                one = len(set(rcv[same])) == 1
                add(i, "STRUCT_REPEAT", W["STRUCT_REPEAT"],
                    f"{plural(len(same), 'перевод', 'перевода', 'переводов')} чуть ниже порога {money(T)} за {dur(span)}"
                    + (" одному получателю" if one else "") + " — похоже на дробление суммы")
            else:
                add(i, "STRUCT_SINGLE", W["STRUCT_SINGLE"], f"сумма {money(amt[i])} чуть ниже круглого порога {money(T)}")

    # ---------- 4. Транзит: деньги пришли и почти полностью ушли дальше
    tr_min = cfg["transit_min_amount_mult"] * gm
    tr_win = cfg["transit_window_h"] * 60
    links: list[dict] = []
    for acc, ins in in_by.items():
        outs = out_by.get(acc, [])
        if not outs:
            continue
        for i in ins:
            if amt[i] < tr_min:
                continue
            # оплата в магазин — это трата, а не транзит
            cands = [o for o in outs if 0 < minutes_abs[o] - minutes_abs[i] <= tr_win and rcv[o] not in merchants]
            if not cands:
                continue
            chosen = None
            singles = [o for o in cands if cfg["transit_min_share"] <= amt[o] / amt[i] <= cfg["transit_max_share"]]
            if singles:
                chosen = [singles[0]]
            else:
                cum, pick = 0.0, []
                for o in cands:
                    if amt[o] < 0.1 * amt[i]:
                        continue  # мелкие бытовые платежи не считаем частью транзита
                    cum += amt[o]
                    pick.append(o)
                    if cum >= cfg["transit_min_share"] * amt[i]:
                        if cum <= cfg["transit_max_share"] * amt[i]:
                            chosen = pick
                        break
            if chosen:
                share = float(amt[chosen].sum() / amt[i])
                delay = float(minutes_abs[chosen[-1]] - minutes_abs[i])
                for o in chosen:
                    links.append({"in": int(i), "out": int(o), "via": acc, "share": share, "delay": delay,
                                  "n_out": len(chosen)})
                split = f"разбил на {plural(len(chosen), 'перевод', 'перевода', 'переводов')} и " if len(chosen) > 1 else ""
                add(i, "TRANSIT_IN", W["TRANSIT_IN"],
                    f"получатель {split}переслал {share * 100:.0f}% суммы дальше через {dur(delay)} (транзитный счёт)")
                for o in chosen:
                    d = float(minutes_abs[o] - minutes_abs[i])
                    add(o, "TRANSIT_OUT", W["TRANSIT_OUT"],
                        f"отправитель получил {money(amt[i])} всего за {dur(d)} до этого и сразу переслал дальше")

    # ---------- 5. Цепочки посредников и круговые схемы (по графу «операция → операция»)
    import networkx as nx

    flow = nx.DiGraph()
    for l in links:
        flow.add_edge(l["in"], l["out"])
    chains: list[dict] = []
    for comp in nx.weakly_connected_components(flow):
        sub = flow.subgraph(comp)
        longest = nx.dag_longest_path_length(sub) + 1 if nx.is_directed_acyclic_graph(sub) else len(comp)
        sources = [v for v in sub if sub.in_degree(v) == 0]
        sinks = [v for v in sub if sub.out_degree(v) == 0]
        start_accs = sorted(set(snd[sources]))
        end_accs = sorted(set(rcv[sinks]))
        is_cycle = bool(set(start_accs) & set(end_accs))
        if longest < 3 and not is_cycle:
            continue
        # слои счетов для красивой записи пути
        depth = {}
        for v in nx.topological_sort(sub):
            preds = list(sub.predecessors(v))
            depth[v] = 0 if not preds else max(depth[p] for p in preds) + 1
        layers: list[list[str]] = [start_accs]
        for d in range(max(depth.values()) + 1):
            layer = sorted({rcv[v] for v in sub if depth[v] == d})
            layers.append(layer)
        path_txt = " → ".join(l[0] if len(l) == 1 else "[" + ", ".join(l) + "]" for l in layers)
        txs = sorted(comp, key=lambda v: minutes_abs[v])
        start_amount = float(amt[sources].sum())
        end_amount = float(amt[sinks].sum())
        span = float(minutes_abs[txs[-1]] - minutes_abs[txs[0]])
        intermediaries = sorted({a for l in layers[1:-1] for a in l})
        cashout = [int(v) for v in sinks if chan[v] == "atm"]
        chains.append({
            "id": len(chains) + 1,
            "tx": [int(v) for v in txs],
            "path": path_txt,
            "layers": layers,
            "start_accounts": start_accs,
            "end_accounts": end_accs,
            "intermediaries": intermediaries,
            "accounts": sorted({a for l in layers for a in l}),
            "start_amount": start_amount,
            "end_amount": end_amount,
            "retained": end_amount / start_amount if start_amount else 0,
            "span_min": span,
            "start": pd.Timestamp(ts[txs[0]]),
            "hops": len(layers) - 1,
            "is_cycle": is_cycle,
            "cashout_atm": bool(cashout),
        })
    for ch in chains:
        for v in ch["tx"]:
            if ch["is_cycle"]:
                add(v, "CYCLE", W["CYCLE"],
                    f"деньги вернулись к исходному счёту по кругу: {ch['path']} за {dur(ch['span_min'])}")
            else:
                add(v, "CHAIN", W["CHAIN"],
                    f"звено цепочки посредников #{ch['id']}: {ch['path']} "
                    f"({plural(ch['hops'], 'шаг', 'шага', 'шагов')} за {dur(ch['span_min'])})")
        sinks = [v for v in ch["tx"] if v not in {l["in"] for l in links}]
        for v in sinks:
            if chan[v] == "atm":
                add(v, "CASHOUT", W["CASHOUT"], "обналичивание через банкомат в конце цепочки")

    # ---------- 6. Счета-сборщики: много входящих от разных людей → вывод одной суммой
    collectors: list[dict] = []
    for acc, idx in in_by.items():
        if acc in merchants or max_senders_window.get(acc, 0) < cfg["collector_min_senders"]:
            continue
        t = minutes_abs[idx]
        best = (0, 0, 0)
        j = 0
        for k in range(len(idx)):
            while t[k] - t[j] > win:
                j += 1
            u = len(set(snd[idx[j : k + 1]]))
            if u > best[0]:
                best = (u, j, k)
        u, j, k = best
        win_idx = idx[j : k + 1]
        w_in = float(amt[win_idx].sum())
        w_start, w_end = minutes_abs[win_idx[0]], minutes_abs[win_idx[-1]]
        outs = [o for o in out_by.get(acc, [])
                if w_start < minutes_abs[o] <= w_end + cfg["collector_cashout_h"] * 60 and amt[o] >= 0.3 * w_in]
        out_sum = float(amt[outs].sum()) if outs else 0.0
        # «вывод одной суммой»: крупнейший перевод ≥ 60% собранного, а всего ушло ≥ 80%
        biggest = float(amt[outs].max()) if outs else 0.0
        cashout = out_sum >= cfg["collector_cashout_share"] * w_in and biggest >= 0.6 * w_in
        same_amount = len(set(amt[win_idx])) == 1
        span = w_end - w_start
        collectors.append({"account": acc, "senders": u, "tx_in": [int(x) for x in win_idx],
                           "tx_out": [int(x) for x in outs] if cashout else [], "total_in": w_in, "total_out": out_sum,
                           "cashout": bool(cashout), "span_min": span, "same_amount": same_amount})
        for x in win_idx:
            if cashout:
                add(x, "COLLECTOR_IN", W["COLLECTOR_IN"],
                    f"перевод на счёт-сборщик {acc}: за {dur(span)} он получил деньги от {u} разных людей "
                    f"и вывел {out_sum / w_in * 100:.0f}% одной суммой")
            else:
                extra = f" одинаковыми суммами по {money(amt[x])}" if same_amount else ""
                add(x, "FAN_IN", W["FAN_IN"],
                    f"получатель за {dur(span)} получил переводы от {u} разных людей{extra}")
        for o in (outs if cashout else []):
            delay = minutes_abs[o] - w_end
            add(o, "COLLECTOR_OUT", W["COLLECTOR_OUT"],
                f"вывод собранных денег: счёт получил {money(w_in)} от {u} отправителей "
                f"и через {dur(max(delay, 0))} перевёл {money(amt[o])} одной операцией")

    # ---------- 7. ML: Isolation Forest — отдельная подсказка (колонка ml_anomaly), в риск-скор НЕ входит,
    #            чтобы оценки были одинаковыми на любом компьютере и в веб-версии
    if_score = np.zeros(n)
    try:
        from sklearn.ensemble import IsolationForest

        out_cnt = pd.Series(snd).map({k: len(v) for k, v in out_by.items()}).to_numpy()
        in_uniq = pd.Series(rcv).map({k: len(set(snd[v])) for k, v in in_by.items()}).to_numpy()
        X = np.column_stack([
            np.log1p(amt),
            np.log1p(ratio),
            np.sin(2 * np.pi * hours / 24), np.cos(2 * np.pi * hours / 24),
            np.log1p(np.nan_to_num(age, nan=np.nanmedian(age) if n else 0)),
            np.log1p(out_cnt), np.log1p(in_uniq),
            (chan == "web").astype(float), (chan == "atm").astype(float),
        ])
        if n >= 50:
            model = IsolationForest(n_estimators=200, random_state=42, contamination="auto")
            model.fit(X)
            raw = -model.score_samples(X)
            if_score = (raw - raw.min()) / (raw.max() - raw.min() + 1e-9)
    except Exception:  # noqa: BLE001 — ML необязателен
        pass

    # ---------- 8. Смягчающий фактор: получатель похож на магазин
    strong_flow = {"TRANSIT_IN", "TRANSIT_OUT", "CHAIN", "CYCLE", "COLLECTOR_IN", "COLLECTOR_OUT"}
    for i in range(n):
        if rcv[i] in merchants and not any(s.code in strong_flow for s in sig[i]) and sig[i]:
            add(i, "MERCHANT", W["MERCHANT_MULT"],
                f"счёту {rcv[i]} платят {merchants[rcv[i]]} разных людей в течение месяца — "
                "похоже на магазин или сервис, крупная сумма может быть обычной покупкой", kind="mitigation")

    # ---------- 9. Итог по операциям
    scores, reasons_all, mitig_all, codes_all = [], [], [], []
    for i in range(n):
        s, r, m = combine(sig[i])
        scores.append(s)
        reasons_all.append(r[:3])
        mitig_all.append(m)
        codes_all.append(sorted({x.code for x in sig[i]}))
    out = df.copy()
    out["risk_score"] = scores
    out["risk_level"] = [level_of(s) for s in scores]
    out["reasons"] = reasons_all
    out["reasons_text"] = ["; ".join(r) if r else "явных признаков риска нет" for r in reasons_all]
    out["mitigations"] = ["; ".join(m) for m in mitig_all]
    out["signals"] = [", ".join(c) for c in codes_all]
    out["ml_anomaly"] = np.round(if_score, 3)

    accounts, acc_signals = _score_accounts(out, sig, links, chains, collectors, fanouts, merchants, cfg)

    stats = {
        "n_tx": n,
        "n_accounts": int(len(set(snd) | set(rcv))),
        "total": float(amt.sum()),
        "median": gm,
        "period": (pd.Timestamp(ts[0]), pd.Timestamp(ts[-1])) if n else (None, None),
        "n_high": int((out["risk_score"] >= 70).sum()),
        "n_medium": int(((out["risk_score"] >= 40) & (out["risk_score"] < 70)).sum()),
        "merchants": merchants,
    }
    for ch in chains:
        ch["tx_ids"] = [out.at[v, "transaction_id"] for v in ch["tx"]]
    for c in collectors:
        c["tx_in_ids"] = [out.at[v, "transaction_id"] for v in c["tx_in"]]
        c["tx_out_ids"] = [out.at[v, "transaction_id"] for v in c["tx_out"]]
    for f in fanouts:
        f["tx_ids"] = [out.at[v, "transaction_id"] for v in f["tx"]]
    return AnalysisResult(out, accounts, chains, links, collectors, fanouts, stats, dict(sig), acc_signals)


# ---------------------------------------------------------------- accounts
def _score_accounts(tx, sig, links, chains, collectors, fanouts, merchants, cfg):
    asig: dict[str, list[Signal]] = defaultdict(list)

    def add(acc, code, w, text, kind=None):
        k = kind or ("context" if code in CONTEXT_CODES else "behavior")
        for s in asig[acc]:
            if s.code == code:
                if w > s.weight:
                    s.weight, s.text = w, text
                return
        asig[acc].append(Signal(code, w, text, k))

    snd = tx["sender_account"].to_numpy()
    rcv = tx["receiver_account"].to_numpy()
    amt = tx["amount"].to_numpy(dtype=float)

    # транзит
    by_via = defaultdict(list)
    for l in links:
        by_via[l["via"]].append(l)
    for acc, ls in by_via.items():
        best = max(ls, key=lambda l: amt[l["in"]])
        n_in = len({l["in"] for l in ls})
        add(acc, "TRANSIT", 0.60,
            f"транзитный счёт: получил {money(amt[best['in']])} и через {dur(best['delay'])} "
            f"переслал {best['share'] * 100:.0f}% дальше" + (f" (таких случаев: {n_in})" if n_in > 1 else ""))

    for ch in chains:
        label = "круговой схемы" if ch["is_cycle"] else "цепочки посредников"
        for acc in ch["accounts"]:
            if ch["is_cycle"]:
                add(acc, "CYCLE", W["CYCLE"], f"участник круговой схемы: {ch['path']}")
            elif acc in ch["intermediaries"]:
                add(acc, "CHAIN", 0.65, f"посредник в цепочке #{ch['id']}: {ch['path']}")
            elif acc in ch["end_accounts"]:
                add(acc, "CHAIN_END", 0.65,
                    f"конечная точка {label} #{ch['id']}: сюда пришли {money(ch['end_amount'])} "
                    f"после {len(ch['intermediaries'])} посредников")
            elif acc in ch["start_accounts"]:
                add(acc, "CHAIN_START", 0.35,
                    f"с этого счёта начинается {label} #{ch['id']} — это может быть жертва или организатор")

    for c in collectors:
        if c["cashout"]:
            add(c["account"], "COLLECTOR", 0.85,
                f"счёт-сборщик: за {dur(c['span_min'])} получил деньги от {c['senders']} разных людей "
                f"({money(c['total_in'])}) и вывел {money(c['total_out'])}")
            for o in c["tx_out"]:
                add(rcv[o], "COLLECTOR_DEST", 0.60,
                    f"сюда счёт-сборщик {c['account']} вывел собранные деньги: {money(amt[o])} одной операцией")
        else:
            add(c["account"], "FAN_IN", 0.45,
                f"за {dur(c['span_min'])} получил переводы от {c['senders']} разных людей"
                + (" одинаковыми суммами" if c["same_amount"] else "") + ", но деньги дальше не ушли")

    for f in fanouts:
        if f.get("payroll_like"):
            add(f["account"], "PAYROLL", W["PAYROLL_MULT"],
                "рассылка одинаковых сумм от счёта с обычной историей — похоже на выплату зарплаты", kind="mitigation")
        add(f["account"], "FANOUT", 0.75,
            f"веерная рассылка: {plural(f['receivers'], 'получатель', 'получателя', 'получателей')} "
            f"за {dur(f['span_min'])}, всего {money(f['total'])}")
        if f["dormant"]:
            add(f["account"], "DORMANT", W["DORMANT"],
                "кроме этой рассылки, у счёта нет операций — внезапная активность (возможен захват аккаунта)")
        for i in f["tx"]:
            add(rcv[i], "FROM_FANOUT", 0.15, f"получил перевод из веерной рассылки счёта {f['account']}")

    # признаки отправителя из операций
    sender_codes = {"NIGHT_SERIES": 0.70, "BURST": 0.35, "STRUCT_REPEAT": 0.72, "SPIKE": None, "P2P_NEW": 0.55}
    for i, sl in sig.items():
        for s in sl:
            if s.code in sender_codes:
                w = sender_codes[s.code] if sender_codes[s.code] is not None else min(s.weight, 0.45)
                txt = s.text
                if s.code == "P2P_NEW":
                    txt = f"отправил {money(amt[i])} новому частному получателю {rcv[i]} — сумма нетипична для счёта"
                elif s.code == "SPIKE":
                    txt = f"исходящий перевод {tx.at[i, 'transaction_id']}: {s.text}"
                    if any(x.code == "MERCHANT" for x in sl):
                        txt += " — но получатель похож на магазин, возможно это крупная покупка"
                add(snd[i], s.code, w, txt)
                if s.code == "STRUCT_REPEAT":
                    add(rcv[i], "STRUCT_RECV", 0.45, f"получал серию переводов чуть ниже порога от {snd[i]}")
                if s.code == "P2P_NEW":
                    add(rcv[i], "P2P_RECV", 0.30,
                        f"получил разовый крупный перевод {money(amt[i])} от {snd[i]}, который раньше ему не платил")

    # возраст счёта (только контекст)
    ages = tx.groupby("sender_account")["sender_account_age_days"].max()
    for acc, a in ages.items():
        if pd.notna(a) and a < cfg["young_days"]:
            add(acc, "YOUNG", W["YOUNG"], f"счёт открыт всего {int(a)} дн. назад")

    for acc, m in merchants.items():
        if asig.get(acc):
            add(acc, "MERCHANT", W["MERCHANT_MULT"],
                f"похоже на магазин или сервис: {m} разных плательщиков за месяц", kind="mitigation")

    out_g = tx.groupby("sender_account").agg(n_out=("amount", "size"), sum_out=("amount", "sum"),
                                             max_tx_score_out=("risk_score", "max"))
    in_g = tx.groupby("receiver_account").agg(n_in=("amount", "size"), sum_in=("amount", "sum"),
                                              senders=("sender_account", "nunique"),
                                              max_tx_score_in=("risk_score", "max"))
    all_acc = sorted(set(snd) | set(rcv))
    rows = []
    for acc in all_acc:
        s, r, m = combine(asig.get(acc, []))
        rows.append({
            "account": acc,
            "risk_score": s,
            "risk_level": level_of(s),
            "reasons": r[:3],
            "reasons_text": "; ".join(r[:3]) if r else "явных признаков риска нет",
            "mitigations": "; ".join(m),
            "signals": ", ".join(sorted({x.code for x in asig.get(acc, [])})),
            "age_days": ages.get(acc, np.nan),
            "is_merchant": acc in merchants,
        })
    acc_df = pd.DataFrame(rows).set_index("account")
    acc_df = acc_df.join(out_g).join(in_g)
    for c in ["n_out", "n_in", "senders"]:
        acc_df[c] = acc_df[c].fillna(0).astype(int)
    for c in ["sum_out", "sum_in"]:
        acc_df[c] = acc_df[c].fillna(0.0)
    acc_df = acc_df.drop(columns=["max_tx_score_out", "max_tx_score_in"]).reset_index()
    acc_df = acc_df.sort_values(["risk_score", "account"], ascending=[False, True]).reset_index(drop=True)
    return acc_df, dict(asig)


def results_frame(res: AnalysisResult) -> pd.DataFrame:
    """Ровно то, что кладётся в results.csv: transaction_id, risk_score в исходном порядке ID."""
    return (res.tx[["transaction_id", "risk_score"]]
            .sort_values("transaction_id").reset_index(drop=True))
