"""Генератор синтетических транзакций с разметкой.

Зачем: у участников нет разметки жюри. Чтобы честно проверить правила (и посчитать precision/recall),
мы генерируем новые вымышленные данные, где известно, какая операция подозрительная.
Каждый запуск с другим seed даёт другие счета, суммы и время — так видно, что правила
работают не только на демо-файле.

В данные специально добавлены «ловушки» (label = 0), на которых простые правила ошибаются:
крупная покупка в магазине, сбор денег на подарок, выплата зарплаты, новые счета с обычными тратами,
одиночные ночные операции.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CITIES = ["Актобе", "Астана", "Алматы", "Караганда", "Атырау", "Шымкент", "Уральск"]
CITY_P = [0.3, 0.24, 0.18, 0.09, 0.07, 0.07, 0.05]
CHANNELS = ["mobile", "card", "web", "atm"]
CHANNEL_P = [0.5, 0.27, 0.16, 0.07]


def generate(seed: int = 1, n_normal: int = 850, days: int = 30, start: str = "2026-12-01") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp(start)
    rows: list[dict] = []
    next_id = [1]

    def new_acc() -> str:
        a = f"ACC{next_id[0]:04d}"
        next_id[0] += 1
        return a

    # --- обычные клиенты и магазины
    people = [new_acc() for _ in range(190)]
    merchants = [new_acc() for _ in range(14)]
    age0 = {a: int(rng.integers(60, 2500)) for a in people}
    for a in rng.choice(people, 8, replace=False):  # новые, но честные клиенты (ловушка)
        age0[a] = int(rng.integers(1, 25))
    typical = {a: float(np.exp(rng.normal(np.log(9000), 0.55))) for a in people}
    home = {a: rng.choice(CITIES, p=CITY_P) for a in people}
    friends = {a: list(rng.choice(people, 4, replace=False)) for a in people}

    def ts_day(day: float, hour_lo=7, hour_hi=23) -> pd.Timestamp:
        h = rng.uniform(hour_lo, hour_hi)
        return t0 + pd.Timedelta(days=int(day)) + pd.Timedelta(hours=h)

    def add(ts, s, r, amount, channel=None, city=None, age=None, label=0, pattern="normal"):
        age_v = age if age is not None else age0.get(s, int(rng.integers(200, 2500)))
        age_v = int(age_v + (ts - t0).days)
        rows.append({"timestamp": ts.floor("s"), "sender_account": s, "receiver_account": r,
                     "amount": int(round(amount)), "channel": channel or rng.choice(CHANNELS, p=CHANNEL_P),
                     "city": city or home.get(s, rng.choice(CITIES, p=CITY_P)),
                     "sender_account_age_days": age_v, "label": label, "pattern": pattern})

    def rnd_amount(a):
        x = typical[a] * np.exp(rng.normal(0, 0.45))
        return round(x, -1) if rng.random() < 0.6 else round(x, -2) or 500

    for _ in range(n_normal):
        s = rng.choice(people)
        day = rng.uniform(0, days)
        night = rng.random() < 0.03  # одиночная ночная операция — ловушка
        ts = ts_day(day, 0, 5) if night else ts_day(day)
        if rng.random() < 0.55:
            r = rng.choice(merchants)
        else:
            r = rng.choice(friends[s]) if rng.random() < 0.7 else rng.choice(people)
            if r == s:
                continue
        add(ts, s, r, rnd_amount(s), pattern="normal")

    def fresh_people(k):
        return list(rng.choice(people, k, replace=False))

    # --- подозрительные схемы (label = 1)
    for _ in range(2):  # веерная рассылка со «спящего» счёта
        s = new_acc()
        ts = ts_day(rng.uniform(1, days - 1), 9, 12)
        for r in fresh_people(int(rng.integers(9, 17))):
            ts = ts + pd.Timedelta(minutes=float(rng.uniform(0.5, 7)))
            add(ts, s, r, round(rng.uniform(140_000, 410_000), -3), "web", age=int(rng.integers(800, 3000)),
                label=1, pattern="fanout")

    for _ in range(3):  # ночная серия
        s = rng.choice(people)
        ts = t0 + pd.Timedelta(days=int(rng.integers(1, days - 1)), hours=float(rng.uniform(2.5, 3.6)))
        for r in fresh_people(5):
            ts = ts + pd.Timedelta(minutes=float(rng.uniform(1, 5)))
            add(ts, s, r, round(rng.uniform(20_000, 150_000), -2), "mobile", label=1, pattern="night_series")

    for T in (50_000, 100_000, 50_000):  # дробление
        s, r = fresh_people(2)
        ts = ts_day(rng.uniform(1, days - 1), 10, 13)
        for _ in range(int(rng.integers(4, 7))):
            ts = ts + pd.Timedelta(minutes=float(rng.uniform(20, 70)))
            add(ts, s, r, T - 100 * int(rng.integers(1, 8)), "mobile", label=1, pattern="structuring")

    for _ in range(4):  # цепочка дропов
        s = rng.choice(people)
        amount = round(rng.uniform(400_000, 800_000), -3)
        ts = ts_day(rng.uniform(1, days - 1), 10, 19)
        hops = int(rng.integers(3, 6))
        cur = s
        for h in range(hops):
            nxt = new_acc()
            age = None if cur == s else int(rng.integers(5, 30))
            ch = "atm" if (h == hops - 1 and rng.random() < 0.7) else "mobile"
            add(ts, cur, nxt, amount, ch, age=age, label=1, pattern="chain")
            amount = round(amount * rng.uniform(0.94, 0.975), -2)
            ts = ts + pd.Timedelta(minutes=float(rng.uniform(10, 35)))
            cur = nxt

    # «ромб»: деньги разделились на 3 счёта и снова сошлись
    s = rng.choice(people)
    hub, merge = new_acc(), new_acc()
    mids = [new_acc() for _ in range(3)]
    ts = ts_day(rng.uniform(1, days - 1), 10, 17)
    total = round(rng.uniform(700_000, 950_000), -3)
    add(ts, s, hub, total, "web", label=1, pattern="diamond")
    parts = rng.dirichlet([5, 5, 5]) * total * 0.97
    for m, p in zip(mids, parts):
        ts = ts + pd.Timedelta(minutes=float(rng.uniform(4, 9)))
        add(ts, hub, m, round(p, -3), "mobile", age=int(rng.integers(10, 30)), label=1, pattern="diamond")
    for m, p in zip(mids, parts):
        ts = ts + pd.Timedelta(minutes=float(rng.uniform(2, 8)))
        add(ts, m, merge, round(p * 0.97, -2), "mobile", age=int(rng.integers(10, 30)), label=1, pattern="diamond")

    for k in (3, 4):  # деньги по кругу
        ring = fresh_people(k)
        amount = round(rng.uniform(200_000, 260_000), -3)
        ts = ts_day(rng.uniform(1, days - 1), 10, 15)
        for i in range(k):
            add(ts, ring[i], ring[(i + 1) % k], amount, "web", label=1, pattern="cycle")
            amount = round(amount * 0.99, -2)
            ts = ts + pd.Timedelta(minutes=float(rng.uniform(40, 110)))

    for _ in range(2):  # счёт-сборщик
        col = new_acc()
        ts = ts_day(rng.uniform(1, days - 3), 12, 20)
        got = 0
        for snd in fresh_people(int(rng.integers(9, 13))):
            ts = ts + pd.Timedelta(minutes=float(rng.uniform(40, 200)))
            a = round(rng.uniform(14_000, 45_000), -2)
            got += a
            add(ts, snd, col, a, "mobile", label=1, pattern="collector")
        ts = ts + pd.Timedelta(minutes=float(rng.uniform(60, 200)))
        add(ts, col, new_acc(), round(got * 0.96, -2), "mobile", age=int(rng.integers(5, 10)), label=1,
            pattern="collector")

    for _ in range(5):  # разовый крупный перевод незнакомому лицу
        s = rng.choice(people)
        r = rng.choice([p for p in people if p not in friends[s] and p != s])
        amount = max(120_000, round(typical[s] * rng.uniform(15, 60), -3))
        add(ts_day(rng.uniform(0, days)), s, r, amount, rng.choice(["card", "mobile", "web"]), label=1,
            pattern="spike_p2p")

    # --- ловушки (label = 0)
    for _ in range(3):  # крупная покупка у магазина
        s = rng.choice(people)
        add(ts_day(rng.uniform(0, days), 10, 17), s, rng.choice(merchants), round(rng.uniform(600_000, 4_000_000), -4),
            "web", label=0, pattern="decoy_purchase")
    col = rng.choice(people)  # сбор на подарок: одинаковые суммы, деньги никуда не уходят
    ts = ts_day(rng.uniform(1, days - 2), 9, 12)
    for snd in fresh_people(13):
        if snd == col:
            continue
        ts = ts + pd.Timedelta(minutes=float(rng.uniform(10, 200)))
        add(ts, snd, col, 5000, "mobile", label=0, pattern="decoy_fundraiser")
    employer = rng.choice(people)  # зарплата: один счёт платит многим одинаковые суммы, каждый месяц
    for _ in range(4):
        add(ts_day(rng.uniform(0, days)), employer, rng.choice(merchants), rnd_amount(employer), label=0,
            pattern="normal")
    ts = t0 + pd.Timedelta(days=int(rng.integers(5, days - 5)), hours=10)
    for r in fresh_people(10):
        ts = ts + pd.Timedelta(minutes=float(rng.uniform(1, 4)))
        add(ts, employer, r, 180_000, "web", label=0, pattern="decoy_payroll")

    df = pd.DataFrame(rows).sort_values("timestamp").reset_index(drop=True)
    df.insert(0, "transaction_id", [f"S{i + 1:06d}" for i in range(len(df))])
    return df


if __name__ == "__main__":
    import sys

    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    out = sys.argv[2] if len(sys.argv) > 2 else f"data/synthetic_labeled_seed{seed}.csv"
    generate(seed).to_csv(out, index=False)
    print("saved", out)
