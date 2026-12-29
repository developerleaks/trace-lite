"""TRACE Lite — веб-прототип для аналитика банка.

Запуск:  streamlit run app.py
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

from trace_lite import graph as tg
from trace_lite.engine import CODE_TITLES, CUSTOM_CODES, W, analyze, dur, money, results_frame
from trace_lite.explain import account_facts, anonymize, get_api_config, llm_brief, template_brief
from trace_lite.loader import REQUIRED_COLUMNS, load_transactions
from trace_lite.metrics import evaluate, threshold_curve
from trace_lite.report import account_csv, account_pdf, review_list_csv

ROOT = Path(__file__).parent
DEMO = ROOT / "data" / "transactions.csv"
LEVEL_ICON = {"высокий": "🔴 высокий", "средний": "🟠 средний", "низкий": "🟢 низкий"}

st.set_page_config(page_title="TRACE Lite", page_icon="🕵️", layout="wide")

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.6rem;}
      .reason {padding: .35rem .6rem; margin: .2rem 0; border-left: 4px solid #d62728;
               background: rgba(214,39,40,.06); border-radius: 4px;}
      .mitig {padding: .35rem .6rem; margin: .2rem 0; border-left: 4px solid #2ca02c;
              background: rgba(44,160,44,.07); border-radius: 4px;}
      .chainbox {padding: .6rem .8rem; border: 1px solid #ddd; border-radius: 8px; margin-bottom: .5rem;}
      .legend span {display:inline-block; margin-right:14px;}
    </style>
    """,
    unsafe_allow_html=True,
)

if "flags" not in st.session_state:
    st.session_state.flags = {}
if "briefs" not in st.session_state:
    st.session_state.briefs = {}


# ------------------------------------------------------------------ данные и анализ (с кэшем)
@st.cache_data(show_spinner="Анализирую транзакции…")
def run(data: bytes):
    lr = load_transactions(data)
    if not lr.ok:
        return lr, None
    return lr, analyze(lr.df)


@st.cache_resource(show_spinner=False)
def graph_for(key: str, _res):
    return tg.build_graph(_res)


@st.cache_data(show_spinner=False)
def communities_for(key: str, _res):
    return tg.communities(_res, graph_for(key, _res))


def show_html(html: str, height: int):
    """Интерактивный граф: st.iframe в новых версиях Streamlit, components.html — в старых."""
    if hasattr(st, "iframe"):
        st.iframe(html, height=height)
    else:
        components.html(html, height=height)


def flag(key: str, kind: str, score: int, comment: str = ""):
    st.session_state.flags[key] = {"type": kind, "score": score, "comment": comment,
                                   "at": datetime.now().strftime("%d.%m.%Y %H:%M")}


# ------------------------------------------------------------------ боковая панель
with st.sidebar:
    st.title("🕵️ TRACE Lite")
    st.caption("Follow the money. Reveal the network. Protect the people.")
    src = st.radio("Данные", ["Демо-файл (1000 операций)", "Загрузить свой CSV"], index=0)
    data_bytes = None
    if src.startswith("Демо"):
        data_bytes = DEMO.read_bytes()
    else:
        up = st.file_uploader("CSV с транзакциями", type=["csv", "txt"])
        if up is not None:
            data_bytes = up.getvalue()
        template = pd.DataFrame([
            ["T000001", "2026-11-14 03:12:45", "ACC0042", "ACC0187", 49900, "mobile", "Актобе", 12],
            ["T000002", "2026-11-14 10:05:00", "ACC0187", "ACC0005", 48000, "web", "Астана", 400],
        ], columns=REQUIRED_COLUMNS)
        st.download_button("Скачать шаблон CSV", template.to_csv(index=False).encode("utf-8-sig"),
                           "template.csv", "text/csv")

    with st.expander("🤖 Настройки ИИ-ассистента"):
        env = get_api_config()
        st.caption("Без ключа справку пишет встроенный шаблон (работает офлайн). "
                   "В LLM уходят только обезличенные признаки.")
        provider = st.selectbox("Провайдер", ["anthropic", "openai-совместимый"],
                                index=0 if env.get("provider", "anthropic") == "anthropic" else 1)
        api_key = st.text_input("API-ключ", value=env.get("api_key", ""), type="password")
        model = st.text_input("Модель (необязательно)", value=env.get("model") or "")
        base_url = st.text_input("Base URL (для openai-совместимых)", value=env.get("base_url") or "")

