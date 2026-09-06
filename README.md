# Relog — Log Intelligence

Relog watches your log files, spots the error lines and explains each one in
plain language — what it means, the likely cause, and the next step to fix it —
using **your** AI key (free [Groq](https://console.groq.com/keys)).

- **Agent** *(this README)* — runs on the machine that has the logs and prints
  every error + fix live, or as a one-shot list.
- **Dashboard & backend API** — optional web UI with a live feed, persist and
  watch sources; use the agent standalone with zero setup.

## How the agent works

The agent is a small Python CLI. It tails a log file like `tail -f`, batches
the lines, detects error-level lines (ERROR / FATAL / WARNING / exceptions /
marker words like "timeout", "connection refused", "traceback") and asks Groq
to explain each one. With `--once` it reads the file once, prints the full
list of errors with their fixes, and exits.

## 1. Install (from anywhere)

```bash
pip install "relog-agent @ git+https://github.com/coderizvi-altcloud/Relog.git#subdirectory=agent"
```

Because the repo is private, authenticate once on the machine:

```bash
gh auth login        # or a GitHub PAT with 'repo' scope
```

Works on any machine with Python ≥ 3.10 (only dependency: `httpx`).

## 2. Get a free Groq API key

1. Open <https://console.groq.com/keys> and sign in (it's free).
2. Click **Create API key**, give it a name, copy the `gsk_...` key.
3. Hand it to the agent — either flag or env var:

```bash
export GROQ_API_KEY=gsk_...            # simplest, hides it from shell history
relog-agent --log app.log --once --groq-api-key gsk_...   # or pass it directly
```

> The agent authenticates the key on first use — a rejected key surfaces as an
> `AuthenticationError` immediately, so you know it wasn't accepted.

## 3. Use it

```bash
# ⭐ One-shot: list every error in a log file, each with its fix
relog-agent --log /var/log/app/server.log --once

# Auto-find every log in a project and analyze them all once
relog-agent --discover --project-dir ~/myproject --once

# Continuous: watch a file forever, print each new error + fix as it appears
relog-agent --log /var/log/app/server.log

# Ship to a Relog server instead of local analysis
relog-agent --log app.log --api-key relog_xxx --url https://relog.example.com
```

Example output (`--once`):

```
[ERROR] server.log line 1: 2026-09-06 10:00:02 ERROR Database connection refused on 5432
Meaning: The application attempted to establish a TCP connection to PostgreSQL...
Likely cause: The database service is not running or a firewall is blocking...
Next step: Verify the database service status and check firewall rules...
---
[agent] done — flagged 4 error line(s); the list above shows each error with its fix.
```

## Options

| Flag | Meaning |
|------|---------|
| `-l, --log PATH` | log file(s) to tail (repeatable) |
| `-d, --discover` | auto-discover log files in `--project-dir` |
| `--once` | read current content once, list errors + fixes, exit |
| `--groq-api-key gsk_...` | your Groq key (or `GROQ_API_KEY` env) |
| `--groq-model MODEL` | model override (default `qwen/qwen3.8-27b`) |
| `--api-key relog_...` | Relog server key (backend mode) |
| `--url URL` | Relog backend base URL |
| `--json` | emit reports as JSON lines |
| `-q, --quiet` | suppress per-error printing |
| `-v, --verbose` | extra logging |

The agent also auto-loads a `.env` in the current directory or the repo's
`backend/.env` (real env vars always win).

## Config file

`--config relog.toml` (or `.json`) merges with env + flags (flags win):

```toml
log_paths = ["logs/app.log", "var/log/server.log"]
url = "https://relog.example.com"
api_key = "relog_xxxx"
batch_size = 100
flush_seconds = 3
```

## Use as SDK

```python
from relog_agent import AgentConfig, RelogAgent, discover_logs

agent = RelogAgent(AgentConfig(
    log_paths=discover_logs("./my-service"),
    groq_api_key="gsk_...",   # or rely on GROQ_API_KEY
))
agent.on_report = lambda report: print(report)
agent.run(once=True)
```

## Troubleshooting

- **401 / rejected key** — re-check the key at <https://console.groq.com/keys>.
- **"no AI key detected"** — pass `--groq-api-key` or set `GROQ_API_KEY`.
- **Model not found** — your account's model list changes; run
  `relog-agent --log x.log --once --groq-model <model>`, or check available
  models at <https://console.groq.com/>.
- **No errors reported** — the file's existing lines are only seen with
  `--once`; continuous mode watches for *new* lines.

## Backend & dashboard

The repo also ships a FastAPI backend + web dashboard (live SSE feed, saved
history, backend-side watchers). Docs for that part are being added.