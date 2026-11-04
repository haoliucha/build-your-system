"""Project attribution for activity rows and the 项目 × 计划 × 实际 board.

项目不需要登记：`10-Projects/` 下的目录和会话所在的 Git 仓库就是项目。目录名与真实名字不同时，
依次取项目 README 的 `repo:` 声明、仓库 README 一级标题、CLAUDE.md / AGENTS.md 的项目概述、目录名。
归属顺序见 `ProjectResolver.attribute`；判定不了的进「待确认」，不猜。
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .common import repo_root
from .vault_paths import INBOX_DIR, GTD_DIR, MEMORY_DIR, NOW_FILE, PROJECTS_DIR, RESOURCE_PROJECTS

UNKNOWN = "待确认"
LIFE = "生活"
MAJORITY = 0.5
MAINLINE_RE = re.compile(r"^\d+\.\s+\*\*(?P<title>.+?)\*\*", re.MULTILINE)
HANDLE_RE = re.compile(r"@[\w-]+")
OVERVIEW_RE = re.compile(r"^##+\s*(?:项目概述|项目简介|Project Overview|Overview)\s*\n+(.+)$", re.MULTILINE | re.IGNORECASE)
OVERVIEW_NAME_SPLIT_RE = re.compile(r"[（(，,：:。]|\s+[-–—]\s+|\s+(?:is|是)\s+|是一")
WIKI_LINK_RE = re.compile(r"\[\[([^\]|#]+)")
H1_SPLIT_RE = re.compile(r"\s+[·\-–—|]\s+|[（(：:]")
BOOKKEEPING = (INBOX_DIR, GTD_DIR, MEMORY_DIR)
HIGHEST_MARK = "最高优先级"

# 信号阈值（占比按计入投入的分钟数算，不含日常和生活）。
PRIORITY_LOW_PCT = 20
TOP_SHARE_PCT = 40
UNPLANNED_MIN = 60
UNPLANNED_PCT = 80
NO_FILE_MIN = 30
NO_FILE_DAYS = 2
UNKNOWN_PCT = 15


def norm(name: str) -> str:
    """Compare names ignoring case and separators: X-Studio = xStudio, @haoliucha = haoliucha."""
    return re.sub(r"[\s_@-]", "", str(name)).lower()


def is_btw(title: str) -> bool:
    return str(title).lower().startswith("btw")


def _readme_h1(repo: Path) -> str:
    """First level-1 heading outside code fences, without its subtitle."""
    try:
        text = (repo / "README.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and line.startswith("# "):
            return H1_SPLIT_RE.split(line[2:].strip())[0].strip()
    return ""


def _overview_name(repo: Path) -> str:
    """Product name opening the overview section of the repo's agent instructions."""
    for filename in ("CLAUDE.md", "AGENTS.md"):
        try:
            match = OVERVIEW_RE.search((repo / filename).read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            continue
        name = OVERVIEW_NAME_SPLIT_RE.split(match.group(1).strip())[0].strip() if match else ""
        if 2 <= len(name) <= 30:
            return name
    return ""


def _frontmatter_value(text: str, key: str) -> str:
    match = re.match(r"---\n(.*?)\n---", text, re.DOTALL)
    found = re.search(rf"^{key}:\s*(.+)$", match.group(1), re.MULTILINE) if match else None
    return found.group(1).strip().strip("'\"") if found else ""


class ProjectResolver:
    def __init__(self, vault: Path):
        self.vault = Path(vault).expanduser().resolve()
        self.home = Path.home().resolve()
        self.vault_projects: dict[str, str] = {}
        self.declared_repos: dict[str, str] = {}
        self.active_repos: set[Path] = set()
        self._repo_names: dict[str, str] = {}
        root = self.vault / PROJECTS_DIR
        for path in sorted(root.iterdir()) if root.is_dir() else ():
            if not path.is_dir() or path.name.startswith("."):
                continue
            self.vault_projects[norm(path.name)] = path.name
            try:
                declared = _frontmatter_value((path / "README.md").read_text(encoding="utf-8"), "repo")
            except (OSError, UnicodeError):
                declared = ""
            if declared:
                self.declared_repos[str(Path(declared).expanduser())] = path.name

    def note_sessions(self, sessions: Iterable[dict[str, Any]]) -> None:
        """Repositories with sessions count as known projects when a title names them."""
        self.active_repos.update(repo for repo in (self.repo_of(session.get("cwd", "")) for session in sessions) if repo)

    def repo_of(self, path: str) -> Path | None:
        """Nearest Git repository holding the path, worktrees folded; never the Vault or home."""
        if not path:
            return None
        try:
            current = Path(repo_root(path)).expanduser().resolve()
        except (OSError, RuntimeError):
            return None
        while current not in (self.home, current.parent):
            if current == self.vault:
                return None
            if (current / ".git").exists():
                return current
            current = current.parent
        return None

    def name_of_repo(self, repo: Path) -> str:
        key = str(repo)
        if key not in self._repo_names:
            name = self.declared_repos.get(key) or _readme_h1(repo) or _overview_name(repo) or repo.name
            self._repo_names[key] = self.vault_projects.get(norm(name), name)
        return self._repo_names[key]

    def classify_path(self, path: str) -> str | None:
        """Project name for a touched path, "" for an unrelated file, None when it says nothing."""
        raw = str(path or "").strip()
        if not raw:
            return None
        absolute = Path(raw).expanduser() if raw.startswith(("/", "~")) else self.vault / raw
        try:
            relative = absolute.resolve().relative_to(self.vault).as_posix()
        except (ValueError, OSError, RuntimeError):
            relative = None
        if relative is not None:
            if relative == "." or relative.startswith(BOOKKEEPING):
                return None
            for prefix, name, _ in RESOURCE_PROJECTS:
                if relative.startswith(prefix):
                    return name
            parts = relative.split("/")
            if parts[0] == PROJECTS_DIR and len(parts) > 1:
                return self.vault_projects.get(norm(parts[1]), parts[1])
            return ""
        text = absolute.as_posix()
        if "/.claude/" in text and "/.claude/worktrees/" not in text:
            return None
        if text.startswith(("/tmp/", "/private/tmp/")):
            return None
        repo = self.repo_of(text)
        return self.name_of_repo(repo) if repo else ""

    def known_names(self) -> dict[str, str]:
        names = dict(self.vault_projects)
        for _, name, aliases in RESOURCE_PROJECTS:
            names[norm(name)] = name
        for repo in self.active_repos:
            names.setdefault(norm(self.name_of_repo(repo)), self.name_of_repo(repo))
        return names

    def names_in(self, text: str) -> list[str]:
        """Project names found in the text, in order of appearance."""
        haystack = norm(text)
        hits = [(haystack.find(key), name) for key, name in self.known_names().items() if key and key in haystack]
        for _, name, aliases in RESOURCE_PROJECTS:
            hits.extend((haystack.find(norm(alias)), name) for alias in aliases if norm(alias) in haystack)
        return list(dict.fromkeys(name for _, name in sorted(hits, key=lambda hit: hit[0])))

    def project_of_mit(self, detail: dict[str, Any]) -> str | None:
        raw = detail.get("raw") or detail.get("item", "")
        for link in WIKI_LINK_RE.findall(raw):
            project = self.classify_path(link.strip())
            if project:
                return project
        if "#life" in raw:
            return LIFE
        names = self.names_in(detail.get("title", ""))
        return names[0] if names else None

    def attribute(
        self,
        *,
        title: str,
        cwds: Iterable[str],
        touched: Iterable[str] = (),
        domain: str = "#other",
        mit_projects: Iterable[str | None] = (),
    ) -> dict[str, Any]:
        """工作目录 → 读写的项目文件 → 关联 MIT / 生活标签 → 标题里的项目名 → 待确认。"""
        repos = Counter(str(repo) for repo in map(self.repo_of, cwds) if repo)
        if is_btw(title):
            candidates = [self.name_of_repo(Path(key)) for key in repos]
            return {"project": UNKNOWN, "source": "btw", "candidates": candidates}
        if repos:
            return {"project": self.name_of_repo(Path(repos.most_common(1)[0][0])), "source": "cwd", "candidates": []}
        counts = Counter(self.classify_path(path) for path in touched)
        counts.pop(None, None)
        projects = [name for name, _ in counts.most_common() if name]
        total = sum(counts.values())
        if projects and counts[projects[0]] / total > MAJORITY:
            return {"project": projects[0], "source": "touched", "candidates": projects[1:]}
        linked = list(dict.fromkeys(name for name in mit_projects if name))
        if len(linked) == 1:
            return {"project": linked[0], "source": "mit", "candidates": projects}
        if domain == "#life":
            return {"project": LIFE, "source": "tag", "candidates": projects}
        if not projects:
            named = self.names_in(title)
            if len(named) == 1:
                return {"project": named[0], "source": "title", "candidates": []}
            projects = named
        return {"project": UNKNOWN, "source": "none", "candidates": projects or linked}

    def mainlines(self) -> list[dict[str, Any]]:
        """`## 主线` 的编号粗体标题；后面的长段落不解析，对不上项目时用标题本身。"""
        try:
            text = (self.vault / NOW_FILE).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return []
        block = re.search(r"^## 主线\s*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
        lines = []
        for match in MAINLINE_RE.finditer(block.group(1) if block else ""):
            title = match.group("title").strip()
            bare = re.sub(r"[（(].*?[）)]", "", title).strip()
            handles = HANDLE_RE.findall(bare)
            taken = {norm(handle) for handle in handles}
            lines.append({
                "title": title,
                "highest": HIGHEST_MARK in title,
                "projects": handles + [name for name in self.names_in(bare) if norm(name) not in taken] or [bare],
            })
        if lines and not any(line["highest"] for line in lines):
            lines[0]["highest"] = True
        return lines


def _slot(day: str, time_range: str, multi_day: bool) -> str:
    start, _, end = str(time_range).partition("-")
    slot = start if not end or start == end else f"{start}-{end}"
    return f"{day[5:]} {slot}" if multi_day else slot


def _pct(part: float, whole: float) -> int:
    return int(round(100 * part / whole)) if whole else 0


def _note(group: dict[str, Any]) -> str:
    parts = []
    if group["mainline"]:
        parts.append("主线 · 最高优先级" if group["highest"] else "主线")
    if group["kind"] == "project" and not group["has_project_file"] and not group["project"].startswith("@"):
        parts.append("无项目文件")
    if group["kind"] == "life":
        parts.append("不计占比")
    return " · ".join(parts)


def _signals(groups: list[dict[str, Any]], counted: int) -> None:
    ranked = sorted((group for group in groups if group["kind"] == "project"), key=lambda group: -group["minutes"])
    top = ranked[0] if ranked and ranked[0]["minutes"] else None
    for group in groups:
        signals = group["signals"]
        if group["kind"] == "unknown":
            if group["share_pct"] > UNKNOWN_PCT:
                signals.append({"level": "❓", "code": "unknown_high", "text": f"{group['share_pct']}% 的投入归属待确认"})
            continue
        if group["kind"] != "project":
            continue
        if group["mainline"] and not group["minutes"]:
            signals.append({"level": "🔴", "code": "mainline_zero", "text": "主线无投入"})
        if group["highest"] and group["minutes"] and group["share_pct"] < PRIORITY_LOW_PCT:
            signals.append({"level": "⚠️", "code": "priority_low", "text": "优先级最高，投入偏低"})
        if group is top and not group["highest"] and group["share_pct"] >= TOP_SHARE_PCT:
            signals.append({"level": "⚠️", "code": "top_not_priority", "text": "投入最多，但非最高优先级"})
        if group["minutes"] >= UNPLANNED_MIN and _pct(group["unplanned_min"], group["minutes"]) >= UNPLANNED_PCT:
            signals.append({"level": "⚠️", "code": "mostly_unplanned", "text": "几乎全在计划外"})
        if not group["has_project_file"] and not group["project"].startswith("@") and (
            group["minutes"] >= NO_FILE_MIN or group["active_days"] >= NO_FILE_DAYS
        ):
            signals.append({"level": "⚠️", "code": "no_project_file", "text": "有持续投入，未建项目"})
        if group["mit_done"]:
            signals.append({"level": "✅", "code": "mit_done", "text": f"完成 {group['mit_done']} 项 MIT"})


def build_board(reports: list[Any], resolver: ProjectResolver) -> dict[str, Any]:
    """Aggregate attributed flow rows of one or more days into groups, rows and signals."""
    multi_day = len(reports) > 1
    details: dict[str, dict[str, Any]] = {}
    for report in reports:
        for detail in report.mit.get("details", []):
            existing = details.setdefault(detail["title"], {**detail})
            if detail["status"] == "done":
                existing["status"] = "done"
            if not detail.get("carried"):
                existing["carried"] = False

    rows: dict[tuple[str, str], dict[str, Any]] = {}

    def row_for(project: str, name: str, plan: str, status: str = "") -> dict[str, Any]:
        return rows.setdefault((project, name), {
            "project": project, "item": name, "plan": plan, "status": status, "minutes": 0, "messages": 0,
            "slots": [], "sessions": [], "goals": [], "sources": [], "candidates": [], "days": set(),
        })

    routine_min = 0
    for report in reports:
        for flow in report.flow:
            if flow["category"] == "routine":
                routine_min += flow["duration_min"]
                continue
            project = flow.get("project") or UNKNOWN
            if flow["mit_match"]:
                # 同一段对上多项 MIT 时只记在第一项，不重复计时。
                title = flow["mit_match"][0]
                detail = details.get(title, {})
                row = row_for(detail.get("project") or project, title, "MIT 遗留" if detail.get("carried") else "MIT", detail.get("status", "open"))
            else:
                row = row_for(project, flow["goal"], "计划外")
            row["minutes"] += flow["duration_min"]
            row["messages"] += flow["messages"]
            row["slots"].append(_slot(report.date, flow["time_range"], multi_day))
            row["days"].add(report.date)
            for key, values in (("sessions", [flow["session"]]), ("goals", [flow["goal"]]),
                                ("sources", [flow.get("project_source", "")]), ("candidates", flow.get("project_candidates", []))):
                row[key].extend(value for value in values if value and value not in row[key])

    # 没有活动的 MIT 也占一行，缺口才看得见。
    linked = {name for _, name in rows}
    for title, detail in details.items():
        if title not in linked:
            row_for(detail.get("project") or UNKNOWN, title, "MIT 遗留" if detail.get("carried") else "MIT", detail["status"])

    mainlines = resolver.mainlines()
    groups: dict[str, dict[str, Any]] = {}

    def group_for(project: str) -> dict[str, Any]:
        key = norm(project)
        if key not in groups:
            kind = {norm(UNKNOWN): "unknown", norm(LIFE): "life"}.get(key, "project")
            groups[key] = {
                "project": project, "kind": kind, "mainline": False, "highest": False, "mainline_title": "",
                "has_project_file": key in resolver.vault_projects,
                "minutes": 0, "share_pct": 0, "unplanned_min": 0, "active_days": 0, "mit_done": 0,
                "signals": [], "rows": [],
            }
        return groups[key]

    order: list[str] = []
    for line in mainlines:
        for project in line["projects"]:
            group = group_for(project)
            group.update({"mainline": True, "mainline_title": line["title"], "highest": line["highest"]})
            order.append(norm(project))

    for row in rows.values():
        group = group_for(row["project"])
        group["rows"].append(row)
        group["minutes"] += row["minutes"]
        if row["plan"] == "计划外":
            group["unplanned_min"] += row["minutes"]
        if row["status"] == "done" and row["plan"] != "MIT 遗留":
            group["mit_done"] += 1
    for group in groups.values():
        group["active_days"] = len({day for row in group["rows"] for day in row["days"]})
        group["rows"].sort(key=lambda row: (row["plan"] == "计划外", -row["minutes"]))
        for row in group["rows"]:
            row["days"] = sorted(row["days"])

    counted = sum(group["minutes"] for group in groups.values() if group["kind"] != "life")
    for group in groups.values():
        if group["kind"] != "life":
            group["share_pct"] = _pct(group["minutes"], counted)
    _signals(list(groups.values()), counted)
    for group in groups.values():
        group["note"] = _note(group)

    rest = sorted(
        (key for key, group in groups.items() if key not in order and group["kind"] == "project"),
        key=lambda key: -groups[key]["minutes"],
    )
    tail = [key for kind in ("unknown", "life") for key, group in groups.items() if group["kind"] == kind]
    ordered = [groups[key] for key in [*dict.fromkeys(order), *rest, *tail]]

    planned = [row for row in rows.values() if row["plan"] == "MIT"]
    mit_min = sum(row["minutes"] for row in rows.values() if row["plan"] != "计划外" and row["project"] != LIFE)
    unplanned = sum(group["unplanned_min"] for group in groups.values() if group["kind"] != "life")
    done = sum(1 for row in planned if row["status"] == "done")
    return {
        "period": {"since": reports[0].date, "until": reports[-1].date, "days": len(reports)} if reports else {},
        "counted_min": counted,
        "routine_min": routine_min,
        "mit": {
            "done": done,
            "total": len(planned),
            "rate": f"{done}/{len(planned)}" if planned else None,
            "carried": sum(1 for row in rows.values() if row["plan"] == "MIT 遗留"),
            "minutes": mit_min,
            "share_pct": _pct(mit_min, counted),
        },
        "unplanned_min": unplanned,
        "unplanned_share_pct": _pct(unplanned, counted),
        "unknown_share_pct": groups.get(norm(UNKNOWN), {}).get("share_pct", 0),
        "groups": ordered,
    }
