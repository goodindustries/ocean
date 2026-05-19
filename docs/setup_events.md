# Setup events JSONL (TUI / Toad integration)

Each `ocean` / `ocean chat` session writes **`logs/events-YYYYMMDD-HHMMSS.jsonl`**
(`OCEAN_EVENTS_FILE`). External terminals (e.g. a Toad fork) can **tail** this file for
picker UI without parsing the feed.

## Envelope

```json
{
  "event": "setup",
  "ts": "2026-05-11T12:00:00+00:00",
  "phase": "setup",
  "kind": "phase_start | phase_end | question | answer | info",
  "id": "welcome | backend_choice | project_clarify | codegen_backend | …"
}
```

**Never** includes API keys, tokens, or full secrets.

## Typical phase order (default product path)

1. `welcome`
2. `project_root` (optional directory confirm)
3. `backend_choice` / `codegen_backend`
4. `credentials`
5. `project_clarify` (Moroni NLP via `ocean/core/onboarding.py`)
6. REPL (`ocean>`) — user may set `schedule 10m`, then `exit`
7. Autonomous loop (`run_round` on interval from `docs/ocean_prefs.json` or `.ocean/autonomy.json`)

## MCP (non-TTY hosts)

- `ocean_set_codegen_backend` — persist backend without stdin prompts
- `ocean_health` — probes + `valid_codegen_backends` + recovery hints

## Autonomy prefs

- `.ocean/autonomy.json` — `interval_seconds`, `paused`
- `docs/ocean_prefs.json` — `autonomy_interval_seconds` (default 300)

REPL commands: `schedule 10m`, `status`, `pause`, `resume`, `start`.

Legacy full wizard: `ocean chat --full`.
