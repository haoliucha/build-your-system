import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from activity.claude_collector import collect
from activity.common import Event, Report, parse_review_mit
from activity.goals import attach_goals
from activity.projects import ProjectResolver, UNKNOWN, build_board, norm

NOW = """---
updated: 2026-11-04
---
# 当前状态

## 主线
1. **公司与收款（最高优先级）**：很长的说明，提到了 [[10-Projects/奇镜/README]]。
2. **@handle 账号运营**：说明。
3. **奇镜与 xStudio**：说明。

## 阻塞（待本人）
1. **不是主线**：说明。
"""


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.vault = self.root / "vault"
        for name in ("奇镜", "X-Studio", "成立公司", "账号体系"):
            (self.vault / "10-Projects" / name).mkdir(parents=True)
        (self.vault / "60-Memory").mkdir()
        (self.vault / "50-GTD").mkdir()
        (self.vault / "60-Memory/now.md").write_text(NOW, encoding="utf-8")
        (self.vault / "50-GTD/active.md").write_text("# 活跃任务\n", encoding="utf-8")
        (self.vault / "50-GTD/done.md").write_text("# 已完成\n", encoding="utf-8")
        self.resolver = ProjectResolver(self.vault)

    def repo(self, name, readme=None):
        path = self.root / name
        (path / ".git").mkdir(parents=True)
        if readme is not None:
            (path / "README.md").write_text(readme, encoding="utf-8")
        return path


class ProjectNameTests(Base):
    def test_readme_title_resolves_to_vault_project_with_different_directory_name(self):
        repo = self.repo("montagist-app", "# 奇镜 · 内容创作控制台\n")
        self.assertEqual(self.resolver.name_of_repo(repo), "奇镜")
        repo = self.repo("biz/x", "# xStudio（朱墨视觉 Epic）\n")
        self.assertEqual(self.resolver.name_of_repo(repo), "X-Studio")

    def test_repo_without_project_file_keeps_its_own_name(self):
        self.assertEqual(self.resolver.name_of_repo(self.repo("deck", "# Deck\n\n说明\n")), "Deck")

    def test_heading_inside_code_fence_is_not_a_name_and_overview_fills_in(self):
        repo = self.repo("douk-web", "This is Next.js\n\n```bash\n# or\nyarn dev\n```\n")
        (repo / "CLAUDE.md").write_text("# CLAUDE.md\n\n## 项目概述\n\nDouDown（下载工具）- 说明\n", encoding="utf-8")
        self.assertEqual(self.resolver.name_of_repo(repo), "DouDown")

    def test_session_titles_do_not_rename_a_repo(self):
        repo = self.repo("douk-web", "no heading\n")
        self.resolver.note_sessions([{"cwd": str(repo), "titled": True, "name": "接入金数据收款：定价页"}])
        self.assertEqual(self.resolver.name_of_repo(repo), "douk-web")

    def test_directory_name_is_the_last_resort(self):
        self.assertEqual(self.resolver.name_of_repo(self.repo("plain")), "plain")

    def test_project_readme_can_declare_its_repo(self):
        repo = self.repo("weird", "# Something Else\n")
        (self.vault / "10-Projects/奇镜/README.md").write_text(f"---\nrepo: {repo}\n---\n# 奇镜\n", encoding="utf-8")
        self.assertEqual(ProjectResolver(self.vault).name_of_repo(repo), "奇镜")


