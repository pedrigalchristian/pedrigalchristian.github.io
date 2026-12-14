#!/usr/bin/env python3
"""Interleave each project's git commits with its published media → data/timeline/<id>.json.

A photo is shown under a commit only when you attach it explicitly, in priority order:
  1. pins.txt in the project's OneDrive publish/ folder: "<filename> <commit-sha>"
  2. a "Media: a.heic, b.mov" trailer in a commit message
Every other photo gets its own timeline entry, placed by capture date between the commits: consecutive photos
taken on the same day form one entry. So a commit message is never shown as if it described a photo it doesn't.
Captions (set on the OneDrive website) travel with each item from data/media.json.

Entries, oldest first:  {"commit": {...}, "media": [attached]}  or  {"commit": null, "date": ISO, "media": [...]}

File names in 1 and 2 are matched case-insensitively, the extension is optional, and close
misspellings are accepted with a warning. Unmatched names are reported and ignored.

Also writes data/catalog.json, the full project list the site shows: one project per OneDrive project folder
(every <Project>/publish/ in data/media.json), joined to your public GitHub repo of the same name for its
description and topics, plus any extra projects listed in data/projects.json. A folder's publish/about.txt (title,
tags, featured, hidden, description; see build_media.py) wins over everything. Entries in data/projects.json
override what's discovered (title, blurb, tags, featured, youtube, ...) and match a folder by "media" or by
repo name; "hidden": true leaves a folder off the site.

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


def owner_repos(owner: str) -> dict[str, dict]:
    """Your public repos by lowercase name (description, topics, pushed_at...)."""
    out, page = {}, 1
    while True:
        batch = api(f"/users/{owner}/repos?type=owner&per_page=100&page={page}")
        for r in batch:
            out[r["name"].lower()] = r
        if len(batch) < 100:
            return out
        page += 1


# ---------- catalog ----------

def slug(name: str) -> str:
    """'FullAdderCircuit' -> 'full-adder-circuit', 'adaptive_navigation' -> 'adaptive-navigation'."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name)
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def catalog(site: dict, media: dict, gh: dict[str, dict]) -> list[dict]:
    owner = site["owner"]
    folders = {k.lower(): k for k in media}
    used: set[str] = set()
    out: list[dict] = []

    for p in site.get("projects", []):
        p = dict(p)
        repo_name = (p.get("repo") or "").split("/")[-1]
        folder = folders.get((p.get("media") or "").lower()) or folders.get(repo_name.lower())
        if folder:
            used.add(folder.lower())
            p["media"] = folder
            p.update(media[folder].get("about", {}))   # about.txt (phone-editable) wins
        if not p.get("hidden"):
            out.append(p)

    for key, folder in sorted(folders.items()):
        if key in used:
            continue
        r = gh.get(key)
        p = {"id": slug(folder), "media": folder,
             "repo": f"{owner}/{r['name']}" if r and not r.get("private") else "",
             **media[folder].get("about", {})}
        if not p.get("hidden"):
            out.append(p)

    seen: set[str] = set()
    for p in out:
        r = gh.get((p.get("repo") or "").split("/")[-1].lower()) if p.get("repo") else None
        if r:
            p.setdefault("blurb", r.get("description") or "")
            p.setdefault("tags", r.get("topics") or [])
        p.setdefault("blurb", "")
        p.setdefault("tags", [])
        p.setdefault("id", slug(p.get("media") or p.get("repo", "").split("/")[-1] or "project"))
        base, n = p["id"], 2
        while p["id"] in seen:
            p["id"], n = f"{base}-{n}", n + 1
        seen.add(p["id"])
    return out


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
    d = {k: v for k, v in item.items() if k not in ("size", "mtime", "hash")}
    if pinned:
        d["pinned"] = True
    return d


def photo_groups(items: list[dict], commit_times: list[datetime]) -> list[dict]:
    """Consecutive unattached photos taken on the same (local) day with no commit in between -> one entry."""
    groups: list[dict] = []
    for item in sorted(items, key=lambda i: utc(i["taken"])):
        t, day = utc(item["taken"]), item["taken"][:10]
        last = groups[-1] if groups else None
        if (last and last["day"] == day
                and not any(utc(last["media"][-1]["taken"]) < ct <= t for ct in commit_times)):
            last["media"].append(public_item(item, False))
        else:
            groups.append({"commit": None, "date": item["taken"], "day": day, "media": [public_item(item, False)]})
    for g in groups:
        del g["day"]
    return groups