if data_bytes is None:
    st.info("Загрузите CSV в панели слева или выберите демо-файл.")
    st.stop()

key = hashlib.md5(data_bytes).hexdigest()
lr, res = run(data_bytes)

st.title("TRACE Lite: поиск подозрительных транзакций")
st.warning(
    "**Это помощник аналитика, а не судья.** Риск-скор показывает, где стоит посмотреть внимательнее. "
    "Он не доказывает вину и не является основанием блокировать деньги — решение всегда принимает человек.",
    icon="⚖️",
)

if not lr.ok:
    st.error("Файл не удалось проверить:")
    for e in lr.errors:
        st.write("• " + e)
    for w in lr.warnings:
        st.write("• " + w)
    st.stop()

tx = res.tx
acc = res.accounts
G = graph_for(key, res)

with st.sidebar:
    st.divider()
    st.download_button("⬇️ results.csv для жюри", results_frame(res).to_csv(index=False).encode("utf-8"),
                       "results.csv", "text/csv", width="stretch",
                       help="transaction_id, risk_score — те же оценки, что в интерфейсе")
    n_flags = len(st.session_state.flags)
    st.caption(f"🚩 Отмечено для проверки: {n_flags}")
    if n_flags:
        st.download_button("Скачать список на проверку", review_list_csv(st.session_state.flags),
                           "review_list.csv", "text/csv", width="stretch")

tabs = st.tabs(["📥 Данные", "🚨 Риски", "🕸 Граф связей", "🔗 Схемы и сообщества",
                "🤖 Ассистент и отчёт", "📊 Качество", "⚖️ Этика и как это работает"])

# ================================================================== ДАННЫЕ
with tabs[0]:
    s = res.stats
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Транзакций", f"{s['n_tx']:,}".replace(",", " "))
    c2.metric("Счетов", f"{s['n_accounts']:,}".replace(",", " "))
    c3.metric("Общая сумма", money(s["total"]))
    c4.metric("Период", f"{s['period'][0]:%d.%m.%Y} – {s['period'][1]:%d.%m.%Y}")
    st.success("Колонки проверены: " + ", ".join(REQUIRED_COLUMNS)
               + (" + разметка (label)" if lr.has_labels else ""))
    for w in lr.warnings:
        st.warning(w)

    q = st.text_input("Поиск по счёту или ID операции", key="data_search")
    view = tx[["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city",
               "sender_account_age_days"]]
    if q:
        ql = q.strip().upper()
        view = view[view.apply(lambda r: ql in str(r["transaction_id"]).upper()
                               or ql in r["sender_account"].upper() or ql in r["receiver_account"].upper(), axis=1)]
    st.dataframe(view, hide_index=True, width="stretch", height=360,
                 column_config={"amount": st.column_config.NumberColumn("amount, ₸", format="%d"),
                                "timestamp": st.column_config.DatetimeColumn(format="DD.MM.YYYY HH:mm")})
    a, b, c = st.columns(3)
    by_day = tx.groupby(tx["timestamp"].dt.date)["amount"].agg(["size", "sum"]).reset_index()
    by_day.columns = ["день", "операций", "сумма"]
    a.plotly_chart(px.bar(by_day, x="день", y="операций", title="Операции по дням", height=280),
                   width="stretch")
    by_hour = tx.groupby(tx["timestamp"].dt.hour).size().reindex(range(24), fill_value=0).reset_index()
    by_hour.columns = ["час", "операций"]
    b.plotly_chart(px.bar(by_hour, x="час", y="операций", title="Операции по часам", height=280),
                   width="stretch")
    ch = tx["channel"].value_counts().reset_index()
    ch.columns = ["канал", "операций"]
    c.plotly_chart(px.bar(ch, x="канал", y="операций", title="Каналы", height=280), width="stretch")

