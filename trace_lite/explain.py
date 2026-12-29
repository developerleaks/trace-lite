"""ИИ-ассистент расследования: короткая справка по счёту.

Принципы (из раздела «Этика»):
  * в LLM передаются только посчитанные, обезличенные признаки — номера счетов заменяются
    псевдонимами «Счёт A», «Счёт B»…; сырые данные не отправляются;
  * ответ всегда помечается как черновик для аналитика;
  * если ключа API нет, справку пишет встроенный шаблон (работает офлайн).
"""
from __future__ import annotations

import json
import os
import re

from .engine import AnalysisResult, dur, money

DRAFT_NOTE = "⚠️ Черновик, подготовленный автоматически. Это подсказка, а не вывод о виновности: решение принимает аналитик."


def account_facts(res: AnalysisResult, account: str, max_tx: int = 8) -> dict:
    acc = res.accounts.set_index("account")
    if account not in acc.index:
        raise KeyError(account)
    row = acc.loc[account]
    tx = res.tx
    mine = tx[(tx["sender_account"] == account) | (tx["receiver_account"] == account)]
    top = mine.sort_values(["risk_score", "timestamp"], ascending=[False, True]).head(max_tx)
    related_chains = [c for c in res.chains if account in c["accounts"]]
    related_coll = [c for c in res.collectors if c["account"] == account]
    related_fan = [f for f in res.fanouts if f["account"] == account]
    return {
        "account": account,
        "score": int(row["risk_score"]),
        "level": row["risk_level"],
        "reasons": list(row["reasons"]),
        "mitigations": row["mitigations"],
        "age_days": None if row["age_days"] != row["age_days"] else int(row["age_days"]),
        "n_in": int(row["n_in"]), "n_out": int(row["n_out"]),
        "sum_in": float(row["sum_in"]), "sum_out": float(row["sum_out"]),
        "is_merchant": bool(row["is_merchant"]),
        "top_tx": [
            {
                "id": r.transaction_id,
                "time": f"{r.timestamp:%d.%m %H:%M}",
                "direction": "исходящий" if r.sender_account == account else "входящий",
                "counterparty": r.receiver_account if r.sender_account == account else r.sender_account,
                "amount": float(r.amount),
                "channel": r.channel,
                "score": int(r.risk_score),
                "reasons": list(r.reasons),
            }
            for r in top.itertuples()
        ],
        "chains": [
            {"id": c["id"], "path": c["path"], "is_cycle": c["is_cycle"], "span": dur(c["span_min"]),
             "start_amount": c["start_amount"], "end_amount": c["end_amount"], "tx_ids": c["tx_ids"],
             "cashout_atm": c["cashout_atm"]}
            for c in related_chains
        ],
        "collector": [
            {"senders": c["senders"], "total_in": c["total_in"], "total_out": c["total_out"],
             "cashout": c["cashout"], "span": dur(c["span_min"])} for c in related_coll
        ],
        "fanout": [
            {"receivers": f["receivers"], "total": f["total"], "span": dur(f["span_min"]), "dormant": f["dormant"]}
            for f in related_fan
        ],
    }


# ------------------------------------------------------------------ шаблонная справка
def template_brief(f: dict) -> str:
    acc = f["account"]
    lines = [f"**Справка по счёту {acc}** — риск **{f['score']}/100** ({f['level']})", ""]
    if f["level"] == "низкий":
        lines.append("Явных признаков схемы не найдено. Операции счёта похожи на обычную активность.")
    else:
        story = []
        for c in f["chains"]:
            kind = "круговой схеме" if c["is_cycle"] else "цепочке посредников"
            story.append(f"Счёт участвует в {kind} #{c['id']}: {c['path']} "
                         f"(за {c['span']}, на входе {money(c['start_amount'])}, на выходе {money(c['end_amount'])}"
                         + (", в конце — снятие через банкомат" if c["cashout_atm"] else "") + ").")
        for c in f["collector"]:
            if c["cashout"]:
                story.append(f"Счёт работает как сборщик: за {c['span']} получил {money(c['total_in'])} "
                             f"от {c['senders']} разных людей и почти сразу вывел {money(c['total_out'])}.")
            else:
                story.append(f"За {c['span']} счёт получил переводы от {c['senders']} разных людей, "
                             "но деньги дальше не ушли — это может быть и обычный сбор (подарок, общая покупка).")
        for x in f["fanout"]:
            story.append(f"Со счёта за {x['span']} ушло {money(x['total'])} на {x['receivers']} разных получателей"
                         + (" — до этого счёт не проявлял активности" if x["dormant"] else "") + ".")
        if not story and f["reasons"]:
            story.append("Главное: " + f["reasons"][0] + ".")
        lines += story
        lines.append("")
        lines.append("**Почему система обратила внимание:**")
        for r in f["reasons"][:3]:
            lines.append(f"- {r}")
        if f["mitigations"]:
            lines.append(f"- *Снижает риск:* {f['mitigations']}")
    lines.append("")
    lines.append("**Ключевые операции:**")
    for t in f["top_tx"][:5]:
        lines.append(f"- {t['id']} ({t['time']}): {t['direction']} {money(t['amount'])}, "
                     f"контрагент {t['counterparty']}, риск {t['score']}")
    lines.append("")
    if f["level"] != "низкий":
        lines.append("**Что проверить аналитику:**")
        checks = ["связаться с владельцем счёта и уточнить назначение крупных переводов"]
        if f["chains"] or any(c["cashout"] for c in f["collector"]):
            checks.append("проверить, кто открыл счета-посредники и с каких устройств/IP шли операции")
        if f["fanout"]:
            checks.append("проверить, не было ли смены пароля, телефона или входа с нового устройства перед рассылкой")
        if f["age_days"] is not None and f["age_days"] < 30:
            checks.append("проверить документы при открытии счёта (счёт новый)")
        checks.append("сравнить с обращениями клиентов о мошенничестве за эти даты")
        lines += [f"- {c}" for c in checks]
        lines.append("")
    lines.append(f"_{DRAFT_NOTE}_")
    return "\n".join(lines)


