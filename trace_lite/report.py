"""Отчёт для аналитика по выбранному счёту: PDF и CSV."""
from __future__ import annotations

import io
import os
import tempfile
from datetime import datetime

import pandas as pd

from .engine import AnalysisResult, money
from .explain import DRAFT_NOTE, account_facts
from . import graph as g


def _font() -> str:
    """Регистрирует шрифт с кириллицей (DejaVu Sans идёт вместе с matplotlib)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "DejaVu" in pdfmetrics.getRegisteredFontNames():
        return "DejaVu"
    import matplotlib

    base = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    pdfmetrics.registerFont(TTFont("DejaVu", os.path.join(base, "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", os.path.join(base, "DejaVuSans-Bold.ttf")))
    return "DejaVu"


def account_csv(res: AnalysisResult, account: str) -> bytes:
    tx = res.tx
    mine = tx[(tx["sender_account"] == account) | (tx["receiver_account"] == account)].copy()
    mine = mine.sort_values("timestamp")
    cols = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city",
            "risk_score", "risk_level", "reasons_text", "mitigations"]
    return mine[cols].to_csv(index=False).encode("utf-8-sig")


def account_pdf(res: AnalysisResult, account: str, brief_text: str | None = None, note: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font = _font()
    st_h = ParagraphStyle("h", fontName="DejaVu-Bold", fontSize=15, leading=19, spaceAfter=6)
    st_h2 = ParagraphStyle("h2", fontName="DejaVu-Bold", fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4)
    st = ParagraphStyle("b", fontName=font, fontSize=9.5, leading=13)
    st_small = ParagraphStyle("s", fontName=font, fontSize=8, leading=10.5, textColor=colors.HexColor("#555555"))

    f = account_facts(res, account, max_tx=15)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.4 * cm, bottomMargin=1.4 * cm, title=f"TRACE Lite — {account}")
    el = [Paragraph(f"TRACE Lite — отчёт по счёту {account}", st_h),
          Paragraph(f"Сформирован {datetime.now():%d.%m.%Y %H:%M}. Данные вымышленные.", st_small),
          Spacer(1, 6)]
    lvl_color = {"высокий": "#d62728", "средний": "#ff9f1c", "низкий": "#2ca02c"}[f["level"]]
    summary = [
        ["Риск-скор", f"{f['score']} / 100 ({f['level']})"],
        ["Возраст счёта", f"{f['age_days']} дн." if f["age_days"] is not None else "нет данных"],
        ["Входящие", f"{f['n_in']} операций, {money(f['sum_in'])}"],
        ["Исходящие", f"{f['n_out']} операций, {money(f['sum_out'])}"],
    ]
    t = Table(summary, colWidths=[4 * cm, 13 * cm])
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("TEXTCOLOR", (1, 0), (1, 0), colors.HexColor(lvl_color)),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f3f3f3")),
    ]))
    el += [t, Paragraph("Причины оценки", st_h2)]
    for r in f["reasons"][:3] or ["явных признаков риска нет"]:
        el.append(Paragraph("• " + r, st))
    if f["mitigations"]:
        el.append(Paragraph("<i>Снижает риск:</i> " + f["mitigations"], st))

    if f["chains"]:
        el.append(Paragraph("Найденные схемы", st_h2))
        for c in f["chains"]:
            kind = "Круговая схема" if c["is_cycle"] else "Цепочка посредников"
            el.append(Paragraph(f"{kind} #{c['id']}: {c['path']} — за {c['span']}, "
                                f"{money(c['start_amount'])} → {money(c['end_amount'])}. "
                                f"Операции: {', '.join(c['tx_ids'])}", st))

    # граф
    G = g.build_graph(res)
    H = g.ego(G, account, radius=2, hide_merchants=True)
    with tempfile.TemporaryDirectory() as d:
        png = g.to_png(H, os.path.join(d, "graph.png"), account, g.chain_edges(res, account))
        el.append(Paragraph("Граф связей (счёт и соседи на 2 шага, магазины скрыты)", st_h2))
        el.append(Image(png, width=15 * cm, height=10.3 * cm))
        el.append(Paragraph("Красный — высокий риск, оранжевый — средний, зелёный — низкий; "
                            "фиолетовые стрелки — найденная цепочка.", st_small))

        el.append(Paragraph("Операции счёта с наибольшим риском", st_h2))
        rows = [["ID", "Время", "Направление", "Контрагент", "Сумма", "Риск"]]
        for x in f["top_tx"]:
            rows.append([x["id"], x["time"], x["direction"], x["counterparty"], money(x["amount"]), str(x["score"])])
        tt = Table(rows, colWidths=[2.2 * cm, 2.4 * cm, 2.6 * cm, 2.6 * cm, 3.4 * cm, 1.4 * cm], repeatRows=1)
        tt.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")),
            ("ALIGN", (4, 1), (5, -1), "RIGHT"),
        ]))
        el.append(tt)
        if brief_text:
            el.append(Paragraph("Справка ассистента (черновик)", st_h2))
            for line in brief_text.replace("**", "").replace("_", "").splitlines():
                if line.strip():
                    el.append(Paragraph(line.replace("&", "&amp;").replace("<", "&lt;"), st))
        if note:
            el.append(Paragraph("Комментарий аналитика", st_h2))
            el.append(Paragraph(note.replace("&", "&amp;").replace("<", "&lt;"), st))
        el.append(Spacer(1, 10))
        el.append(Paragraph(DRAFT_NOTE + " Возможные ошибки: крупная покупка, зарплата, сбор денег "
                            "на подарок могут выглядеть подозрительно.", st_small))
        doc.build(el)
    return buf.getvalue()


def review_list_csv(flags: dict) -> bytes:
    rows = [{"object": k, "type": v.get("type"), "risk_score": v.get("score"), "comment": v.get("comment", ""),
             "flagged_at": v.get("at")} for k, v in flags.items()]
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig")