# ================================================================== РИСКИ
with tabs[1]:
    mode = st.radio("Показать", ["Операции", "Счета"], horizontal=True)
    base_df = tx if mode == "Операции" else acc
    c1, c2, c3 = st.columns(3)
    for col, lvl in zip((c1, c2, c3), ("высокий", "средний", "низкий")):
        col.metric(LEVEL_ICON[lvl], int((base_df["risk_level"] == lvl).sum()))

    f1, f2, f3 = st.columns([1.2, 1, 1.6])
    levels = f1.multiselect("Уровень риска", ["высокий", "средний", "низкий"], default=["высокий", "средний"], placeholder="все уровни")
    search = f2.text_input("Счёт / ID")
    all_codes = sorted({c for v in base_df["signals"] for c in v.split(", ") if c}, key=lambda c: CODE_TITLES.get(c, c))
    codes = f3.multiselect("Признак", all_codes, format_func=lambda c: CODE_TITLES.get(c, c), placeholder="все признаки")

    v = base_df[base_df["risk_level"].isin(levels)] if levels else base_df
    if codes:
        v = v[v["signals"].apply(lambda s: any(c in s.split(", ") for c in codes))]
    if search:
        ql = search.strip().upper()
        if mode == "Операции":
            v = v[v.apply(lambda r: ql in r["transaction_id"].upper() or ql in r["sender_account"].upper()
                          or ql in r["receiver_account"].upper(), axis=1)]
        else:
            v = v[v["account"].str.upper().str.contains(ql, regex=False)]
    v = v.sort_values(["risk_score"], ascending=False)

    if mode == "Операции":
        show = v[["transaction_id", "risk_score", "risk_level", "timestamp", "sender_account", "receiver_account",
                  "amount", "channel", "reasons_text", "ml_anomaly"]].copy()
        show["risk_level"] = show["risk_level"].map(LEVEL_ICON)
        st.dataframe(show, hide_index=True, width="stretch", height=430, column_config={
            "risk_score": st.column_config.ProgressColumn("риск", min_value=0, max_value=100, format="%d"),
            "risk_level": "уровень", "reasons_text": st.column_config.TextColumn("почему (1–3 причины)", width="large"),
            "amount": st.column_config.NumberColumn("сумма, ₸", format="%d"),
            "timestamp": st.column_config.DatetimeColumn("время", format="DD.MM HH:mm"),
            "ml_anomaly": st.column_config.NumberColumn("ML-подсказка", format="%.2f",
                                                        help="Необычность по Isolation Forest (0–1). В риск-скор не входит."),
        })
        st.caption(f"Показано: {len(v)}. Отсортировано по риску. ML-подсказка — отдельная оценка необычности, "
                   "в риск-скор не входит.")
        st.download_button("Скачать таблицу с причинами (CSV)",
                           v.drop(columns=["reasons"]).to_csv(index=False).encode("utf-8-sig"),
                           "risk_transactions.csv", "text/csv")
        if len(v):
            st.subheader("Подробнее об операции")
            pick = st.selectbox("Операция", v["transaction_id"].tolist(),
                                format_func=lambda t: f"{t} — риск {int(tx.loc[tx.transaction_id == t, 'risk_score'].iloc[0])}")
            r = tx[tx["transaction_id"] == pick].iloc[0]
            left, right = st.columns([1.3, 1])
            with left:
                st.markdown(f"### {pick}: риск {r.risk_score}/100 — {LEVEL_ICON[r.risk_level]}")
                st.write(f"{r.timestamp:%d.%m.%Y %H:%M} · **{r.sender_account} → {r.receiver_account}** · "
                         f"{money(r.amount)} · {r.channel} · {r.city} · возраст счёта отправителя "
                         f"{int(r.sender_account_age_days) if pd.notna(r.sender_account_age_days) else '—'} дн.")
                for reason in r.reasons or ["явных признаков риска нет"]:
                    st.markdown(f"<div class='reason'>{tg.safe(reason)}</div>", unsafe_allow_html=True)
                if r.mitigations:
                    for m in r.mitigations.split("; "):
                        st.markdown(f"<div class='mitig'>Снижает риск: {tg.safe(m)}</div>", unsafe_allow_html=True)
            with right:
                comment = st.text_area("Комментарий аналитика", key=f"c_{pick}", height=80)
                k = f"операция {pick}"
                if k in st.session_state.flags:
                    st.success("🚩 Уже отмечена для проверки")
                if st.button("🚩 Отметить для проверки", key=f"f_{pick}"):
                    flag(k, "операция", int(r.risk_score), comment)
                    st.rerun()
                if st.button("🕸 Открыть граф отправителя", key=f"g_{pick}"):
                    st.session_state.graph_account = r.sender_account
                    st.info("Перейдите на вкладку «Граф связей».")
    else:
        show = v[["account", "risk_score", "risk_level", "n_in", "n_out", "sum_in", "sum_out", "age_days",
                  "reasons_text"]].copy()
        show["risk_level"] = show["risk_level"].map(LEVEL_ICON)
        st.dataframe(show, hide_index=True, width="stretch", height=430, column_config={
            "risk_score": st.column_config.ProgressColumn("риск", min_value=0, max_value=100, format="%d"),
            "risk_level": "уровень", "n_in": "входящих", "n_out": "исходящих",
            "sum_in": st.column_config.NumberColumn("получено, ₸", format="%d"),
            "sum_out": st.column_config.NumberColumn("отправлено, ₸", format="%d"),
            "age_days": st.column_config.NumberColumn("возраст, дн.", format="%d"),
            "reasons_text": st.column_config.TextColumn("почему (1–3 причины)", width="large"),
        })
        st.caption(f"Показано: {len(v)}.")
        if len(v):
            st.subheader("Подробнее о счёте")
            pick = st.selectbox("Счёт", v["account"].tolist(),
                                format_func=lambda a: f"{a} — риск {int(acc.loc[acc.account == a, 'risk_score'].iloc[0])}")
            r = acc[acc["account"] == pick].iloc[0]
            left, right = st.columns([1.3, 1])
            with left:
                st.markdown(f"### {pick}: риск {r.risk_score}/100 — {LEVEL_ICON[r.risk_level]}")
                for reason in r.reasons or ["явных признаков риска нет"]:
                    st.markdown(f"<div class='reason'>{tg.safe(reason)}</div>", unsafe_allow_html=True)
                if r.mitigations:
                    st.markdown(f"<div class='mitig'>Снижает риск: {tg.safe(r.mitigations)}</div>", unsafe_allow_html=True)
            with right:
                comment = st.text_area("Комментарий аналитика", key=f"ca_{pick}", height=80)
                k = f"счёт {pick}"
                if k in st.session_state.flags:
                    st.success("🚩 Уже отмечен для проверки")
                if st.button("🚩 Отметить для проверки", key=f"fa_{pick}"):
                    flag(k, "счёт", int(r.risk_score), comment)
                    st.rerun()
                if st.button("🕸 Открыть граф счёта", key=f"ga_{pick}"):
                    st.session_state.graph_account = pick
                    st.info("Перейдите на вкладку «Граф связей».")

