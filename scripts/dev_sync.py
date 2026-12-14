#!/usr/bin/env python3
"""Keep GitHub repo visibility in step with where repos live in ~/Dev.

Layout rules:
  ~/Dev/public/**    → public GitHub repo
  ~/Dev/private/**   → private GitHub repo
  ~/Dev/<other>/**   → private GitHub repo (anything outside public/ and archived/)
  ~/Dev/archived/**  → ignored; GitHub is left exactly as it is
  hidden folders (e.g. ~/Dev/.docs-worktrees) → ignored

Group folders (e.g. public/utilities/) are only organization. Repos are found up to 3 levels deep, and each one
is its own GitHub repo, named after its folder, taking its visibility from the top folder it sits in.

For each of your repos (origin = github.com/pedrigalchristian/<name>, or no origin yet):
  - should be private but is public   → made private automatically
  - should be public but is private   → full history scanned (gitleaks + files over 100 MB); if clean, you're asked
                                        to confirm; if not, it's blocked and reported
  - has no GitHub repo yet             → created (private automatically; public after scan + confirmation) and
                                        all branches and tags pushed
  - every public repo (new or existing) → has an empty <name>/publish/ media folder in the OneDrive Projects
                                        folder; made if missing (any capitalization counts as existing).
                                        Not for the Pages site repo. `git config devsync.ignore true` opts out.
Skipped with a note: repos owned by someone else, forks (GitHub won't make them private), repos archived on GitHub,
repos with no commits, folders that aren't git repos, name clashes, and any repo with `git config devsync.ignore true`.
Nothing is ever deleted, and folders moved to archived/ or removed are left alone on GitHub.

Usage:
  scripts/dev_sync.py --dry-run     show what would change
  scripts/dev_sync.py               apply (asks in the terminal before anything goes public)
Run by launchd (see scripts/install_dev_sync.sh), confirmations appear as a macOS dialog instead.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

OWNER = "pedrigalchristian"
DEV = Path.home() / "Dev"
MAX_DEPTH = 3
LARGE_FILE = 100 * 1024 * 1024          # GitHub rejects files above this
NEVER_PRIVATE = {f"{OWNER}.github.io"}  # the Pages site needs a public repo
INTERACTIVE = sys.stdin.isatty()
ONEDRIVE_PROJECTS = Path(os.environ.get(
    "DEV_SYNC_ONEDRIVE", Path.home() / "Library/CloudStorage/OneDrive-Personal/OneDrivePictures/Projects"))


@dataclass
class Repo:
    path: Path
    want: str                  # "PUBLIC" | "PRIVATE"

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def rel(self) -> str:
        return str(self.path.relative_to(DEV))


def run(*cmd, cwd=None, check=False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=check)


def git(repo: Path, *args) -> str:
    r = run("git", "-C", str(repo), *args)
    return r.stdout.strip() if r.returncode == 0 else ""


def notify(title: str, text: str) -> None:
    if not INTERACTIVE:
        text = text.replace('"', "'")[:240]
        run("osascript", "-e", f'display notification "{text}" with title "{title}"')


PREAPPROVED_ONLY = False  # set when --approve is used: no prompts, anything not listed is declined


def confirm(question: str) -> bool:
    if PREAPPROVED_ONLY:
        return False
    if INTERACTIVE:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    q = question.replace('"', "'")
    r = run("osascript", "-e",
            f'display dialog "{q}" with title "dev-sync" buttons {{"Skip", "Publish"}} '
            f'default button "Skip" giving up after 600')
    return "button returned:Publish" in r.stdout


# ---------- discovery ----------

def discover(no_repo: list[str]) -> list[Repo]:
    """Find repos; folders directly under public/ or private/ that hold no repo go into no_repo."""
    repos: list[Repo] = []

    def walk(folder: Path, depth: int, want: str) -> int:
        found = 0
        for d in sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")):
            dot_git = d / ".git"
            if dot_git.is_dir():
                repos.append(Repo(d, want))           # don't look for repos inside repos
                found += 1
            elif dot_git.is_file():
                found += 1                             # a worktree of some other repo
            elif depth < MAX_DEPTH:
                n = walk(d, depth + 1, want)
                found += n
                if n == 0 and depth == 1:
                    no_repo.append(str(d.relative_to(DEV)))
        return found

    for top in sorted(p for p in DEV.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if top.name == "archived":
            continue
        want = "PUBLIC" if top.name == "public" else "PRIVATE"
        if (top / ".git").is_dir():
            repos.append(Repo(top, want))
        else:
            walk(top, 1, want)
    return repos


def github_repos() -> dict[str, dict]:
    r = run("gh", "repo", "list", OWNER, "-L", "1000", "--json", "name,visibility,isFork,isArchived", check=True)
    return {x["name"].lower(): x for x in json.loads(r.stdout)}


def origin_of(repo: Path) -> tuple[str, str] | None:
    url = git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[^:/]*[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)  # also host aliases
    if m:
        return m.group(1), m.group(2)
    return ("<non-github>", url) if url else None


# ---------- safety scan before anything becomes public ----------

def scan(repo: Path, check_large: bool) -> list[str]:
    problems = []
    with tempfile.TemporaryDirectory() as td:
        report = Path(td) / "gitleaks.json"
        r = run("gitleaks", "git", str(repo), "--redact", "--no-banner", "--log-level", "error",
                "--report-format", "json", "--report-path", str(report), "--exit-code", "0")
        if r.returncode != 0 or not report.exists():
            return [f"secret scan failed to run: {(r.stderr or r.stdout).strip()[:200]}"]
        for f in json.loads(report.read_text() or "[]")[:10]:
            problems.append(f"possible secret ({f['RuleID']}) in {f['File']} @ {f['Commit'][:7]}")
    if check_large:
        objs = run("bash", "-c", "git rev-list --objects --all | git cat-file --batch-check='%(objectsize) %(rest)'",
                   cwd=repo).stdout
        for line in objs.splitlines():
            size, _, path = line.partition(" ")
            if size.isdigit() and int(size) > LARGE_FILE:
                problems.append(f"file over 100 MB in history: {path} ({int(size) // 2**20} MB)")
    return problems


# ---------- actions ----------

def set_visibility(name: str, vis: str, dry: bool) -> bool:
    if dry:
        return True
    r = run("gh", "repo", "edit", f"{OWNER}/{name}", "--visibility", vis.lower(),
            "--accept-visibility-change-consequences")
    if r.returncode:
        print(f"    ! gh failed: {r.stderr.strip()}")
    return r.returncode == 0


def create(repo: Repo, name: str, has_origin: bool, dry: bool) -> bool:
    if dry:
        return True
    r = run("gh", "repo", "create", f"{OWNER}/{name}", f"--{repo.want.lower()}")
    if r.returncode:
        print(f"    ! gh failed: {r.stderr.strip()}")
        return False
    url = f"git@github.com:{OWNER}/{name}.git"
    git(repo.path, "remote", "set-url" if has_origin else "add", "origin", url)
    ok = True
    for what in (["-u", "--all"], ["--tags"]):   # -u: local branches track their GitHub copies
        p = run("git", "-C", str(repo.path), "push", "origin", *what)
        if p.returncode:
            print(f"    ! push {what} failed: {p.stderr.strip()[-300:]}")
            ok = False
    return ok


ABOUT_TEMPLATE = """\
<!--
Text for this project's tile on the portfolio site (this comment is ignored).
  title: My Project        (or a "# My Project" heading)
  tags: arduino, controls
  featured: no
  hidden: no               (yes takes the tile off the site)
