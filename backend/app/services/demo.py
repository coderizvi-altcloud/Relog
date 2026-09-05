"""Demo runner: continuously tail a log file and explain the errors it finds.

Usage:
    cd backend && python -m app.services.demo --log /var/log/app.log
    or from the project root:
    python -m backend.app.services.demo --log /var/log/app.log
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Make ``app`` importable when run from the project root.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from .explainer import build_explainer
from .ingester import LogIngester
from .pipeline import RelogPipeline

CONTEXT_LINES = 4


def main() -> None:
    parser = argparse.ArgumentParser(description="Continuously analyze a log file for errors.")
    parser.add_argument("--log", default=os.getenv("RELOG_LOG", "/tmp/relog-demo.log"),
                        help="path to the log file to tail (default: env RELOG_LOG)")
    args = parser.parse_args()

    explainer = build_explainer()
    pipeline = RelogPipeline(explainer=explainer)

    ingester = LogIngester(args.log)
    ingester.start()
    print(f"[relog] tailing {args.log} (LLM={'on' if explainer else 'off'})")
    if explainer is None:
        print("[relog] GROQ_API_KEY not set - flagging errors without explanations.")

    line_no = 0
    for line in ingester.lines():
        reports = pipeline.process([line], start_at=line_no)
        line_no += 1
        for report in reports:
            print("\n--- error detected ---")
            print(str(report))


if __name__ == "__main__":
    main()