# ================================================================== ГРАФ
with tabs[2]:
    accounts_sorted = acc["account"].tolist()
    default = st.session_state.get("graph_account")
    if default not in accounts_sorted:
        chain_accs = [a for ch in res.chains if not ch["is_cycle"] for a in ch["intermediaries"]]
        default = chain_accs[0] if chain_accs else accounts_sorted[0]
    g1, g2, g3, g4 = st.columns([1.4, 1, 1, 1])
    center = g1.selectbox("Счёт", accounts_sorted, index=accounts_sorted.index(default),
                          format_func=lambda a: f"{a} — риск {int(acc.loc[acc.account == a, 'risk_score'].iloc[0])}")
    radius = g2.radio("Соседи", [1, 2], index=1, horizontal=True, format_func=lambda x: f"{x} шаг" + ("а" if x == 2 else ""))
    hide_m = g3.checkbox("Скрыть магазины-хабы", value=True,
                         help="Счета, которым платят десятки людей, делают граф нечитаемым")
    only_s = g4.checkbox("Только подозрительные связи", value=False)
    st.session_state.graph_account = center

    H = tg.ego(G, center, radius=radius, hide_merchants=hide_m, only_suspicious=only_s)
    hl = tg.chain_edges(res, center)
    st.markdown(
        "<div class='legend'><span>🔴 высокий риск</span><span>🟠 средний</span><span>🟢 низкий</span>"
        "<span>⬜ магазин/сервис</span><span>🟣 стрелки найденной цепочки</span>"
        "<span>Толщина стрелки — сумма; наведите на узел или стрелку для деталей</span></div>",
        unsafe_allow_html=True)
    show_html(tg.to_pyvis_html(H, center, hl), 640)

    my_chains = [c for c in res.chains if center in c["accounts"]]
    r = acc[acc.account == center].iloc[0]
    left, right = st.columns([1.4, 1])
    with left:
        if my_chains:
            for c in my_chains:
                kind = "🔁 Круговая схема" if c["is_cycle"] else "🔗 Найдена цепочка посредников"
                st.markdown(
                    f"<div class='chainbox'><b>{kind} #{c['id']}</b><br>{tg.safe(c['path'])}<br>"
                    f"{money(c['start_amount'])} → {money(c['end_amount'])} "
                    f"(дошло {c['retained'] * 100:.0f}%) за {dur(c['span_min'])}"
                    + (" · в конце снятие через банкомат" if c["cashout_atm"] else "")
                    + f"<br><small>Операции: {', '.join(c['tx_ids'])}</small></div>", unsafe_allow_html=True)
        else:
            st.info("Через этот счёт цепочек посредников не найдено. Все найденные схемы — во вкладке «Схемы».")
    with right:
        st.markdown(f"**{center}: риск {r.risk_score} — {LEVEL_ICON[r.risk_level]}**")
        for reason in r.reasons[:3]:
            st.markdown(f"<div class='reason'>{tg.safe(reason)}</div>", unsafe_allow_html=True)
        if st.button("🚩 Отметить счёт для проверки", key="flag_graph"):
            flag(f"счёт {center}", "счёт", int(r.risk_score))
            st.success("Отмечено")
    with st.expander(f"Связи на графе ({H.number_of_edges()} стрелок)"):
        edges = pd.DataFrame([{"от": u, "кому": v_, "переводов": d["count"], "сумма": d["total"],
                               "макс. риск": d["max_score"], "операции": ", ".join(d["tx_ids"])}
                              for u, v_, d in H.edges(data=True)])
        if len(edges):
            st.dataframe(edges.sort_values("макс. риск", ascending=False), hide_index=True, width="stretch",
                         column_config={"сумма": st.column_config.NumberColumn(format="%d ₸")})