class AttributionTests(Base):
    def attr(self, **kwargs):
        kwargs.setdefault("title", "某会话")
        kwargs.setdefault("cwds", [str(self.vault)])
        return self.resolver.attribute(**kwargs)

    def test_git_directory_decides_and_worktree_folds_into_repo(self):
        repo = self.repo("montagist-app", "# 奇镜 · 控制台\n")
        worktree = repo / ".claude/worktrees/feature"
        worktree.mkdir(parents=True)
        result = self.attr(cwds=[str(worktree)], touched=[f"{self.vault}/10-Projects/账号体系/a.md"])
        self.assertEqual((result["project"], result["source"]), ("奇镜", "cwd"))

    def test_vault_session_follows_project_files_it_reads(self):
        result = self.attr(touched=["10-Projects/账号体系/a.md"] * 4)
        self.assertEqual((result["project"], result["source"]), ("账号体系", "touched"))

    def test_resource_folder_without_project_directory(self):
        result = self.attr(touched=[f"{self.vault}/30-Resources/assets/收款申请/a.md"] * 50
                           + [f"{self.vault}/10-Projects/成立公司/b.md"] * 6
                           + [f"{self.vault}/50-GTD/active.md"] * 25)
        self.assertEqual(result["project"], "支付")
        self.assertEqual(result["candidates"], ["成立公司"])

    def test_bookkeeping_files_say_nothing(self):
        result = self.attr(touched=[f"{self.vault}/50-GTD/active.md", f"{self.vault}/60-Memory/now.md"])
        self.assertEqual((result["project"], result["source"]), (UNKNOWN, "none"))

    def test_unknown_project_stays_unknown_instead_of_guessing(self):
        result = self.attr(title="HomePod 音频延迟", cwds=[str(self.root / "scratch")])
        self.assertEqual(result, {"project": UNKNOWN, "source": "none", "candidates": []})

    def test_session_touching_several_projects_is_not_forced_into_one(self):
        result = self.attr(touched=["10-Projects/奇镜/a.md", "10-Projects/X-Studio/b.md", str(self.root / "scratch/c.md")])
        self.assertEqual(result["project"], UNKNOWN)
        self.assertEqual(set(result["candidates"]), {"奇镜", "X-Studio"})

    def test_btw_session_is_left_to_confirm_even_in_a_repo(self):
        repo = self.repo("deck", "# Deck\n")
        result = self.attr(title="btw: 权限烦死了", cwds=[str(repo)])
        self.assertEqual((result["project"], result["candidates"]), (UNKNOWN, ["Deck"]))

    def test_mit_link_life_tag_and_title_are_later_fallbacks(self):
        self.assertEqual(self.attr(mit_projects=["奇镜"])["source"], "mit")
        self.assertEqual(self.attr(domain="#life")["project"], "生活")
        self.assertEqual(self.attr(title="奇镜 问题")["source"], "title")

    def test_mit_project_comes_from_link_tag_then_title(self):
        of = self.resolver.project_of_mit
        self.assertEqual(of({"raw": "办 → [[30-Resources/assets/收款申请/办理总览]]", "title": "办"}), "支付")
        self.assertEqual(of({"raw": "迁移 → [[10-Projects/账号体系/教训]] #indie", "title": "迁移"}), "账号体系")
        self.assertEqual(of({"raw": "修瓷砖 #life", "title": "修瓷砖"}), "生活")
        self.assertEqual(of({"raw": "深测 xStudio #indie", "title": "深测 xStudio"}), "X-Studio")
        self.assertIsNone(of({"raw": "买菜", "title": "买菜"}))


def flow(project, goal, minutes, time_range="10:00-10:30", category="unplanned", mit=()):
    return {"project": project, "goal": goal, "session": goal, "duration_min": minutes, "messages": 1,
            "time_range": time_range, "category": category, "mit_match": list(mit), "project_source": "cwd",
            "project_candidates": []}


def report(day, flows, details=()):
    return Report(date=day, origin="claude-local", flow=flows, mit={"details": list(details)})


