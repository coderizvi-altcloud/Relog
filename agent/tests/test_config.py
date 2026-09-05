"""Unit tests for relog_agent.config."""

import json
from pathlib import Path

from relog_agent.config import AgentConfig, _parse_simple_conf


def test_from_dict_simple():
    cfg = AgentConfig.from_dict({"log_path": ["logs/a.log"], "batch_size": 10, "url": "u"})
    assert cfg.log_paths == [Path("logs/a.log")]
    assert cfg.batch_size == 10
    assert cfg.url == "u"


def test_from_dict_single_string_path():
    cfg = AgentConfig.from_dict({"log_paths": "app.log"})
    assert cfg.log_paths == [Path("app.log")]


def test_parse_simple_conf(tmp_path: Path):
    conf = tmp_path / "relog.toml"
    conf.write_text(
        "# comment\n"
        "log_paths = logs/a.log, logs/b.log\n"
        "url = \"https://relog.example.com\"\n"
        "batch_size = 100\n"
    )
    data = _parse_simple_conf(conf.read_text())
    assert data["log_paths"] == ["logs/a.log", "logs/b.log"]
    assert data["url"] == "https://relog.example.com"
    assert data["batch_size"] == "100"


def test_from_file_json(tmp_path: Path):
    f = tmp_path / "conf.json"
    f.write_text(json.dumps({"log_paths": ["a.log"], "flush_seconds": 2.0}))
    cfg = AgentConfig.from_file(f)
    assert cfg.log_paths == [Path("a.log")]
    assert cfg.flush_seconds == 2.0


def test_apply_env_overrides(monkeypatch):
    monkeypatch.setenv("RELOG_URL", "https://env.example.com")
    monkeypatch.setenv("RELOG_API_KEY", "env-key")
    cfg = AgentConfig()
    cfg.apply_env()
    assert cfg.url == "https://env.example.com"
    assert cfg.api_key == "env-key"