# ================================================================== СХЕМЫ
with tabs[3]:
    n_cyc = sum(c["is_cycle"] for c in res.chains)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Цепочки посредников", len(res.chains) - n_cyc)
    m2.metric("Круговые схемы", n_cyc)
    m3.metric("Счета-сборщики", sum(c["cashout"] for c in res.collectors))
    m4.metric("Веерные рассылки", sum(not f.get("payroll_like") for f in res.fanouts))

    st.subheader("🔗 Цепочки посредников и круговые схемы")
    if not res.chains:
        st.info("Цепочек не найдено.")
    for c in res.chains:
        kind = "🔁 Круг" if c["is_cycle"] else "🔗 Цепочка"
        with st.expander(f"{kind} #{c['id']}: {c['path']}  ·  {money(c['start_amount'])} → {money(c['end_amount'])}  ·  "
                         f"{dur(c['span_min'])}"):
            st.write(f"Начало: {c['start']:%d.%m.%Y %H:%M}. Посредники: {', '.join(c['intermediaries']) or '—'}. "
                     f"Дошло {c['retained'] * 100:.0f}% суммы — остальное, вероятно, «комиссия» дропов."
                     + (" В конце — снятие через банкомат." if c["cashout_atm"] else ""))
            sub = G.subgraph(c["accounts"]).copy()
            show_html(tg.to_pyvis_html(sub, None, tg.edges_of_chain(res, c), height="360px"), 380)
            st.dataframe(tx.loc[c["tx"], ["transaction_id", "timestamp", "sender_account", "receiver_account",
                                          "amount", "channel", "sender_account_age_days", "risk_score"]],
                         hide_index=True, width="stretch")

    st.subheader("🧲 Счета-сборщики и веерные рассылки")
    rows = []
    for c in res.collectors:
        rows.append({"тип": "сборщик" if c["cashout"] else "много входящих (без вывода)", "счёт": c["account"],
                     "людей": c["senders"], "получено": c["total_in"], "выведено": c["total_out"],
                     "за": dur(c["span_min"])})
    for f in res.fanouts:
        rows.append({"тип": "похоже на зарплату" if f.get("payroll_like") else "веерная рассылка", "счёт": f["account"],
                     "людей": f["receivers"], "получено": None, "выведено": f["total"], "за": dur(f["span_min"])})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                     column_config={"получено": st.column_config.NumberColumn(format="%d ₸"),
                                    "выведено": st.column_config.NumberColumn(format="%d ₸")})

    st.subheader("👥 Сообщества: группы тесно связанных счетов (Louvain)")
    comm = communities_for(key, res)
    if len(comm):
        st.dataframe(comm.assign(accounts=comm["accounts"].apply(", ".join)), hide_index=True,
                     width="stretch",
                     column_config={"total": st.column_config.NumberColumn("оборот", format="%d ₸"),
                                    "size": "счетов", "max_score": "макс. риск", "types": "что внутри",
                                    "accounts": st.column_config.TextColumn("счета", width="large")})
        if st.checkbox("Показать карту всей подозрительной сети", value=False):
            members = {a: i for i, accs in enumerate(comm["accounts"]) for a in accs}
            sub = G.subgraph(list(members)).copy()
            sub.remove_edges_from([(u, v_) for u, v_, d in sub.edges(data=True) if d["max_score"] < 40])
            show_html(tg.to_pyvis_html(sub, None, tg.chain_edges(res), height="700px", community_of=members), 720)
            st.caption("Цвет узла — номер группы. Фиолетовые стрелки — цепочки посредников.")
    else:
        st.info("Связанных групп не найдено.")

