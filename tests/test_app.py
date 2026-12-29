"""Смоук-тест интерфейса без браузера: python -m pytest -q tests/test_app.py"""
from streamlit.testing.v1 import AppTest


def test_app_runs_on_demo():
    at = AppTest.from_file("../app.py", default_timeout=240)
    at.run()
    assert not at.exception
    labels = [m.label for m in at.metric]
    assert "Транзакций" in labels and "Счетов" in labels
    [r for r in at.radio if r.label == "Показать"][0].set_value("Счета").run()
    assert not at.exception
    [b for b in at.button if "Объясни" in b.label][0].click().run()
    assert not at.exception