def build(project: dict, commits: list[dict] | None, media_entry: dict, repo: str) -> list[dict]:
    items = media_entry.get("items", [])
    by_name = {i["name"]: i for i in items}
    resolve = resolver(list(by_name))
    pid = project["id"]
    commits = sorted(commits or [], key=lambda c: utc(c["date"]))

    entries = [{"commit": {"sha": c["sha"], "short": c["sha"][:7], "message": c["message"],
                           "date": utc(c["date"]).isoformat(),
                           "url": f"https://github.com/{repo}/commit/{c['sha']}"}, "media": []}
               for c in commits]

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

    loose = []
    for item in items:
        if item["name"] in pinned:
            entries[pinned[item["name"]]]["media"].append(public_item(item, True))
        else:
            loose.append(item)

    times = [utc(c["date"]) for c in commits]
    groups = photo_groups(loose, times)
    # Merge by time; a photo group taken at the same moment as a commit goes after it.
    merged = [(t, 0, e) for t, e in zip(times, entries)] + [(utc(g["date"]), 1, g) for g in groups]
    return [e for _, _, e in sorted(merged, key=lambda x: (x[0], x[1]))]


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

    gh: dict[str, dict] = {}
    if not args.offline:
        try:
            gh = owner_repos(site["owner"])
        except urllib.error.URLError as e:
            warn(f"couldn't list {site['owner']}'s repos: {e}")
    for r in gh.values():
        repos[r["full_name"]] = {"stars": r["stargazers_count"], "pushed_at": r["pushed_at"],
                                 "private": r["private"], "missing": r["private"]}
    fresh = {r["full_name"].lower() for r in gh.values()}
    projects = catalog(site, media, gh)

    last_commit: dict[str, str] = {}
    written = set()
    for p in projects:
        repo = p.get("repo") or ""
        want = (p.get("media") or "").lower()   # case-insensitive, like OneDrive itself
        media_entry = next((v for k, v in media.items() if want and k.lower() == want), {})
        commits = None
        if repo:
            local = find_local_clone(args.local_repos, repo.split("/")[1]) if args.local_repos else None
            try:
                if not args.offline and repo.lower() not in fresh:   # not one of your public repos
                    repos[repo] = repo_info(repo)
                if repos.get(repo, {}).get("missing"):
                    commits = None   # private or gone: never publish its commit messages, even from a local clone
                elif local and (local / ".git").exists():
                    commits = commits_from_git(local)
                elif not args.offline and not repos[repo].get("missing"):
                    commits = commits_from_api(repo)
            except (urllib.error.URLError, subprocess.CalledProcessError) as e:
                warn(f"{p['id']}: couldn't read commits for {repo}: {e}")
        if commits:
            last_commit[p["id"]] = max(utc(c["date"]) for c in commits).isoformat()
        if not media_entry.get("items") and not commits:
            continue
        entries = build(p, commits, media_entry, repo)
        path = out_dir / f"{p['id']}.json"
        path.write_text(json.dumps({"repo": repo, "entries": entries}, indent=2) + "\n")
        written.add(path.name)
        n_media = sum(len(e["media"]) for e in entries)
        print(f"{p['id']}: {len(commits or [])} commits, {n_media} media")

    # Order: featured, then projects with photos, then most recent commit or photo (undated last).
    def has_media(p):
        return bool(media.get(p.get("media") or "", {}).get("items"))
    for p in projects:
        taken = [utc(i["taken"]).isoformat() for i in media.get(p.get("media") or "", {}).get("items", [])]
        p["updated"] = max(taken + [last_commit.get(p["id"], "")])
    projects.sort(key=lambda p: p["updated"], reverse=True)
    projects.sort(key=lambda p: (not p.get("featured"), not has_media(p)))
    site_out = {k: v for k, v in site.items() if k != "projects"} | {"projects": projects}
    (ROOT / "data/catalog.json").write_text(json.dumps(site_out, indent=2, ensure_ascii=False) + "\n")
    print(f"catalog.json: {len(projects)} projects")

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