# ================================================================== АССИСТЕНТ И ОТЧЁТ
with tabs[4]:
    risky = acc[acc.risk_score >= 40]["account"].tolist() or acc["account"].tolist()
    pick = st.selectbox("Счёт для справки и отчёта", risky,
                        index=risky.index(st.session_state.graph_account) if st.session_state.get("graph_account") in risky else 0,
                        format_func=lambda a: f"{a} — риск {int(acc.loc[acc.account == a, 'risk_score'].iloc[0])}")
    facts = account_facts(res, pick)
    b1, b2 = st.columns([1, 3])
    use_llm = bool(api_key)
    if b1.button("🤖 Объясни этот счёт", type="primary"):
        try:
            if use_llm:
                prov = "anthropic" if provider == "anthropic" else "openai"
                text = llm_brief(facts, prov, api_key, model or None, base_url or None)
                src_label = "LLM"
            else:
                text = template_brief(facts)
                src_label = "шаблон"
        except Exception as e:  # noqa: BLE001
            text = template_brief(facts)
            src_label = f"шаблон (LLM недоступна: {type(e).__name__})"
        st.session_state.briefs[pick] = (text, src_label)
    b2.caption("С ключом API справку пишет LLM по обезличенным признакам; без ключа — встроенный шаблон. "
               "Любая справка — черновик для аналитика.")
    if pick in st.session_state.briefs:
        text, src_label = st.session_state.briefs[pick]
        with st.container(border=True):
            st.caption(f"Источник: {src_label} · ЧЕРНОВИК")
            st.markdown(text)
    with st.expander("Что именно отправляется в LLM (обезличено)"):
        anon, _ = anonymize(facts)
        st.code(json.dumps(anon, ensure_ascii=False, indent=1)[:4000], language="json")

    st.subheader("📄 Отчёт для аналитика")
    note = st.text_area("Комментарий в отчёт (необязательно)", key=f"note_{pick}")
    brief = st.session_state.briefs.get(pick, (None,))[0]
    r1, r2 = st.columns(2)
    try:
        pdf = account_pdf(res, pick, brief, note)
        r1.download_button("Скачать отчёт PDF", pdf, f"TRACE_report_{pick}.pdf", "application/pdf",
                           width="stretch")
    except Exception as e:  # noqa: BLE001
        r1.error(f"PDF не собрался: {e}")
    r2.download_button("Скачать операции счёта CSV", account_csv(res, pick), f"TRACE_{pick}.csv", "text/csv",
                       width="stretch")

    st.subheader("🚩 Список на проверку")
    if st.session_state.flags:
        st.dataframe(pd.DataFrame([{"объект": k, **v} for k, v in st.session_state.flags.items()]),
                     hide_index=True, width="stretch")
        if st.button("Очистить список"):
            st.session_state.flags = {}
            st.rerun()
    else:
        st.caption("Пока пусто. Отмечайте операции и счета кнопкой «Отметить для проверки».")

