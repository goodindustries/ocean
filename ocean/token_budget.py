"""Soft hourly token budget — Ocean tracks usage; warns in-feed (orchestration, not user math)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .backends import get_codegen_backend, load_prefs

_LEDGER = "token_ledger.json"
_CHARACTER_LEDGER = "character_token_ledger.json"
_PROVIDER_LIMIT_CACHE = "provider_limit_cache.json"
_WINDOW_S = 3600
DEFAULT_PROVIDER_BUDGET_FRACTION = 0.30
_CACHE_TTL_S = 3600

DEFAULT_CHARACTER_WEIGHTS: dict[str, float] = {
    "Moroni": 1.0,
    "Q": 1.0,
    "Edna": 1.0,
    "Mario": 1.0,
    "Tony": 1.0,
}

EFFORT_TOKEN_ESTIMATES: dict[str, int] = {
    "XS": 8_000,
    "S": 20_000,
    "M": 45_000,
    "L": 90_000,
    "XL": 160_000,
}


@dataclass(frozen=True)
class BudgetPlan:
    backend: str
    provider_tokens_per_day: int | None
    provider_tokens_per_hour: int | None
    active_tokens_per_day: int | None
    active_tokens_per_hour: int | None
    fraction: float
    used_recent: int
    used_today: int
    remaining_day: int | None
    remaining_hour: int | None
    round_tokens: int | None
    source: str
    probe_status: str = ""


def _ledger_path(cwd: Path | None = None) -> Path:
    root = cwd or Path.cwd()
    d = root / ".ocean"
    d.mkdir(parents=True, exist_ok=True)
    return d / _LEDGER


def _character_ledger_path(cwd: Path | None = None) -> Path:
    root = cwd or Path.cwd()
    d = root / ".ocean"
    d.mkdir(parents=True, exist_ok=True)
    return d / _CHARACTER_LEDGER


def _provider_limit_cache_path(cwd: Path | None = None) -> Path:
    root = cwd or Path.cwd()
    d = root / ".ocean"
    d.mkdir(parents=True, exist_ok=True)
    return d / _PROVIDER_LIMIT_CACHE


def budget_fraction(cwd: Path | None = None) -> float:
    raw = os.getenv("OCEAN_TOKEN_BUDGET_FRACTION", "").strip()
    if not raw:
        raw = str(load_prefs(cwd).get("token_budget_fraction") or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_PROVIDER_BUDGET_FRACTION
    if value <= 0:
        return DEFAULT_PROVIDER_BUDGET_FRACTION
    return min(1.0, value)


def _int_pref_or_env(cwd: Path | None, env_names: list[str], pref_path: list[str]) -> int | None:
    for name in env_names:
        raw = os.getenv(name, "").strip()
        if raw:
            try:
                value = int(raw)
                return value if value > 0 else None
            except ValueError:
                return None
    data: Any = load_prefs(cwd)
    for part in pref_path:
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    if data is None:
        return None
    try:
        value = int(data)
        return value if value > 0 else None
    except (TypeError, ValueError):
        return None


def provider_tokens_per_day(cwd: Path | None = None, backend: str | None = None) -> tuple[int | None, str]:
    """Gross provider daily token allowance before Ocean's budget fraction.

    Real limits are key/project-, model-, and tier-specific. Ocean honors explicit
    daily settings first, derives from TPM/hourly settings next, then uses live
    provider response headers only if the provider exposes numeric limits.
    """
    b = (backend or get_codegen_backend(cwd)).strip().lower()
    env_day_key = "OCEAN_" + b.upper().replace("-", "_") + "_TOKENS_PER_DAY"
    day_envs = [env_day_key, "OCEAN_PROVIDER_TOKENS_PER_DAY"]
    if b in {"gemini_api", "openai_api", "claude"}:
        short = {"gemini_api": "GEMINI", "openai_api": "OPENAI", "claude": "CLAUDE"}[b]
        day_envs.insert(1, f"OCEAN_{short}_TPD")
    daily = _int_pref_or_env(
        cwd,
        day_envs,
        ["provider_token_limits_per_day", b],
    )
    if daily is not None:
        return daily, env_day_key if os.getenv(env_day_key) else "provider_token_limits_per_day"

    prefs = load_prefs(cwd)
    if isinstance(prefs.get("provider_tokens_per_day"), int):
        return int(prefs["provider_tokens_per_day"]), "provider_tokens_per_day"

    hourly, source = _provider_tokens_per_hour_direct(cwd, b)
    if hourly is not None:
        return hourly * 24, source + "*24h"
    if b in {"cursor_handoff", "dry_plan_only"}:
        return 0, "no_llm_provider"
    return None, source


def provider_tokens_per_hour(cwd: Path | None = None, backend: str | None = None) -> tuple[int | None, str]:
    """Gross provider hourly token allowance, derived from daily key-tier capacity."""
    daily, source = provider_tokens_per_day(cwd, backend)
    if daily is None:
        return None, source
    return max(0, daily // 24), source + "/24h"


def _provider_tokens_per_hour_direct(cwd: Path | None, backend: str) -> tuple[int | None, str]:
    b = backend
    env_key = "OCEAN_" + b.upper().replace("-", "_") + "_TOKENS_PER_HOUR"
    explicit = _int_pref_or_env(cwd, [env_key, "OCEAN_PROVIDER_TOKENS_PER_HOUR"], ["provider_token_limits_per_hour", b])
    if explicit is not None:
        return explicit, env_key if os.getenv(env_key) else "provider_token_limits_per_hour"

    prefs = load_prefs(cwd)
    if isinstance(prefs.get("provider_tokens_per_hour"), int):
        return int(prefs["provider_tokens_per_hour"]), "provider_tokens_per_hour"

    if b in {"openai_api", "codex"}:
        tpm = _int_pref_or_env(cwd, ["OCEAN_OPENAI_TPM"], ["openai_tpm"])
        if tpm is not None:
            return tpm * 60, "openai_tpm"
    elif b == "gemini_api":
        tpm = _int_pref_or_env(cwd, ["OCEAN_GEMINI_TPM"], ["gemini_tpm"])
        if tpm is not None:
            return tpm * 60, "gemini_tpm"
    elif b == "claude":
        total = _int_pref_or_env(cwd, ["OCEAN_CLAUDE_TPM"], ["claude_tpm"])
        if total is not None:
            return total * 60, "claude_tpm"
        itpm = _int_pref_or_env(cwd, ["OCEAN_ANTHROPIC_ITPM"], ["anthropic_itpm"])
        otpm = _int_pref_or_env(cwd, ["OCEAN_ANTHROPIC_OTPM"], ["anthropic_otpm"])
        if itpm is not None or otpm is not None:
            return ((itpm or 0) + (otpm or 0)) * 60, "anthropic_itpm_otpm"

    live = probe_provider_tokens_per_hour(cwd, b)
    if live.get("tokens_per_hour"):
        return int(live["tokens_per_hour"]), str(live.get("source") or "live_provider_probe")
    return None, str(live.get("status") or "key_tier_limit_unknown")


def _parse_limit_headers(headers: dict[str, str]) -> tuple[int | None, str]:
    """Best-effort parse of provider rate-limit headers into tokens/hour."""
    normalized = {str(k).lower(): str(v) for k, v in headers.items()}
    candidates = [
        "x-ratelimit-limit-tokens",
        "x-ratelimit-limit-tokens-minute",
        "x-ratelimit-limit-input-tokens",
        "x-ratelimit-limit-output-tokens",
        "anthropic-ratelimit-tokens-limit",
        "anthropic-ratelimit-input-tokens-limit",
        "anthropic-ratelimit-output-tokens-limit",
    ]
    total = 0
    source: list[str] = []
    for key in candidates:
        raw = normalized.get(key)
        if not raw:
            continue
        try:
            value = int(float(raw))
        except ValueError:
            continue
        if value > 0:
            total += value
            source.append(key)
    if total > 0:
        return total * 60, "+".join(source)
    return None, ""


def probe_provider_tokens_per_hour(cwd: Path | None = None, backend: str | None = None) -> dict[str, Any]:
    """Probe the provider with the active key and cache any numeric rate limit headers.

    Gemini currently returns service-tier metadata but not numeric TPM/RPM headers
    on successful lightweight calls. In that case the cached status is useful, but
    Ocean still requires explicit key-tier limits before budgeted autonomy runs.
    """
    b = (backend or get_codegen_backend(cwd)).strip().lower()
    path = _provider_limit_cache_path(cwd)
    cached = _load_ledger(path)
    by_backend = cached.get("providers") if isinstance(cached.get("providers"), dict) else {}
    entry = by_backend.get(b) if isinstance(by_backend, dict) else None
    now = time.time()
    if isinstance(entry, dict):
        try:
            if now - float(entry.get("t", 0)) < _CACHE_TTL_S:
                return dict(entry)
        except (TypeError, ValueError):
            pass

    result: dict[str, Any] = {"t": now, "backend": b, "tokens_per_hour": None, "status": "not_probed"}
    if b == "gemini_api":
        result.update(_probe_gemini_limit_headers())
    else:
        result["status"] = "no_live_probe_for_backend"

    data = _load_ledger(path)
    providers = data.setdefault("providers", {})
    if not isinstance(providers, dict):
        providers = {}
        data["providers"] = providers
    providers[b] = result
    try:
        _save_ledger(path, data)
    except OSError:
        pass
    return result


def _probe_gemini_limit_headers() -> dict[str, Any]:
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not key:
        return {"status": "missing_gemini_key"}
    try:
        import httpx

        from .backends import get_gemini_model

        model = get_gemini_model().strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:countTokens"
        resp = httpx.post(
            url,
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            json={"contents": [{"parts": [{"text": "ping"}]}]},
            timeout=10,
        )
        headers = dict(resp.headers)
        tph, source = _parse_limit_headers(headers)
        body: dict[str, Any] = {}
        try:
            body = resp.json()
        except Exception:
            body = {}
        status = "ok_limit_headers" if tph else "ok_no_numeric_limit_headers"
        if resp.status_code >= 400:
            status = f"http_{resp.status_code}"
        return {
            "status": status,
            "http_status": resp.status_code,
            "tokens_per_hour": tph,
            "source": source or status,
            "gemini_total_tokens_probe": body.get("totalTokens"),
        }
    except Exception as exc:
        return {"status": "probe_error", "error": str(exc)[:300]}


def explicit_budget_cap(cwd: Path | None = None) -> int | None:
    """User-set active hourly cap. This bypasses provider defaults."""
    raw = os.getenv("OCEAN_TOKEN_BUDGET_PER_HOUR", "").strip()
    if not raw:
        p = load_prefs(cwd).get("token_budget_per_hour")
        if p is None:
            return None
        raw = str(p).strip()
    try:
        v = int(raw)
        return v if v > 0 else None
    except ValueError:
        return None


def explicit_budget_cap_per_day(cwd: Path | None = None) -> int | None:
    """User-set active daily cap. Split into hourly chunks by Ocean."""
    raw = os.getenv("OCEAN_TOKEN_BUDGET_PER_DAY", "").strip()
    if not raw:
        p = load_prefs(cwd).get("token_budget_per_day")
        if p is None:
            return None
        raw = str(p).strip()
    try:
        v = int(raw)
        return v if v > 0 else None
    except ValueError:
        return None


def budget_cap(cwd: Path | None = None, backend: str | None = None) -> int | None:
    """Max tokens Ocean may use per rolling hour."""
    explicit = explicit_budget_cap(cwd)
    if explicit is not None:
        return explicit
    explicit_day = explicit_budget_cap_per_day(cwd)
    if explicit_day is not None:
        return max(1, explicit_day // 24)
    provider_day, _source = provider_tokens_per_day(cwd, backend)
    if provider_day is None or provider_day <= 0:
        return None
    return max(1, int((provider_day * budget_fraction(cwd)) // 24))


def budget_cap_per_day(cwd: Path | None = None, backend: str | None = None) -> int | None:
    """Max tokens Ocean may use per day."""
    explicit_day = explicit_budget_cap_per_day(cwd)
    if explicit_day is not None:
        return explicit_day
    explicit_hour = explicit_budget_cap(cwd)
    if explicit_hour is not None:
        return explicit_hour * 24
    provider_day, _source = provider_tokens_per_day(cwd, backend)
    if provider_day is None or provider_day <= 0:
        return None
    return max(1, int(provider_day * budget_fraction(cwd)))


def _load_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"events": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"events": []}


def _save_ledger(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def usage_recent(path: Path | None = None, *, window_s: int = _WINDOW_S) -> int:
    """Sum of recorded tokens in the last ``window_s`` seconds."""
    p = path or _ledger_path()
    now = time.time()
    data = _load_ledger(p)
    events = data.get("events") or []
    if not isinstance(events, list):
        return 0
    total = 0
    kept: list[dict[str, Any]] = []
    for e in events:
        if not isinstance(e, dict):
            continue
        try:
            t = float(e.get("t", 0))
            n = int(e.get("n", 0))
        except (TypeError, ValueError):
            continue
        if now - t <= window_s:
            total += max(0, n)
            kept.append({"t": t, "n": n})
    if len(kept) != len(events):
        data["events"] = kept
        try:
            _save_ledger(p, data)
        except OSError:
            pass
    return total


def note_usage(tokens: int, cwd: Path | None = None, *, backend: str | None = None, persona: str | None = None) -> None:
    """Append a token estimate (call from codegen / LLM wrappers when available)."""
    if tokens <= 0:
        return
    p = _ledger_path(cwd)
    data = _load_ledger(p)
    ev = data.setdefault("events", [])
    if not isinstance(ev, list):
        ev = []
        data["events"] = ev
    row: dict[str, Any] = {"t": time.time(), "n": int(tokens)}
    if backend:
        row["backend"] = backend
    if persona:
        row["persona"] = persona
    ev.append(row)
    # cap list size
    if len(ev) > 2000:
        data["events"] = ev[-2000:]
    try:
        _save_ledger(p, data)
    except OSError:
        pass


def note_character_usage(persona: str, tokens: int, cwd: Path | None = None) -> None:
    """Track estimated character budget usage separately from provider token usage."""
    if tokens <= 0 or not persona:
        return
    p = _character_ledger_path(cwd)
    data = _load_ledger(p)
    ev = data.setdefault("events", [])
    if not isinstance(ev, list):
        ev = []
        data["events"] = ev
    ev.append({"t": time.time(), "persona": persona, "n": int(tokens)})
    if len(ev) > 2000:
        data["events"] = ev[-2000:]
    try:
        _save_ledger(p, data)
    except OSError:
        pass


def usage_recent_by_persona(cwd: Path | None = None, *, window_s: int = _WINDOW_S) -> dict[str, int]:
    p = _character_ledger_path(cwd)
    now = time.time()
    data = _load_ledger(p)
    events = data.get("events") or []
    totals: dict[str, int] = {}
    kept: list[dict[str, Any]] = []
    if not isinstance(events, list):
        return totals
    for e in events:
        if not isinstance(e, dict):
            continue
        try:
            t = float(e.get("t", 0))
            n = max(0, int(e.get("n", 0)))
        except (TypeError, ValueError):
            continue
        persona = str(e.get("persona") or "").strip()
        if not persona:
            continue
        if now - t <= window_s:
            totals[persona] = totals.get(persona, 0) + n
            kept.append({"t": t, "persona": persona, "n": n})
    if len(kept) != len(events):
        data["events"] = kept
        try:
            _save_ledger(p, data)
        except OSError:
            pass
    return totals


def estimate_tokens_for_effort(effort: str) -> int:
    raw = os.getenv(f"OCEAN_TOKEN_ESTIMATE_{effort.upper()}", "").strip()
    if raw:
        try:
            return max(100, int(raw))
        except ValueError:
            pass
    return EFFORT_TOKEN_ESTIMATES.get(effort.upper(), EFFORT_TOKEN_ESTIMATES["M"])


def build_budget_plan(
    cwd: Path | None = None,
    *,
    backend: str | None = None,
    interval_seconds: int = 300,
) -> BudgetPlan:
    root = cwd or Path.cwd()
    b = backend or get_codegen_backend(root)
    provider, source = provider_tokens_per_hour(root, b)
    provider_day, day_source = provider_tokens_per_day(root, b)
    explicit = explicit_budget_cap(root)
    explicit_day = explicit_budget_cap_per_day(root)
    active = explicit if explicit is not None else budget_cap(root, b)
    active_day = budget_cap_per_day(root, b)
    if explicit is not None:
        source = "token_budget_per_hour"
    elif explicit_day is not None:
        source = "token_budget_per_day/24h"
    elif provider_day is not None:
        source = day_source + "*fraction/24h"
    used = usage_recent(_ledger_path(root))
    used_today = usage_recent(_ledger_path(root), window_s=86_400)
    remaining = None if active is None else max(0, active - used)
    remaining_day = None if active_day is None else max(0, active_day - used_today)
    round_tokens = None
    if active is not None:
        round_tokens = max(1, int(active * max(1, interval_seconds) / 3600))
        if remaining is not None:
            round_tokens = min(round_tokens, remaining)
        if remaining_day is not None:
            round_tokens = min(round_tokens, remaining_day)
    return BudgetPlan(
        backend=b,
        provider_tokens_per_day=provider_day,
        provider_tokens_per_hour=provider,
        active_tokens_per_day=active_day,
        active_tokens_per_hour=active,
        fraction=budget_fraction(root),
        used_recent=used,
        used_today=used_today,
        remaining_day=remaining_day,
        remaining_hour=remaining,
        round_tokens=round_tokens,
        source=source,
        probe_status=source if active is None else "",
    )


def character_weights(cwd: Path | None = None) -> dict[str, float]:
    data = load_prefs(cwd).get("character_token_weights")
    weights = dict(DEFAULT_CHARACTER_WEIGHTS)
    if isinstance(data, dict):
        for key, raw in data.items():
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if value > 0:
                weights[str(key)] = value
    return weights


def character_budget_status(
    cwd: Path | None,
    active_tokens_per_hour: int | None,
) -> dict[str, dict[str, int | float]]:
    weights = character_weights(cwd)
    total_weight = sum(weights.values()) or 1.0
    used = usage_recent_by_persona(cwd)
    out: dict[str, dict[str, int | float]] = {}
    for persona, weight in weights.items():
        hourly = None if active_tokens_per_hour is None else int(active_tokens_per_hour * (weight / total_weight))
        consumed = used.get(persona, 0)
        out[persona] = {
            "weight": weight,
            "hourly_budget": hourly or 0,
            "used_recent": consumed,
            "remaining_hour": max(0, (hourly or 0) - consumed) if active_tokens_per_hour is not None else 0,
        }
    return out


def format_budget_plan(plan: BudgetPlan) -> str:
    if plan.active_tokens_per_hour is None:
        return (
            f"backend={plan.backend}; key-tier token limit unknown "
            f"({plan.source}); set OCEAN_{plan.backend.upper()}_TOKENS_PER_HOUR, "
            f"OCEAN_{plan.backend.upper()}_TOKENS_PER_DAY, provider_token_limits_per_day, "
            "provider_tokens_per_day, OCEAN_TOKEN_BUDGET_PER_DAY, or OCEAN_TOKEN_BUDGET_PER_HOUR"
        )
    provider_day = (
        f"{plan.provider_tokens_per_day:,}/day"
        if plan.provider_tokens_per_day is not None
        else "unknown/day"
    )
    provider = (
        f"{plan.provider_tokens_per_hour:,}/hr"
        if plan.provider_tokens_per_hour is not None
        else "unknown"
    )
    remaining = plan.remaining_hour if plan.remaining_hour is not None else 0
    remaining_day = plan.remaining_day if plan.remaining_day is not None else 0
    round_tokens = plan.round_tokens if plan.round_tokens is not None else 0
    return (
        f"backend={plan.backend}; key tier≈{provider_day} → {provider}; "
        f"Ocean cap={plan.active_tokens_per_day:,}/day → {plan.active_tokens_per_hour:,}/hr "
        f"({int(plan.fraction * 100)}%, {plan.source}); used≈{plan.used_recent:,}; "
        f"remaining≈{remaining:,}/hr and {remaining_day:,}/day; this round≈{round_tokens:,}"
    )


def feed_status_if_needed(
    feed: Callable[[str], None],
    cwd: Path | None = None,
) -> None:
    """One line: budget state when configured (user never has to calculate)."""
    cap = budget_cap(cwd)
    if cap is None:
        return
    used = usage_recent(_ledger_path(cwd))
    pct = min(100, int(100 * used / cap)) if cap else 0
    if used >= cap:
        feed(
            f"🌊 Ocean: Token budget (rolling hour): ~{used:,} / {cap:,} — **at or over cap**. "
            "I'll pace codegen; you can raise OCEAN_TOKEN_BUDGET_PER_HOUR or docs/ocean_prefs.json."
        )
    elif used >= int(cap * 0.85):
        feed(
            f"🌊 Ocean: Token budget (rolling hour): ~{used:,} / {cap:,} ({pct}%) — approaching limit; pacing work."
        )
    else:
        feed(f"🌊 Ocean: Token budget (rolling hour): ~{used:,} / {cap:,} ({pct}%) — Ocean is tracking; you just drive goals.")
