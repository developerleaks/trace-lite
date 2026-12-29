"""Граф связей между счетами: построение, подграф вокруг счёта, сообщества, отрисовка."""
from __future__ import annotations

import html
import math
import re

import networkx as nx
import pandas as pd

from .engine import AnalysisResult, money

COLORS = {
    "высокий": "#d62728",
    "средний": "#ff9f1c",
    "низкий": "#2ca02c",
    "merchant": "#9e9e9e",
}


def edge_color(score: float) -> str:
    if score >= 70:
        return "#d62728"
    if score >= 40:
        return "#ff9f1c"
    return "#b0b0b0"


def build_graph(res: AnalysisResult) -> nx.DiGraph:
    """Счета — узлы, переводы — стрелки (несколько переводов между парой счетов сводятся в одну стрелку)."""
    G = nx.DiGraph()
    acc = res.accounts.set_index("account")
    for a, row in acc.iterrows():
        G.add_node(a, score=int(row["risk_score"]), level=row["risk_level"], merchant=bool(row["is_merchant"]),
                   n_in=int(row["n_in"]), n_out=int(row["n_out"]), sum_in=float(row["sum_in"]),
                   sum_out=float(row["sum_out"]), reasons=row["reasons"])
    tx = res.tx
    for (s, r), g in tx.groupby(["sender_account", "receiver_account"]):
        G.add_edge(s, r, count=len(g), total=float(g["amount"].sum()), max_score=int(g["risk_score"].max()),
                   tx_ids=list(g["transaction_id"]), first=g["timestamp"].min(), last=g["timestamp"].max())
    return G


def chain_edges(res: AnalysisResult, account: str | None = None) -> set[tuple[str, str]]:
    edges = set()
    tx = res.tx
    for ch in res.chains:
        if account and account not in ch["accounts"]:
            continue
        for v in ch["tx"]:
            edges.add((tx.at[v, "sender_account"], tx.at[v, "receiver_account"]))
    return edges


def edges_of_chain(res: AnalysisResult, ch: dict) -> set[tuple[str, str]]:
    tx = res.tx
    return {(tx.at[v, "sender_account"], tx.at[v, "receiver_account"]) for v in ch["tx"]}


def ego(G: nx.DiGraph, center: str, radius: int = 2, hide_merchants: bool = True,
        only_suspicious: bool = False, max_nodes: int = 120) -> nx.DiGraph:
    """Счёт и его соседи на 1–2 шага. Магазины-хабы по желанию скрываются, чтобы граф не «взрывался»."""
    if center not in G:
        return nx.DiGraph()
    H = G.copy()
    if only_suspicious:
        weak = [(u, v) for u, v, d in H.edges(data=True) if d["max_score"] < 40]
        H.remove_edges_from(weak)
    if hide_merchants:
        H.remove_nodes_from([n for n, d in H.nodes(data=True) if d.get("merchant") and n != center])
    U = H.to_undirected(as_view=True)
    nodes = {center}
    frontier = {center}
    for _ in range(radius):
        nxt = set()
        for n in frontier:
            nxt.update(U.neighbors(n))
        nxt -= nodes
        nodes |= nxt
        frontier = nxt
    if len(nodes) > max_nodes:  # оставляем самые рискованные
        ranked = sorted(nodes - {center}, key=lambda n: -G.nodes[n]["score"])
        nodes = {center} | set(ranked[: max_nodes - 1])
    return H.subgraph(nodes).copy()