# ------------------------------------------------------------------ LLM
def anonymize(f: dict) -> tuple[dict, dict]:
    """Заменяет номера счетов псевдонимами. Возвращает (обезличенные факты, словарь обратной замены)."""
    text = json.dumps(f, ensure_ascii=False, default=str)
    accounts = sorted(set(re.findall(r"ACC\d+", text)), key=lambda a: (a != f["account"], a))
    mapping, k = {}, 0
    for a in accounts:
        if a == f["account"]:
            mapping[a] = "Счёт X"
            continue
        letter = chr(ord("A") + k % 26)
        mapping[a] = f"Счёт {letter}{k // 26 if k >= 26 else ''}"
        k += 1
    for a, alias in sorted(mapping.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(a, alias)
    return json.loads(text), {v: k for k, v in mapping.items()}


SYSTEM_PROMPT = (
    "Ты помощник аналитика антифрод-отдела банка. По посчитанным признакам напиши короткую справку "
    "(до 150 слов) на русском языке простыми словами: что происходит со счётом, почему это подозрительно, "
    "на какие операции (по их номерам T…) посмотреть, и 2–3 шага проверки. Не обвиняй людей, не делай "
    "окончательных выводов, не предлагай блокировать счёт — только «проверить». Если признаков мало, так и скажи. "
    "Используй только переданные факты, ничего не придумывай."
)


def llm_brief(f: dict, provider: str, api_key: str, model: str | None = None,
              base_url: str | None = None, timeout: int = 40) -> str:
    import requests

    anon, back = anonymize(f)
    user_msg = "Факты по счёту (JSON):\n" + json.dumps(anon, ensure_ascii=False, indent=1)
    if provider == "anthropic":
        r = requests.post(
            (base_url or "https://api.anthropic.com") + "/v1/messages",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model or "claude-haiku-5-5", "max_tokens": 600, "system": SYSTEM_PROMPT,
                  "messages": [{"role": "user", "content": user_msg}]},
            timeout=timeout,
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
    else:  # любой OpenAI-совместимый API (OpenAI, OpenRouter, Groq, локальная LLM…)
        r = requests.post(
            (base_url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": model or "gpt-4o-mini", "max_tokens": 600, "temperature": 0.2,
                  "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_msg}]},
            timeout=timeout,
        )
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
    # возвращаем настоящие номера счетов только на стороне аналитика
    for alias, real in sorted(back.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(alias, f"{alias} ({real})")
    return text.strip() + f"\n\n_{DRAFT_NOTE}_"


def get_api_config() -> dict:
    """Ключ берётся из переменных окружения (или из полей в боковой панели приложения)."""
    if os.getenv("ANTHROPIC_API_KEY"):
        return {"provider": "anthropic", "api_key": os.getenv("ANTHROPIC_API_KEY"), "model": os.getenv("LLM_MODEL")}
    if os.getenv("OPENAI_API_KEY"):
        return {"provider": "openai", "api_key": os.getenv("OPENAI_API_KEY"), "model": os.getenv("LLM_MODEL"),
                "base_url": os.getenv("OPENAI_BASE_URL")}
    return {}
