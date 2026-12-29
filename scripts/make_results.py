"""Пересчитывает results.csv в корне репозитория тем же движком, что и интерфейс.

Запуск:  python scripts/make_results.py [путь_к_csv]
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trace_lite.engine import analyze, results_frame  # noqa: E402
from trace_lite.loader import load_transactions  # noqa: E402

src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "transactions.csv"
lr = load_transactions(src)
if not lr.ok:
    sys.exit("Ошибка загрузки: " + "; ".join(lr.errors))
res = analyze(lr.df)
out = results_frame(res)
out.to_csv(ROOT / "results.csv", index=False)
print(f"results.csv: {len(out)} операций, из них с риском ≥ 70: {(out.risk_score >= 70).sum()}")

# заодно — полная таблица с причинами (удобно для PDF и проверки)
res.tx.drop(columns=["reasons"]).to_csv(ROOT / "data" / "results_with_reasons.csv", index=False, encoding="utf-8-sig")
res.accounts.drop(columns=["reasons"]).to_csv(ROOT / "data" / "accounts_scores.csv", index=False, encoding="utf-8-sig")