# ================================================================== КАЧЕСТВО
with tabs[5]:
    def show_metrics(tx_l: pd.DataFrame, title: str):
        m = evaluate(tx_l)
        st.markdown(f"**{title}** (подозрительной считается оценка ≥ 70)")
        a, b, c, d = st.columns(4)
        a.metric("Precision", f"{m['precision']:.1%}", help="Доля настоящих случаев среди тревог")
        b.metric("Recall", f"{m['recall']:.1%}", help="Какая доля настоящих случаев найдена")
        c.metric("Ложные тревоги", m["fp"])
        d.metric("Пропуски", m["fn"])
        if "by_pattern" in m:
            bp = m["by_pattern"].rename(columns={"pattern": "тип", "n": "операций", "label": "подозрительно?",
                                                  "share_flagged": "отмечено ≥70"})
            st.dataframe(bp, hide_index=True, width="stretch",
                         column_config={"отмечено ≥70": st.column_config.ProgressColumn(min_value=0, max_value=1,
                                                                                         format="%.0f%%")})
        curve = threshold_curve(tx_l).melt("порог", var_name="метрика", value_name="значение")
        st.plotly_chart(px.line(curve, x="порог", y="значение", color="метрика", height=300,
                                title="Как метрики зависят от порога"), width="stretch")
        errs = tx_l[((tx_l.risk_score >= 70) & (tx_l.label == 0)) | ((tx_l.risk_score < 70) & (tx_l.label == 1))]
        if len(errs):
            st.markdown("Ошибки системы (честно показываем и ложные тревоги, и пропуски):")
            st.dataframe(errs[["transaction_id", "sender_account", "receiver_account", "amount", "label", "risk_score",
                               "reasons_text"]], hide_index=True, width="stretch")

    if lr.has_labels:
        show_metrics(tx, "Метрики на загруженном файле")
    else:
        st.info("В демо-файле нет разметки — её проверяет жюри по results.csv. "
                "Чтобы честно измерить качество, сгенерируйте новые вымышленные данные с разметкой: "
                "в них есть все схемы и «ловушки» (покупка в магазине, сбор на подарок, зарплата).")
    seed = st.number_input("Seed синтетических данных", 1, 10_000, 7)
    if st.button("Сгенерировать и проверить"):
        from trace_lite.synthetic import generate

        syn = generate(int(seed))
        lr2 = load_transactions(syn.to_csv(index=False).encode())
        res2 = analyze(lr2.df)
        st.session_state.syn = res2.tx.merge(syn[["transaction_id", "pattern"]], on="transaction_id")
        st.session_state.syn_csv = syn.to_csv(index=False).encode("utf-8")
    if "syn" in st.session_state:
        show_metrics(st.session_state.syn, f"Синтетика, seed {seed}")
        st.download_button("Скачать эти синтетические данные", st.session_state.syn_csv, "synthetic_labeled.csv")
    st.plotly_chart(px.histogram(tx, x="risk_score", nbins=20, height=260,
                                 title="Распределение риск-скоров на текущих данных"), width="stretch")

