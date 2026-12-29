"""Собирает сайт в один файл site/index.html (движок + интерфейс + vis-network + демо-данные).
Запуск: python scripts/build_site.py"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "site" / "src"


def vis_js() -> str:
    local = SRC / "vendor" / "vis-network.min.js"
    if not local.exists():
        import pyvis
        lib = Path(pyvis.__file__).parent / "templates" / "lib" / "vis-9.1.2" / "vis-network.min.js"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text(lib.read_text(encoding="utf-8"), encoding="utf-8")
    return local.read_text(encoding="utf-8")


def safe(js: str) -> str:
    return js.replace("</script", "<\\/script")


import sys

CDN = "--cdn" in sys.argv  # лёгкая версия: vis-network грузится с CDN (для деплоя одним файлом)
VIS_CDN = ('<script src="https://cdn.jsdelivr.net/npm/vis-network@9.1.9/standalone/umd/vis-network.min.js"></script>\n'
           '<script>window.vis||document.write(\'<script src="https://unpkg.com/vis-network@9.1.9/standalone/umd/'
           'vis-network.min.js"><\\/script>\')</script>')
html = (SRC / "index.template.html").read_text(encoding="utf-8")
if CDN:
    html = html.replace("<script>/*VIS*/</script>", VIS_CDN)
demo = (ROOT / "data" / "transactions.csv").read_text(encoding="utf-8")
html = (html.replace("/*VIS*/", safe(vis_js()))
            .replace("/*ENGINE*/", safe((SRC / "engine.js").read_text(encoding="utf-8")))
            .replace("/*DEMO*/", json.dumps(demo, ensure_ascii=False).replace("</", "<\\/"))
            .replace("/*APP*/", safe((SRC / "app.js").read_text(encoding="utf-8"))))
out = ROOT / "site" / ("dist" if CDN else "") / "index.html"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(html, encoding="utf-8")
print(f"saved {out} ({os.path.getsize(out) // 1024} KB)")
