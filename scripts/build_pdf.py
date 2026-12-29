"""Собирает PDF-описание решения: docs/TRACE_Lite_description.pdf.

Запуск: python scripts/build_pdf.py
Числа подставляются из движка в шаблон docs/description.template.html, затем страница печатается
в PDF через Chrome / Chromium / Edge в безголовом режиме (путь можно задать переменной CHROME).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trace_lite.engine import analyze  # noqa: E402
from trace_lite.loader import load_transactions  # noqa: E402
from trace_lite.metrics import evaluate  # noqa: E402
from trace_lite.synthetic import generate  # noqa: E402

DOCS = ROOT / "docs"
CANDIDATES = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]


def find_browser() -> str:
    for c in [os.environ.get("CHROME")] + CANDIDATES:
        if c and (shutil.which(c) or Path(c).exists()):
            return shutil.which(c) or c
    sys.exit("Не найден Chrome/Chromium/Edge. Укажите путь в переменной CHROME.")


def numbers() -> dict:
    res = analyze(load_transactions(ROOT / "data" / "transactions.csv").df)
    tx = res.tx.set_index("transaction_id")
    syn = []
    for seed in range(1, 11):
        d = generate(seed)
        syn.append(evaluate(analyze(load_transactions(d.to_csv(index=False).encode()).df).tx))
    fmt = lambda x: f"{x:.2f}".replace(".", ",")
    return {
        "n_hi": int((res.tx.risk_score >= 70).sum()),
        "n_mid": int(res.tx.risk_score.between(40, 69).sum()),
        "n_acc_hi": int((res.accounts.risk_score >= 70).sum()),
        "r97": int(tx.at["T000097", "risk_score"]),
        "r319": int(tx.at["T000319", "risk_score"]),
        "syn_p": fmt(sum(m["precision"] for m in syn) / len(syn)),
        "syn_r": fmt(sum(m["recall"] for m in syn) / len(syn)),
    }


def main():
    html = (DOCS / "description.template.html").read_text(encoding="utf-8")
    vals = numbers()
    vals["pages"] = html.count('<section class="page')
    for k, v in vals.items():
        html = html.replace("{{" + k + "}}", str(v))
    assert "{{" not in html, "в шаблоне остались незаполненные поля"
    page = DOCS / "description.html"
    page.write_text(html, encoding="utf-8")
    out = DOCS / "TRACE_Lite_description.pdf"
    subprocess.run([find_browser(), "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out}", page.as_uri()], check=True, capture_output=True)
    print("saved", out, vals)


if __name__ == "__main__":
    main()
