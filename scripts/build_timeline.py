#!/usr/bin/env python3
"""Interleave each project's git commits with its published media → data/timeline/<id>.json.

Placement, in priority order:
  1. pins.txt in the project's OneDrive publish/ folder: "<filename> <commit-sha>"
  2. a "Media: a.heic, b.mov" trailer in a commit message
  3. by date: attached to the latest commit made at or before the photo's capture time
     (photos older than the first commit go in a "Before first commit" group)

File names in 1 and 2 are matched case-insensitively, the extension is optional, and close
misspellings are accepted with a warning. Unmatched names are reported and ignored.

Commits come from the GitHub API (set GITHUB_TOKEN to raise the rate limit / see private repos),
or from a local clone when --local-repos DIR contains a folder named like the repo.
Also writes data/repos.json (stars, last push, whether the repo is publicly visible).
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAILER = re.compile(r"^\s*media\s*:\s*(.+?)\s*$", re.I | re.M)
warnings: list[str] = []


def warn(msg: str) -> None:
    warnings.append(msg)
    print(f"warning: {msg}", file=sys.stderr)


def utc(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------- commit sources ----------

def api(path: str):
    req = urllib.request.Request(f"https://api.github.com{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "portfolio-timeline"})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def commits_from_api(repo: str) -> list[dict]:
    out, page = [], 1
    while True:
        batch = api(f"/repos/{repo}/commits?per_page=100&page={page}")
        for c in batch:
            out.append({"sha": c["sha"], "message": c["commit"]["message"],
                        "date": c["commit"]["author"]["date"]})
        if len(batch) < 100:
            return out
        page += 1


def commits_from_git(path: Path) -> list[dict]:
    fmt = "%H%x1f%aI%x1f%B%x1e"
    r = subprocess.run(["git", "-C", str(path), "log", "HEAD", f"--format={fmt}"],
                       check=True, capture_output=True, text=True)
    out = []
    for rec in r.stdout.split("\x1e"):
        rec = rec.strip("\n")
        if rec:
            sha, date, msg = rec.split("\x1f", 2)
            out.append({"sha": sha, "date": date, "message": msg.strip()})
    return out


def repo_info(repo: str) -> dict:
    try:
        r = api(f"/repos/{repo}")
        return {"stars": r["stargazers_count"], "pushed_at": r["pushed_at"],
                "private": r["private"], "missing": r["private"]}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"missing": True}  # private or nonexistent: don't link it on the site
        raise


# ---------- matching ----------

def resolver(names: list[str]):
    by_lower = {n.lower(): n for n in names}
    by_stem = {}
    for n in names:
        by_stem.setdefault(Path(n).stem.lower(), n)

    def resolve(raw: str, where: str) -> str | None:
        q = raw.strip().strip("`'\"").lower()
        if q in by_lower:
            return by_lower[q]
        if Path(q).stem in by_stem:
            return by_stem[Path(q).stem]
        close = difflib.get_close_matches(Path(q).stem, list(by_stem), n=1, cutoff=0.8)
        if close:
            hit = by_stem[close[0]]
            warn(f"{where}: '{raw}' matched to '{hit}' (check the spelling)")
            return hit
        warn(f"{where}: '{raw}' doesn't match any published file; placed by date instead")
        return None
    return resolve


# ---------- build ----------

def public_item(item: dict, pinned: bool) -> dict:
    d = {k: v for k, v in item.items() if k not in ("size", "mtime")}
    if pinned:
        d["pinned"] = True
    return d


def build(project: dict, commits: list[dict] | None, media_entry: dict, repo: str) -> list[dict]:
    items = media_entry.get("items", [])
    by_name = {i["name"]: i for i in items}
    resolve = resolver(list(by_name))
    pid = project["id"]

    if commits is None:  # no repo: group by day
        days: dict[str, list] = {}
        for i in items:
            days.setdefault(i["taken"][:10], []).append(public_item(i, False))
        return [{"commit": None, "label": d, "media": m} for d, m in sorted(days.items())]

    commits = sorted(commits, key=lambda c: utc(c["date"]))
    entries = [{"commit": {"sha": c["sha"], "short": c["sha"][:7], "message": c["message"],
                           "date": utc(c["date"]).isoformat(),
                           "url": f"https://github.com/{repo}/commit/{c['sha']}"}, "media": []}
               for c in commits]
    before = {"commit": None, "label": "Before first commit", "media": []}

    pinned: dict[str, int] = {}
    for idx, c in enumerate(commits):  # Media: trailers
        for line in TRAILER.findall(c["message"]):
            for raw in filter(None, (s.strip() for s in line.split(","))):
                if raw.lower() == "none":
                    continue
                name = resolve(raw, f"{pid} commit {c['sha'][:7]} Media")
                if name:
                    pinned[name] = idx
    for raw, sha in media_entry.get("pins", {}).items():  # pins.txt wins over trailers
        name = resolve(raw, f"{pid} pins.txt")
        if not name:
            continue
        idx = next((i for i, c in enumerate(commits) if c["sha"].startswith(sha)), None)
        if idx is None:
            warn(f"{pid} pins.txt: commit '{sha}' not found in {repo}")
        else:
            pinned[name] = idx

    times = [utc(c["date"]) for c in commits]
    for item in items:
        if item["name"] in pinned:
            entries[pinned[item["name"]]]["media"].append(public_item(item, True))
            continue
        t = utc(item["taken"])
        idx = max((i for i, ct in enumerate(times) if ct <= t), default=None)
        (before if idx is None else entries[idx])["media"].append(public_item(item, False))

    return ([before] if before["media"] else []) + entries


def find_local_clone(root: Path, name: str) -> Path | None:
    """Look for <root>/<name> or one level down (e.g. ~/Dev/public/<name>)."""
    root = root.expanduser()
    subdirs = [d / name for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    for cand in [root / name, *subdirs]:
        if (cand / ".git").is_dir():  # a full clone, not a worktree
            return cand
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--local-repos", type=Path, help="folder of local clones (e.g. ~/Dev); used instead of the API when a matching clone exists")
    ap.add_argument("--offline", action="store_true", help="never call the GitHub API")
    args = ap.parse_args()

    site = json.loads((ROOT / "data/projects.json").read_text())
    media = json.loads((ROOT / "data/media.json").read_text()) if (ROOT / "data/media.json").exists() else {}
    repos_path = ROOT / "data/repos.json"
    repos = json.loads(repos_path.read_text()) if repos_path.exists() else {}
    out_dir = ROOT / "data/timeline"
    out_dir.mkdir(parents=True, exist_ok=True)

    written = set()
    for p in site["projects"]:
        repo = p.get("repo") or ""
        want = (p.get("media") or "").lower()   # case-insensitive, like OneDrive itself
        media_entry = next((v for k, v in media.items() if want and k.lower() == want), {})
        commits = None
        if repo:
            local = find_local_clone(args.local_repos, repo.split("/")[1]) if args.local_repos else None
            try:
                if not args.offline:
                    repos[repo] = repo_info(repo)
                if local and (local / ".git").exists():
                    commits = commits_from_git(local)
                elif not args.offline and not repos[repo].get("missing"):
                    commits = commits_from_api(repo)
            except (urllib.error.URLError, subprocess.CalledProcessError) as e:
                warn(f"{p['id']}: couldn't read commits for {repo}: {e}")
        if not media_entry.get("items") and not commits:
            continue
        entries = build(p, commits, media_entry, repo)
        path = out_dir / f"{p['id']}.json"
        path.write_text(json.dumps({"repo": repo, "entries": entries}, indent=2) + "\n")
        written.add(path.name)
        n_media = sum(len(e["media"]) for e in entries)
        print(f"{p['id']}: {len(commits or [])} commits, {n_media} media")

    for f in out_dir.glob("*.json"):
        if f.name not in written:
            f.unlink()
    repos_path.write_text(json.dumps(repos, indent=2, sort_keys=True) + "\n")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and warnings:
        with open(summary, "a") as fh:
            fh.write("### Timeline warnings\n" + "".join(f"- {w}\n" for w in warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