Any other line is the description.
-->
"""


def media_folder(name: str, dry: bool) -> str | None:
    """Make OneDrive Projects/<name>/publish/ for a newly public repo. Returns a note, or None if nothing to do."""
    if not ONEDRIVE_PROJECTS.is_dir():
        return f"OneDrive folder for {name} not made: {ONEDRIVE_PROJECTS} not found"
    existing = {d.name.lower(): d.name for d in ONEDRIVE_PROJECTS.iterdir() if d.is_dir()}
    if name.lower() in existing:
        return None
    if dry:
        return f"would make OneDrive folder {name}/publish"
    try:
        (ONEDRIVE_PROJECTS / name / "publish").mkdir(parents=True)
        (ONEDRIVE_PROJECTS / name / "publish" / "about.md").write_text(ABOUT_TEMPLATE)
    except OSError as e:
        return f"OneDrive folder for {name} not made: {e}"
    return f"made OneDrive folder {name}/publish"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="only report what would change")
    ap.add_argument("--approve", default="", help="comma-separated repo names already approved to go public "
                                                  "(they're still scanned; a failed scan still blocks)")
    args = ap.parse_args()
    dry = args.dry_run
    approved = {n.strip().lower() for n in args.approve.split(",") if n.strip()}
    global PREAPPROVED_ONLY
    PREAPPROVED_ONLY = bool(approved)

    lock = open(Path(tempfile.gettempdir()) / "dev-sync.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another dev-sync run is in progress; exiting")
        return 0

    if not INTERACTIVE:  # started by launchd right after a folder move: let a multi-folder reorganization finish
        time.sleep(int(os.environ.get("DEV_SYNC_SETTLE", "30")))

    print(time.strftime("=== dev-sync %Y-%m-%d %H:%M:%S") + (" (dry run)" if dry else ""))
    gh = github_repos()
    no_repo: list[str] = []
    seen: dict[str, str] = {}
    changed, blocked, skipped = [], [], []

    for repo in discover(no_repo):
        if git(repo.path, "config", "--bool", "devsync.ignore") == "true":
            skipped.append(f"{repo.rel}: devsync.ignore is set")
            continue
        origin = origin_of(repo.path)
        if origin and origin[0].lower() != OWNER.lower():
            skipped.append(f"{repo.rel}: not yours (origin {origin[0]}/{origin[1]})")
            continue
        name = origin[1] if origin else repo.name
        if name.lower() in seen:
            skipped.append(f"{repo.rel}: same GitHub name as {seen[name.lower()]}; rename one folder")
            continue
        seen[name.lower()] = repo.rel
        g = gh.get(name.lower())

        if g is None:  # needs a GitHub repo
            if not origin and not git(repo.path, "rev-parse", "--verify", "-q", "HEAD"):
                skipped.append(f"{repo.rel}: no commits yet")
                continue
            print(f"  + {repo.rel}: create {repo.want.lower()} repo {OWNER}/{name}")
            problems = scan(repo.path, check_large=True)
            if repo.want == "PRIVATE":   # private: secrets are fine, but GitHub still rejects huge files
                problems = [p for p in problems if "100 MB" in p or "failed to run" in p]
            if problems:
                blocked.append((repo.rel, problems))
                continue
            if repo.want == "PUBLIC" and not dry and name.lower() not in approved and not confirm(
                    f"Create PUBLIC repo {name} from {repo.rel}? Its history was scanned and no secrets were found."):
                skipped.append(f"{repo.rel}: publishing declined")
                continue
            if create(repo, name, has_origin=bool(origin), dry=dry):
                changed.append(f"{'would create' if dry else 'created'} {repo.want.lower()} {name}")
                if repo.want == "PUBLIC" and (note := media_folder(name, dry)):
                    changed.append(note)
            continue

        if g["isArchived"]:
            if g["visibility"] != repo.want:
                skipped.append(f"{repo.rel}: archived on GitHub, visibility not changed")
            continue
        if g["visibility"] == repo.want:
            if repo.want == "PUBLIC" and name not in NEVER_PRIVATE and (note := media_folder(name, dry)):
                changed.append(note)
            continue
        if repo.want == "PRIVATE":
            if g["isFork"]:
                skipped.append(f"{repo.rel}: is a fork, GitHub doesn't allow making it private")
                continue
            if name in NEVER_PRIVATE:
                skipped.append(f"{repo.rel}: hosts the GitHub Pages site, kept public")
                continue
            print(f"  - {repo.rel}: make {name} PRIVATE")
            if set_visibility(name, "PRIVATE", dry):
                changed.append(f"{'would make' if dry else 'made'} {name} private")
        else:
            print(f"  ↑ {repo.rel}: make {name} PUBLIC (scanning history…)")
            problems = scan(repo.path, check_large=False)
            if problems:
                blocked.append((repo.rel, problems))
                continue
            if dry:
                print("    scan clean")
                changed.append(f"would make {name} public (after your confirmation)")
                continue
            if name.lower() not in approved and not confirm(f"Make {name} PUBLIC? Its full history was scanned and no secrets were found."):
                skipped.append(f"{repo.rel}: publishing declined")
                continue
            if set_visibility(name, "PUBLIC", dry):
                changed.append(f"made {name} public")
                if note := media_folder(name, dry):
                    changed.append(note)

    if blocked:
        print("\nBlocked (fix, then re-run):")
        for rel, problems in blocked:
            print(f"  {rel}:")
            for p in problems:
                print(f"    - {p}")
    for f in no_repo:
        skipped.append(f"{f}: no git repo inside (run `git init` and commit to include it)")
    if skipped:
        print("\nSkipped:")
        for s in skipped:
            print(f"  {s}")
    print(f"\n{len(changed)} change(s)" + ("" if not changed else ": " + "; ".join(changed)))

    if changed or blocked:
        notify("dev-sync", "; ".join(changed + [f"blocked: {b[0]}" for b in blocked]) or "no changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
