"""Command-line interface for relog-agent.

Examples::

    relog-agent --log logs/app.log --api-key relog_xxx --url https://relog.example.com
    relog-agent --discover --project-dir /path/to/project     # auto-find logs
    relog-agent --config ./relog.toml --once                   # ship current content once
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import __version__
from .agent import create_agent
from .config import AgentConfig, preload_env_from_dotenv
from .discovery import discover_logs
from .exceptions import AuthenticationError, RelogError, ShippingError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="relog-agent",
        description=(
            "Tail log files and analyze them. Provide your Relog API key to send "
            "to the Relog server, OR your own Groq API key to analyze locally "
            "without a Relog server."
        ),
    )
    parser.add_argument("--version", action="version", version=f"relog-agent {__version__}")
    parser.add_argument("-l", "--log", action="append", default=[],
                        help="log file(s) to tail (repeatable)")
    parser.add_argument("-d", "--discover", action="store_true",
                        help="auto-discover log files instead of requiring --log")
    parser.add_argument("--project-dir", default=".",
                        help="directory to search when using --discover (default: .)")
    parser.add_argument("--config", default=None,
                        help="JSON or key=value config file (defaults, env, flags override)")
    parser.add_argument("-u", "--url", default=None, help="Relog backend base URL")
    key_group = parser.add_mutually_exclusive_group()
    key_group.add_argument("--api-key", "--token", dest="api_key", default=None,
                           help="Relog API key, e.g. 'relog_...' (or RELOG_API_KEY)")
    key_group.add_argument("--groq-api-key", dest="groq_api_key", default=None,
                           help="your own free Groq key, e.g. 'gsk_...' (get one at "
                                "https://console.groq.com/keys) to analyze locally "
                                "(or GROQ_API_KEY/GROK_API_KEY)")
    parser.add_argument("--groq-model", default=None,
                        help="Groq model for local analysis "
                             "(default: qwen/qwen3.8-27b)")
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--flush-seconds", type=float, default=None)
    parser.add_argument("--source-prefix", default=None,
                        help="prefix prepended to file names as the source id")
    parser.add_argument("--once", action="store_true",
                        help="read current file content once, list every error "
                             "with its fix, then exit")
    parser.add_argument("--print-reports", action="store_true",
                        help="pretty-print each analyzed error report "
                             "(now the default; kept for compatibility)")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="do not print detected errors as they happen")
    parser.add_argument("--json", action="store_true",
                        help="print reports as JSON lines instead of human text")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def _build_report_handler(args: argparse.Namespace):
    """Return the on_report printer for the flag matrix, or None for --quiet."""
    if not (args.json or args.print_reports or not args.quiet):
        return None

    def handler(report: dict) -> None:
        if args.json:
            print(json.dumps(report))
        else:
            src = report.get("source", "unknown")
            print(f"[{report.get('level', 'error').upper()}] "
                  f"{src} line {report.get('line_no', 0)}: {report.get('error')}")
            print(report.get("summary", ""))
            print("---", flush=True)

    return handler


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="[agent] %(levelname)s %(message)s",
    )

    # Pick up GROQ_API_KEY from backend/.env (or a local .env) so the user's
    # pasted key "just works" — real env vars still win.
    preload_env_from_dotenv()

    # Resolve log paths: --log beats --discover.
    log_paths = [Path(p) for p in args.log]
    if not log_paths:
        if args.discover:
            log_paths = discover_logs(args.project_dir)
            if log_paths:
                print(f"[agent] discovered {len(log_paths)} log file(s):")
                for p in log_paths:
                    print(f"  - {p}")
        if not log_paths:
            print("error: no log files given. Use --log PATH or --discover.", file=sys.stderr)
            return 2

    # Credentials: a Relog key (backend mode) OR a Groq key (local mode).
    # Prefer explicit flags, fall back to env/config file values.
    base = AgentConfig()
    base.apply_env()
    if args.config:
        base = AgentConfig.from_file(args.config).apply_env()
    api_key = args.api_key or base.api_key
    groq_key = args.groq_api_key or base.groq_api_key
    mode = "local" if groq_key and not api_key else ("backend" if api_key else None)
    if not mode:
        print(
            "error: no AI key detected.\n"
            "\n"
            "  Option A — get your own FREE Groq key (recommended):\n"
            "     1. Open https://console.groq.com/keys and sign in (it's free)\n"
            "     2. Click 'Create API key' and copy the gsk_... key\n"
            "     3. Pass it here with:  --groq-api-key gsk_...\n"
            "        (or export GROQ_API_KEY=gsk_... before running)\n"
            "  Option B — point at a Relog backend with:  --api-key relog_...\n",
            file=sys.stderr,
        )
        return 2

    overrides = {
        "batch_size": args.batch_size,
        "flush_seconds": args.flush_seconds,
        "source_prefix": args.source_prefix,
        "groq_api_key": groq_key,
        "groq_model": args.groq_model,
    }
    try:
        agent = create_agent(
            log_paths,
            url=args.url or base.url,
            api_key=api_key,
            config_file=args.config,
            **{k: v for k, v in overrides.items() if v is not None},
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    # Print an agent-side summary for every detected error in real time.
    # This is the default: the agent shows what it finds while it tails.
    handler = _build_report_handler(args)
    if handler is not None:
        reports_seen = 0

        def counting_handler(report: dict) -> None:
            nonlocal reports_seen
            reports_seen += 1
            handler(report)

        agent.on_report = counting_handler

    try:
        agent.run(once=args.once)
    except AuthenticationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ShippingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except RelogError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.once and handler is not None:
        print(
            f"[agent] done — flagged {reports_seen} error line(s); "
            f"{'the list above shows each error with its fix.' if reports_seen else 'clean logs.'}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())