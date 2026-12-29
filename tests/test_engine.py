"""Проверки движка: python -m pytest -q"""
from pathlib import Path

import pandas as pd
import pytest

from trace_lite.engine import analyze, results_frame
from trace_lite.loader import load_transactions
from trace_lite.metrics import evaluate
from trace_lite.synthetic import generate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def demo():
    lr = load_transactions(ROOT / "data" / "transactions.csv")
    assert lr.ok
    return analyze(lr.df)


def test_core_numbers(demo):
    assert demo.stats["n_tx"] == 1000
    assert demo.tx["risk_score"].between(0, 100).all()
    assert set(demo.tx["risk_level"]) <= {"низкий", "средний", "высокий"}


def test_every_risky_score_has_reasons(demo):
    risky = demo.tx[demo.tx.risk_score >= 40]
    assert risky["reasons"].apply(lambda r: 1 <= len(r) <= 3).all()
    risky_acc = demo.accounts[demo.accounts.risk_score >= 40]
    assert risky_acc["reasons"].apply(lambda r: 1 <= len(r) <= 3).all()


def test_results_csv_matches_interface(demo):
    saved = pd.read_csv(ROOT / "results.csv")
    assert list(saved.columns) == ["transaction_id", "risk_score"]
    assert len(saved) == 1000
    fresh = results_frame(demo)
    assert saved.equals(fresh), "results.csv устарел — запустите python scripts/make_results.py"


def test_chains_found(demo):
    chains = [c for c in demo.chains if not c["is_cycle"]]
    cycles = [c for c in demo.chains if c["is_cycle"]]
    assert len(chains) >= 1 and len(cycles) >= 1
    assert any(len(c["intermediaries"]) >= 2 for c in chains)


def test_context_alone_never_high():
    """Этика: ночь + новый счёт без поведенческих признаков не дают высокий риск."""
    df = pd.DataFrame({
        "transaction_id": [f"T{i}" for i in range(60)],
        "timestamp": pd.date_range("2026-11-01 03:00", periods=60, freq="7h"),
        "sender_account": [f"A{i % 20}" for i in range(60)],
        "receiver_account": [f"B{i % 15}" for i in range(60)],
        "amount": [5000 + 37 * i for i in range(60)],
        "channel": ["atm"] * 60, "city": ["Актобе"] * 60, "sender_account_age_days": [3] * 60,
    })
    res = analyze(df)
    assert res.tx["risk_score"].max() <= 39


def test_decoys_not_high(demo):
    tx = demo.tx.set_index("transaction_id")
    for t in ["T000277", "T000357", "T000868"]:  # крупные покупки у «магазинов»
        assert tx.at[t, "risk_score"] < 70
    assert (tx[tx.receiver_account == "ACC0058"].query("amount == 5000")["risk_score"] < 70).all()  # сбор денег


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_synthetic_quality(seed):
    df = generate(seed)
    lr = load_transactions(df.to_csv(index=False).encode())
    m = evaluate(analyze(lr.df).tx)
    assert m["recall"] >= 0.95 and m["precision"] >= 0.9


def test_bad_files_do_not_crash():
    assert not load_transactions(b"").ok
    assert not load_transactions(b"\x00\x01garbage").ok
    assert not load_transactions(ROOT / "data" / "broken_example.csv").ok
    lr = load_transactions(ROOT / "data" / "messy_example.csv")
    assert lr.ok and lr.warnings
    analyze(lr.df)  # маленький файл тоже не должен падать