class BoardTests(Base):
    def board(self, *reports):
        return build_board(list(reports), self.resolver)

    def group(self, board, project):
        return next(group for group in board["groups"] if group["project"] == project)

    def test_mainlines_lead_in_now_order_with_real_names(self):
        board = self.board(report("2026-11-04", [flow("Deck", "控制台", 30), flow("账号体系", "迁移", 60)]))
        self.assertEqual([group["project"] for group in board["groups"]],
                         ["支付", "@handle", "奇镜", "X-Studio", "账号体系", "Deck"])
        self.assertEqual(self.group(board, "支付")["note"], "主线 · 最高优先级 · 无项目文件")
        self.assertEqual(self.group(board, "@handle")["note"], "主线")
        self.assertEqual(self.group(board, "奇镜")["mainline_title"], "奇镜与 xStudio")

    def test_zero_investment_mainline_and_mit_still_have_rows(self):
        details = [{"title": "深测奇镜", "status": "open", "project": "奇镜", "carried": "10-20"},
                   {"title": "买菜", "status": "open", "project": None}]
        board = self.board(report("2026-11-04", [flow("Deck", "控制台", 30)], details))
        qijing = self.group(board, "奇镜")
        self.assertEqual(qijing["minutes"], 0)
        self.assertEqual([(row["item"], row["plan"], row["minutes"]) for row in qijing["rows"]], [("深测奇镜", "MIT 遗留", 0)])
        self.assertIn("mainline_zero", [signal["code"] for signal in qijing["signals"]])
        self.assertEqual(self.group(board, UNKNOWN)["rows"][0]["item"], "买菜")
        self.assertEqual(board["mit"]["total"], 1)
        self.assertEqual(board["mit"]["carried"], 1)

    def test_row_shared_by_two_mits_is_counted_once(self):
        details = [{"title": "甲", "status": "open", "project": "奇镜"}, {"title": "乙", "status": "open", "project": "奇镜"}]
        board = self.board(report("2026-11-04", [flow("奇镜", "段", 40, category="mit", mit=["甲", "乙"])], details))
        self.assertEqual(self.group(board, "奇镜")["minutes"], 40)
        self.assertEqual(board["counted_min"], 40)

    def test_share_excludes_life_and_routine_but_includes_unknown(self):
        board = self.board(report("2026-11-04", [
            flow("奇镜", "甲", 75), flow(UNKNOWN, "乙", 25), flow("生活", "瓷砖", 100),
            flow("日常", "复盘", 50, category="routine"),
        ]))
        self.assertEqual(board["counted_min"], 100)
        self.assertEqual(self.group(board, "奇镜")["share_pct"], 75)
        self.assertEqual(self.group(board, UNKNOWN)["share_pct"], 25)
        self.assertEqual(self.group(board, "生活")["note"], "不计占比")
        self.assertEqual(board["routine_min"], 50)

    def codes(self, board, project):
        return {signal["code"] for signal in self.group(board, project)["signals"]}

    def test_priority_signals_at_thresholds(self):
        low = self.board(report("2026-11-04", [flow("支付", "收款", 19), flow("奇镜", "验收", 81)]))
        self.assertIn("priority_low", self.codes(low, "支付"))
        self.assertTrue({"top_not_priority", "mostly_unplanned"} <= self.codes(low, "奇镜"))
        fine = self.board(report("2026-11-04", [flow("支付", "收款", 60), flow("奇镜", "验收", 40)]))
        self.assertNotIn("priority_low", self.codes(fine, "支付"))
        self.assertNotIn("top_not_priority", self.codes(fine, "奇镜"))

    def test_unknown_share_signal_at_threshold(self):
        over = self.board(report("2026-11-04", [flow(UNKNOWN, "乙", 16), flow("奇镜", "甲", 84)]))
        self.assertIn("unknown_high", self.codes(over, UNKNOWN))
        under = self.board(report("2026-11-04", [flow(UNKNOWN, "乙", 15), flow("奇镜", "甲", 85)]))
        self.assertNotIn("unknown_high", self.codes(under, UNKNOWN))

    def test_no_project_file_needs_real_investment_and_skips_accounts(self):
        short = self.board(report("2026-11-04", [flow("Deck", "问一句", 5)]))
        self.assertNotIn("no_project_file", self.codes(short, "Deck"))
        days = self.board(report("2026-11-03", [flow("Deck", "问一句", 5)]), report("2026-11-04", [flow("Deck", "问一句", 5)]))
        self.assertIn("no_project_file", self.codes(days, "Deck"))
        account = self.board(report("2026-11-04", [flow("handle", "发推", 90)]))
        self.assertNotIn("no_project_file", self.codes(account, "@handle"))
        self.assertEqual(self.group(account, "@handle")["minutes"], 90)

    def test_slots_have_minutes_and_dates_only_for_merged_reviews(self):
        single = self.board(report("2026-11-04", [flow("奇镜", "甲", 5, "13:35-13:35"), flow("奇镜", "乙", 9, "13:01-14:16")]))
        self.assertEqual(sorted(row["slots"][0] for row in self.group(single, "奇镜")["rows"]), ["13:01-14:16", "13:35"])
        merged = self.board(report("2026-11-03", [flow("奇镜", "甲", 5, "00:21-14:07")]),
                            report("2026-11-04", [flow("奇镜", "甲", 5, "11:30")]))
        self.assertEqual(self.group(merged, "奇镜")["rows"][0]["slots"], ["11-03 00:21-14:07", "11-04 11:30"])

    def test_names_compare_without_separators(self):
        self.assertEqual(norm("X-Studio"), norm("xstudio"))
        self.assertEqual(norm("@haoliucha"), norm("HaoLiuCha"))


