#!/usr/bin/env python3
"""唯一活动分析入口，支持 Claude Code、Codex 或两者。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from activity.claude_collector import collect as collect_claude
from activity.codex_collector import collect as collect_codex
from activity.common import GMT8, merge_reports, parse_date_arg, parse_review_mit, render_board, render_json, render_text
from activity.goals import attach_goals
from activity.projects import ProjectResolver, build_board


def _host(explicit: str) -> str:
    if explicit != "auto":
        return explicit
    configured = os.environ.get("ASSISTANT_HOST", "").strip().lower()
    if configured in {"claude", "codex", "all"}:
        return configured
    return "claude" if "CLAUDECODE" in os.environ else "codex"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="分析 Claude Code / Codex 本地活动")
    parser.add_argument("target_date", nargs="?", help="日期 YYYY-MM-DD，默认 GMT+8 今天")
    parser.add_argument("--since", help="合并复盘的起始日期 YYYY-MM-DD，到 target_date 为止逐日分析并汇总总表")
    parser.add_argument("--host", choices=("auto", "claude", "codex", "all"), default="all")
    parser.add_argument("--json-only", action="store_true")
    parser.add_argument("--claude-home", default=str(Path.home() / ".claude"))
    parser.add_argument("--codex-home", default=str(Path.home() / ".codex"))
    parser.add_argument("--vault", default=str(Path.cwd()))
    args = parser.parse_args(argv)
    try:
        target = parse_date_arg(args.target_date)
    except ValueError as exc:
        parser.error(str(exc))
    selected = _host(args.host)
    vault = Path(args.vault)
    resolver = ProjectResolver(vault)
    try:
        first = parse_date_arg(args.since) if args.since else target
    except ValueError as exc:
        parser.error(str(exc))
    if first > target:
        parser.error("--since 不能晚于结束日期")

    reports = []
    for offset in range((target - first).days + 1):
        day = first + timedelta(days=offset)
        parts = []
        if selected in {"claude", "all"}:
            parts.append(collect_claude(day, home=Path(args.claude_home), vault=vault))
        if selected in {"codex", "all"}:
            parts.append(collect_codex(day, home=Path(args.codex_home), vault=vault))
        report = merge_reports(parts) if len(parts) > 1 else parts[0]
        attach_goals(report, parse_review_mit(vault, day), resolver)
        reports.append(report)
    board = build_board(reports, resolver)

    if not args.since:
        report = reports[0]
        report.project_board = board
        if args.json_only:
            print(render_json(report))
        else:
            print(render_text(report))
            print("=== ACTIVITY_DATA ===")
            print(render_json(report))
            print("=== END ===")
        return 0

    combined = {"since": first.isoformat(), "until": target.isoformat(), "project_board": board,
                "days": [json.loads(render_json(report)) for report in reports]}
    payload = json.dumps(combined, ensure_ascii=False, indent=2)
    if args.json_only:
        print(payload)
    else:
        for report in reports:
            print(render_text(report))
        print("\n".join(render_board(board)))
        print("=== ACTIVITY_DATA ===")
        print(payload)
        print("=== END ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
