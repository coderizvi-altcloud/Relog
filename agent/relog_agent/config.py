"""Configuration for a RelogAgent: log paths, backend URL, API key, batching.

Precedence (lowest to highest): defaults < config file < environment < code.
"""

from __future__ import annotations

import json
import logging
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_URL = "http://localhost:8000"


@dataclass
class AgentConfig:
    log_paths: list[Path] = field(default_factory=list)
    url: str = DEFAULT_URL
    api_key: str = ""
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    batch_size: int = 50
    flush_seconds: float = 5.0
    source_prefix: str = ""
    retry_max: int = 5
    retry_base_seconds: float = 1.0
    request_timeout: float = 20.0

    # -- construction helpers -------------------------------------------------

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentConfig":
        cfg = cls()
        for key in (
            "url",
            "api_key",
            "groq_api_key",
            "groq_model",
            "batch_size",
            "flush_seconds",
            "source_prefix",
            "retry_max",
            "retry_base_seconds",
            "request_timeout",
        ):
            if key in data:
                setattr(cfg, key, data[key])
        raw = data.get("log_paths") or data.get("log_path") or []
        if isinstance(raw, str):
            raw = [raw]
        cfg.log_paths = [Path(p) for p in raw]
        return cfg

    @classmethod
    def from_file(cls, path: Path | str) -> "AgentConfig":
        """Load from JSON or a minimal ``key = value`` conf file."""
        p = Path(path).expanduser()
        text = p.read_text(encoding="utf-8")
        if p.suffix == ".json":
            data: dict[str, Any] = json.loads(text)
        else:
            data = _parse_simple_conf(text)
        warnings = []
        if data.get("api_key") and p.exists():
            try:
                mode = p.stat().st_mode
                if mode & (stat.S_IRWXG | stat.S_IRWXO):
                    warnings.append(
                        f"config file {p} is readable by group/others but contains an "
                        f"API key; restrict it with `chmod 600 {p}`"
                    )
            except OSError:
                pass
        if warnings:
            logging.getLogger("relog_agent").warning("; ".join(warnings))
        return cls.from_dict(data)

    def apply_env(self, env: dict[str, str] | None = None) -> "AgentConfig":
        env = env or os.environ
        if env.get("RELOG_URL"):
            self.url = env["RELOG_URL"]
        if env.get("RELOG_API_KEY"):
            self.api_key = env["RELOG_API_KEY"]
        if env.get("GROQ_API_KEY"):
            self.groq_api_key = env["GROQ_API_KEY"]
        elif env.get("GROK_API_KEY"):
            self.groq_api_key = env["GROK_API_KEY"]
        if env.get("GROQ_MODEL"):
            self.groq_model = env["GROQ_MODEL"]
        if env.get("RELOG_BATCH_SIZE"):
            self.batch_size = int(env["RELOG_BATCH_SIZE"])
        if env.get("RELOG_FLUSH_SECONDS"):
            self.flush_seconds = float(env["RELOG_FLUSH_SECONDS"])
        return self


def _parse_simple_conf(text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if "," in value:
            value = [v.strip() for v in value.split(",")]
        data[key] = value
    return data


def load_env_file(path: str | Path) -> dict[str, str]:
    """Parse a ``.env``-style file into a dict of ``str`` values.

    Comments and blank lines are skipped, quotes are stripped. If the file
    does not exist, an empty dict is returned. This lets the agent pick up
    keys like ``GROQ_API_KEY`` from the repo's ``backend/.env`` without the
    user exporting anything manually.
    """
    p = Path(path).expanduser()
    if not p.is_file():
        return {}
    data = _parse_simple_conf(p.read_text(encoding="utf-8"))
    return {key: value for key, value in data.items() if isinstance(value, str)}


def preload_env_from_dotenv() -> None:
    """Fill ``os.environ`` from nearby ``.env`` files when unset.

    Real environment variables always win (``setdefault``). Sources, in order:
    ``.env`` in the current directory, then the repo's ``backend/.env``.
    """
    repo_backend_env = Path(__file__).resolve().parents[2] / "backend" / ".env"
    for candidate in (Path.cwd() / ".env", repo_backend_env):
        for key, value in load_env_file(candidate).items():
            os.environ.setdefault(key, value)