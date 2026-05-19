"""Token budget ledger (rolling hour)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from ocean import token_budget


def test_note_and_usage_recent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    token_budget.note_usage(100, cwd=tmp_path)
    token_budget.note_usage(50, cwd=tmp_path)
    assert token_budget.usage_recent(token_budget._ledger_path(tmp_path)) == 150


def test_budget_cap_from_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_TOKEN_BUDGET_PER_HOUR", "1000")
    assert token_budget.budget_cap(tmp_path) == 1000


def test_provider_daily_budget_splits_to_hour_and_round(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OCEAN_TOKEN_BUDGET_PER_HOUR", raising=False)
    monkeypatch.setenv("OCEAN_CODEGEN_BACKEND", "gemini_api")
    monkeypatch.setenv("OCEAN_GEMINI_API_TOKENS_PER_DAY", "240000")

    plan = token_budget.build_budget_plan(tmp_path, interval_seconds=300)

    assert plan.provider_tokens_per_day == 240_000
    assert plan.provider_tokens_per_hour == 10_000
    assert plan.active_tokens_per_day == 72_000
    assert plan.active_tokens_per_hour == 3_000
    assert plan.round_tokens == 250


def test_provider_budget_fraction_can_be_overridden(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_CODEGEN_BACKEND", "openai_api")
    monkeypatch.setenv("OCEAN_OPENAI_API_TOKENS_PER_DAY", "240000")
    monkeypatch.setenv("OCEAN_TOKEN_BUDGET_FRACTION", "0.5")

    assert token_budget.budget_cap(tmp_path) == 5_000


def test_explicit_budget_cap_overrides_provider_estimate(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_CODEGEN_BACKEND", "gemini_api")
    monkeypatch.setenv("OCEAN_GEMINI_API_TOKENS_PER_DAY", "240000")
    monkeypatch.setenv("OCEAN_TOKEN_BUDGET_PER_HOUR", "1234")

    plan = token_budget.build_budget_plan(tmp_path, interval_seconds=300)

    assert plan.active_tokens_per_hour == 1234
    assert plan.source == "token_budget_per_hour"


def test_explicit_daily_budget_cap_splits_hourly(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_CODEGEN_BACKEND", "gemini_api")
    monkeypatch.setenv("OCEAN_TOKEN_BUDGET_PER_DAY", "24000")

    plan = token_budget.build_budget_plan(tmp_path, interval_seconds=3600)

    assert plan.active_tokens_per_day == 24000
    assert plan.active_tokens_per_hour == 1000
    assert plan.round_tokens == 1000


def test_provider_daily_budget_accepts_tpd_alias(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_CODEGEN_BACKEND", "gemini_api")
    monkeypatch.setenv("OCEAN_GEMINI_TPD", "240000")

    assert token_budget.provider_tokens_per_day(tmp_path)[0] == 240000


def test_unknown_key_tier_does_not_invent_capacity(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_CODEGEN_BACKEND", "gemini_api")
    monkeypatch.delenv("OCEAN_GEMINI_API_TOKENS_PER_DAY", raising=False)
    monkeypatch.delenv("OCEAN_GEMINI_API_TOKENS_PER_HOUR", raising=False)
    monkeypatch.delenv("OCEAN_GEMINI_TPM", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    plan = token_budget.build_budget_plan(tmp_path, interval_seconds=300)

    assert plan.provider_tokens_per_day is None
    assert plan.active_tokens_per_hour is None


def test_character_budget_status_balances_personas(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    token_budget.note_character_usage("Q", 100, cwd=tmp_path)

    status = token_budget.character_budget_status(tmp_path, 10_000)

    assert status["Q"]["hourly_budget"] == 2000
    assert status["Q"]["used_recent"] == 100
    assert status["Edna"]["hourly_budget"] == 2000


def test_prune_old_events(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    p = token_budget._ledger_path(tmp_path)
    past = time.time() - 7200
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"events": [{"t": past, "n": 999}, {"t": time.time(), "n": 1}]}),
        encoding="utf-8",
    )
    assert token_budget.usage_recent(p) == 1