class ReviewMitTests(Base):
    ACTIVE = """## 今日重点 (MIT) - 2026-11-05

- [ ] **新任务甲** #indie

### 11-01 MIT 遗留（未完成）
- [ ] **修瓷砖** #life

### 10-20 MIT 遗留
- [ ] **深测奇镜** #indie

## 下一步行动
- [ ] 不是 MIT
"""
    DONE = "- [x] **确认付款** #indie ✅ 2026-11-04\n  - 11-01 MIT。已绑卡。\n"

    def write(self):
        (self.vault / "50-GTD/active.md").write_text(self.ACTIVE, encoding="utf-8")
        (self.vault / "50-GTD/done.md").write_text(self.DONE, encoding="utf-8")

    def by_title(self, value):
        return {detail["title"]: detail for detail in parse_review_mit(self.vault, value)["details"]}

    def test_day_without_header_falls_back_to_latest_mit(self):
        self.write()
        result = parse_review_mit(self.vault, date(2026, 11, 3))
        self.assertEqual(result["from_date"], "2026-11-01")
        details = {detail["title"]: detail for detail in result["details"]}
        self.assertTrue(details["确认付款"]["stale"])
        self.assertEqual(details["确认付款"]["status"], "done")
        self.assertEqual(details["修瓷砖"]["carried"], "11-01")

    def test_carried_section_is_not_part_of_the_days_own_mit(self):
        self.write()
        details = self.by_title(date(2026, 11, 5))
        self.assertFalse(details["新任务甲"].get("carried"))
        self.assertEqual(details["深测奇镜"]["carried"], "10-20")
        self.assertNotIn("不是 MIT", details)

    def test_carried_items_later_than_the_review_day_are_ignored(self):
        self.write()
        self.assertEqual(set(self.by_title(date(2026, 10, 25))), {"深测奇镜"})

    def test_carried_items_do_not_count_toward_completion(self):
        self.write()
        item = report("2026-11-05", [])
        attach_goals(item, parse_review_mit(self.vault, date(2026, 11, 5)), self.resolver)
        self.assertEqual(item.mit["completion"]["rate"], "0/1")

    def test_title_mentioning_review_in_a_repo_is_development_not_routine(self):
        repo = self.repo("build-your-system", "# Build Your System\n")
        def row(cwd, name):
            event = Event(time="10:00", ts="2026-11-04T02:00:00+00:00", origin="claude-local", session_id=name,
                          session_name=name, project="", cwd=str(cwd), content="开始")
            item = Report(date="2026-11-04", origin="claude-local", timeline=[event],
                          sessions=[{"id": name, "origin": "claude-local", "name": name, "titled": True, "cwd": str(cwd)}])
            attach_goals(item, {"details": []}, self.resolver)
            return item.flow[0]
        development = row(repo, "o-review 复盘重设计")
        self.assertEqual((development["category"], development["project"]), ("unplanned", "Build Your System"))
        review = row(self.vault, "今晚 o-review（含记忆消融）")
        self.assertEqual((review["category"], review["project"]), ("routine", "日常"))

    def test_stale_mit_needs_more_than_one_shared_word(self):
        event = Event(time="10:00", ts="2026-11-03T02:00:00+00:00", origin="claude-local", session_id="s",
                      session_name="Hidawn银行账户申请", project="vault", cwd=str(self.vault), content="继续")
        item = Report(date="2026-11-03", origin="claude-local", timeline=[event],
                      sessions=[{"id": "s", "origin": "claude-local", "name": event.session_name, "titled": True, "cwd": str(self.vault)}])
        stale = {"title": "Vercel 付款 Hidawn 确认", "item": "Vercel 付款 Hidawn 确认", "status": "open", "stale": True, "notes": ""}
        attach_goals(item, {"details": [stale]}, self.resolver)
        self.assertEqual(item.flow[0]["mit_match"], [])
        self.assertEqual(event.touched, [])


