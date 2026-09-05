# relog-agent

Ship log files from **any project** to the [Relog](https://github.com/yourorg/relog)
API, which detects error lines and explains them via Groq — or analyze **on
the machine itself** using your own Groq key, with no Relog server at all.

The agent is the piece that runs *on the machine where your logs live*. It
tails log files like `tail -f`, batches the lines, and either streams them to
the Relog backend or analyzes them locally. Install it into a project you want
monitoring — no changes to your app's code required.

## Which key do I give it?

You have two modes; pick whichever fits, just don't pass both:

| Mode     | What to pass            | Where analysis runs            |
|----------|-------------------------|--------------------------------|
| Backend  | `--api-key relog_...`   | your Relog server (uses its AI) |
| Local    | `--groq-api-key gsk_...`| **this machine** (your Groq key) |

- **Relog key** — issue one at your backend's `POST /api/v1/keys`, or via the
  dashboard. Logs are sent to the server, which explains errors and persists
  the reports against your account.
- **Groq key** — if you don't have a Relog account/key, plug in your own
  Groq key and the agent analyzes the logs *locally*, returning the same JSON
  (no Relog server running required). `GROQ_API_KEY` / `GROK_API_KEY` env vars
  are also picked up.

If you pass neither key, the agent refuses with instructions.

## Install

```bash
pip install ./agent            # base (relog-key / backend mode)
pip install "./agent[local]"   # + Groq SDK for the local mode
```

Requires Python ≥ 3.10 and `httpx`.

## Configure

Three sources, merged in order (later wins):

1. **Config file** — `--config relog.toml` (or `.json`)
2. **Environment** — `RELOG_URL`, `RELOG_API_KEY`, `RELOG_BATCH_SIZE`, `RELOG_FLUSH_SECONDS`
3. **CLI flags**

Example `relog.toml`:

```toml
log_paths = ["logs/app.log", "var/log/server.log"]
url = "https://relog.example.com"
api_key = "relog_xxxx"
batch_size = 100
flush_seconds = 3
```

## Run

```bash
# Stream forever from one file
relog-agent --log logs/app.log --api-key relog_xxx --url https://relog.example.com

# Auto-discover log files in the current project
relog-agent --discover --project-dir ./myapp --api-key relog_xxx --url ...

# Ship current file content once, then exit (good for CI or one-off checks)
relog-agent --log ./logs/error.log --api-key relog_xxx --url ... --once --print-reports

# Emit analyzed reports as JSON lines (pipe to jq, logstash, etc.)
relog-agent --log app.log --api-key relog_xxx --url ... --json
```

Background it with your favourite supervisor:

```bash
nohup relog-agent --config ./relog.toml > /var/log/relog-agent.log 2>&1 &
```

## Use as an SDK

```python
from relog_agent import AgentConfig, RelogAgent, discover_logs

cfg = AgentConfig(
    log_paths=discover_logs("./my-service", max_depth=2),
    url="https://relog.example.com",
    api_key="relog_xxx",
    flush_seconds=2,
)

agent = RelogAgent(cfg)
agent.on_report = lambda report: print(report)  # stream reports to your app

agent.run()          # blocking
# agent.start(); agent.stop()   # or run in a background thread
```

### Hooks

- `agent.on_report(report: dict) -> None` — called for every analyzed error
  report returned by the backend, as soon as it is detected.

### Errors

- `AuthenticationError` — the API key was rejected (401/403).
- `ShippingError` — a batch could not be delivered after retries.

Both subclass `relog_agent.RelogError`.

## Behind the scenes

```
their machine                          your Relog backend
┌──────────────────────────┐   batch    ┌───────────────────────────┐
│ LogTailer (tail -f)      │ ─────────► │ POST /api/v1/logs/stream   │
│ batch + retry/backoff    │            │ LangGraph + Groq analysis  │
│ returns JSON reports     │ ◄───────── │ saved to Postgres/SQLite   │
└──────────────────────────┘            └───────────────────────────┘
```

The agent never sees your Groq key and your backend never touches their
files — each side only handles what it owns.