# ================================================================== ЭТИКА
with tabs[6]:
    st.markdown("""
### Принципы
- **Решение принимает человек.** В интерфейсе нет кнопок «заблокировать» или «виновен» — только «отметить для проверки».
- **Объяснимость.** У каждой оценки 1–3 причины простыми словами; смягчающие факторы показываются отдельно.
- **Без дискриминации.** Город не используется вовсе. Возраст счёта, ночное время и размер суммы —
  только *контекст*: если сработал лишь контекст, риск программно ограничен 39 (низкий).
- **ML как подсказка.** Isolation Forest показывается отдельной колонкой и в риск-скор не входит —
  так оценки одинаковы на любом компьютере и в веб-версии.
- **Только вымышленные данные.** В репозитории и видео нет реальных имён, карт, ИИН.
- **ИИ-ассистент.** В LLM уходят только посчитанные признаки, номера счетов заменяются псевдонимами,
  ответ помечается как черновик.

### Где система может ошибаться
- Человек купил машину или квартиру — разовая крупная сумма выглядит как всплеск (смягчаем, если получатель похож на магазин).
- Сбор денег на подарок или общую покупку похож на «счёт-сборщик» (без вывода денег даём только средний риск).
- Зарплата или премии многим сотрудникам похожи на «веерную рассылку» (одинаковые суммы со счёта с историей — смягчаем).
- Мошенники, которые действуют медленно (переводы раз в несколько дней), не попадут в окна транзита 6 ч и сборщика 48 ч.
- В выгрузке нет устройства, IP и назначения платежа — по ним риск можно было бы уточнить.

### Как считается риск-скор
Каждый признак даёт вес от 0 до 1. Веса объединяются формулой **риск = 1 − Π(1 − вес)** и переводятся в 0–100.
Низкий 0–39, средний 40–69, высокий 70–100. Смягчающие факторы умножают итог (×0,8 магазин, ×0,55 зарплата).
""")
    rows = []
    for code, title in CODE_TITLES.items():
        w = W.get(code) or W.get(code + "_MULT")
        if code == "SPIKE":
            w = f"{W['SPIKE_MIN']}–{W['SPIKE_MAX']}"
        kind = "смягчает (множитель)" if code in ("MERCHANT", "PAYROLL") else (
            "контекст" if code in ("BIG", "NIGHT", "YOUNG") else "поведение")
        rows.append({"признак": title, "вес": str(w), "тип": kind, "свой (нет в примерах)": code in CUSTOM_CODES})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