class CollectorAndCliTests(Base):
    def transcript(self):
        vault = str(self.vault)
        write_jsonl(self.root / "claude/projects/v/bank.jsonl", [
            {"type": "custom-title", "customTitle": "Hidawn银行账户申请"},
            {"type": "user", "sessionId": "bank", "cwd": vault, "timestamp": "2026-11-02T02:19:00Z", "uuid": "u1",
             "message": {"content": "Paddle 回信了"}},
            {"type": "assistant", "sessionId": "bank", "timestamp": "2026-11-02T02:20:00Z", "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": f"{vault}/30-Resources/assets/收款申请/办理总览.md"}},
                {"type": "tool_use", "name": "Bash", "input": {"command": "grep x 30-Resources/assets/收款申请/操作日志.md"}},
            ]}},
            {"type": "user", "sessionId": "bank", "cwd": vault, "timestamp": "2026-11-03T02:19:00Z", "uuid": "u2",
             "message": {"content": "继续"}},
        ])

    def test_collector_keeps_reads_for_attribution(self):
        self.transcript()
        collected = collect(date(2026, 11, 2), home=self.root / "claude", vault=self.vault)
        self.assertEqual(len(collected.timeline[0].touched), 2)

    def run_cli(self, *args):
        output = subprocess.check_output(
            [sys.executable, str(SCRIPTS / "analyze-activity.py"), *args, "--host", "claude", "--json-only",
             "--claude-home", str(self.root / "claude"), "--vault", str(self.vault)], text=True)
        return json.loads(output)

    def test_single_day_cli_attributes_read_only_session(self):
        self.transcript()
        result = self.run_cli("2026-11-02")
        self.assertEqual(result["flow"][0]["project"], "支付")
        self.assertEqual(result["flow"][0]["project_source"], "touched")
        self.assertEqual(result["project_board"]["groups"][0]["rows"][0]["slots"], ["10:19"])
        self.assertEqual(result["timeline"][0]["touched"], [])

    def test_since_aggregates_days_with_dated_slots(self):
        self.transcript()
        result = self.run_cli("2026-11-03", "--since", "2026-11-02")
        self.assertEqual([day["date"] for day in result["days"]], ["2026-11-02", "2026-11-03"])
        slots = {slot for group in result["project_board"]["groups"] for row in group["rows"] for slot in row["slots"]}
        self.assertIn("11-02 10:19", slots)

    def test_since_after_target_is_rejected(self):
        process = subprocess.run(
            [sys.executable, str(SCRIPTS / "analyze-activity.py"), "2026-11-01", "--since", "2026-11-02",
             "--vault", str(self.vault)], capture_output=True, text=True)
        self.assertNotEqual(process.returncode, 0)


if __name__ == "__main__":
    unittest.main()