def communities(res: AnalysisResult, G: nx.DiGraph | None = None, min_score: int = 40) -> pd.DataFrame:
    """Группы тесно связанных счетов (Louvain) на подграфе подозрительных переводов."""
    G = G or build_graph(res)
    S = nx.Graph()
    for u, v, d in G.edges(data=True):
        if d["max_score"] >= min_score and not (G.nodes[u]["merchant"] or G.nodes[v]["merchant"]):
            w = S[u][v]["weight"] + d["total"] if S.has_edge(u, v) else d["total"]
            S.add_edge(u, v, weight=w)
    if S.number_of_nodes() == 0:
        return pd.DataFrame(columns=["community", "size", "accounts", "total", "max_score", "types"])
    try:
        comms = nx.community.louvain_communities(S, weight="weight", seed=42, resolution=1.0)
    except Exception:  # noqa: BLE001
        comms = list(nx.connected_components(S))
    rows = []
    for c in comms:
        if len(c) < 3:
            continue
        sub = S.subgraph(c)
        total = sum(d["weight"] for _, _, d in sub.edges(data=True))
        types = set()
        for ch in res.chains:
            if set(ch["accounts"]) & c:
                types.add("круг" if ch["is_cycle"] else "цепочка")
        for col in res.collectors:
            if col["account"] in c and col["cashout"]:
                types.add("сборщик")
        for f in res.fanouts:
            if f["account"] in c:
                types.add("веерная рассылка")
        rows.append({
            "size": len(c),
            "accounts": sorted(c),
            "total": total,
            "max_score": max(G.nodes[a]["score"] for a in c),
            "types": ", ".join(sorted(types)) or "связи подозрительных переводов",
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["community", "size", "accounts", "total", "max_score", "types"])
    df = df.sort_values(["max_score", "total"], ascending=False).reset_index(drop=True)
    df.insert(0, "community", [f"Группа {i + 1}" for i in range(len(df))])
    return df


def _node_tooltip(n: str, d: dict) -> str:
    reasons = d.get("reasons") or []
    lines = [f"{n}", f"Риск: {d['score']} ({d['level']})"]
    if d.get("merchant"):
        lines.append("Похоже на магазин/сервис")
    lines.append(f"Входящих: {d['n_in']} на {money(d['sum_in'])}")
    lines.append(f"Исходящих: {d['n_out']} на {money(d['sum_out'])}")
    for r in reasons[:3]:
        lines.append("• " + r)
    return "\n".join(lines)


def to_pyvis_html(H: nx.DiGraph, center: str | None = None, highlight: set | None = None,
                  height: str = "620px", community_of: dict | None = None) -> str:
    """HTML с интерактивным графом (pyvis / vis-network). Работает без интернета (JS встраивается)."""
    from pyvis.network import Network

    highlight = highlight or set()
    net = Network(height=height, width="100%", directed=True, bgcolor="#ffffff", font_color="#222222",
                  cdn_resources="in_line")
    palette = ["#1f77b4", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22", "#7f7f7f", "#ff7f0e"]
    for n, d in H.nodes(data=True):
        if community_of is not None and n in community_of:
            color = palette[community_of[n] % len(palette)]
        else:
            color = COLORS["merchant"] if d.get("merchant") else COLORS[d["level"]]
        flow = d["sum_in"] + d["sum_out"]
        size = 12 + 4 * math.log10(max(flow, 10))
        if n == center:
            size += 12
        net.add_node(
            n, label=n, title=_node_tooltip(n, d), color={"background": color, "border": "#111111" if n == center else color},
            size=size, borderWidth=4 if n == center else 1, shape="square" if d.get("merchant") else "dot",
        )
    for u, v, d in H.edges(data=True):
        in_chain = (u, v) in highlight
        title = (f"{u} → {v}\nПереводов: {d['count']} на {money(d['total'])}\n"
                 f"Макс. риск: {d['max_score']}\nОперации: " + ", ".join(d["tx_ids"][:8])
                 + (" …" if len(d["tx_ids"]) > 8 else ""))
        net.add_edge(
            u, v, title=title, color="#6a0dad" if in_chain else edge_color(d["max_score"]),
            width=(5 if in_chain else 1 + math.log10(max(d["total"], 10)) / 2),
            dashes=False, arrows="to",
        )
    net.set_options("""
    {
      "physics": {"solver": "forceAtlas2Based",
                  "forceAtlas2Based": {"gravitationalConstant": -60, "springLength": 110},
                  "stabilization": {"iterations": 250}},
      "interaction": {"hover": true, "tooltipDelay": 80, "navigationButtons": true},
      "edges": {"smooth": {"type": "dynamic"}}
    }
    """)
    html_doc = net.generate_html(notebook=False)
    # убираем bootstrap с CDN (нужен только для рамки) — граф работает полностью офлайн
    html_doc = re.sub(r'<link[^>]*bootstrap[^>]*>', "", html_doc, flags=re.S)
    html_doc = re.sub(r'<script[^>]*bootstrap[^>]*>\s*</script>', "", html_doc, flags=re.S)
    # после раскладки подгоняем масштаб, чтобы весь граф был виден
    fit = """
    <script>
      (function waitNet(){
        if (typeof network === 'undefined' || !network) { return setTimeout(waitNet, 100); }
        var box = document.getElementById('mynetwork');
        var fit = function(){
          if (!box || box.clientWidth === 0) { return; }
          try { network.redraw(); network.fit({animation: false}); } catch(e) {}
        };
        // вкладка может быть скрыта при загрузке (ширина 0) — подгоняем масштаб, когда она станет видимой
        network.once('stabilizationIterationsDone', function(){ setTimeout(fit, 50); });
        network.on('resize', function(){ setTimeout(fit, 120); });
        var lastW = -1;
        setInterval(function(){
          if (box && box.clientWidth > 0 && box.clientWidth !== lastW) {
            lastW = box.clientWidth;
            // vis-network сам замечает новый размер раз в ~1 с, поэтому подгоняем несколько раз
            [250, 1200, 2300].forEach(function(t){ setTimeout(fit, t); });
          }
        }, 300);
        setTimeout(fit, 900); setTimeout(fit, 2500);
      })();
    </script>
    <style>body{margin:0} .card{border:none}</style>
    </body>"""
    return html_doc.replace("</body>", fit, 1)


def to_png(H: nx.DiGraph, path: str, center: str | None = None, highlight: set | None = None) -> str:
    """Статичная картинка графа для PDF-отчёта (matplotlib)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    highlight = highlight or set()
    fig, ax = plt.subplots(figsize=(8, 5.5), dpi=150)
    if H.number_of_nodes() == 0:
        ax.text(0.5, 0.5, "Нет связей", ha="center")
    else:
        pos = nx.spring_layout(H, seed=7, k=1.2 / math.sqrt(max(H.number_of_nodes(), 1)))
        colors = [COLORS["merchant"] if d.get("merchant") else COLORS[d["level"]] for _, d in H.nodes(data=True)]
        sizes = [700 if n == center else 300 for n in H.nodes]
        ecol = ["#6a0dad" if (u, v) in highlight else edge_color(d["max_score"]) for u, v, d in H.edges(data=True)]
        ew = [3 if (u, v) in highlight else 1 for u, v in H.edges]
        nx.draw_networkx_edges(H, pos, ax=ax, edge_color=ecol, width=ew, arrows=True, arrowsize=12,
                               connectionstyle="arc3,rad=0.08")
        nx.draw_networkx_nodes(H, pos, ax=ax, node_color=colors, node_size=sizes, edgecolors="#222222")
        nx.draw_networkx_labels(H, pos, ax=ax, font_size=7)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def safe(s: str) -> str:
    return html.escape(str(s))
