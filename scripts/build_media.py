#!/usr/bin/env python3
"""Convert published project media into web-ready files and write data/media.json.

Source layout (your OneDrive folder, or an rclone copy of it):

    <source>/<Project>/publish/*.{heic,jpg,png,mov,mp4,...}   only these are published
    <source>/<Project>/publish/pins.txt                        optional "<filename> <commit-sha>" lines

Output (inside the portfolio repo):

    media/<Project>/<slug>.jpg | <slug>.mp4 + <slug>.poster.jpg
    data/media.json

Photos: resized to 1600 px on the long side, re-encoded as JPEG, all EXIF (incl. GPS) dropped.
Videos: H.264 MP4, long side 1280 px, no audio unless --audio. Needs ffmpeg/ffprobe on PATH.
Unchanged sources (same size + mtime) are skipped, so re-runs are fast.

Usage: scripts/build_media.py --source ~/Library/CloudStorage/OneDrive-Personal/OneDrivePictures/Projects
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

try:  # Linux / CI: HEIC support via pillow-heif. macOS falls back to `sips`.
    import pillow_heif
    pillow_heif.register_heif_opener()
    HAVE_HEIF = True
except ImportError:
    HAVE_HEIF = False

IMAGE_EXT = {".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".webm", ".avi", ".mkv"}
PUBLISH_DIR = "publish"
PINS_FILE = "pins.txt"
ABOUT_FILES = ("about.md", "about.txt")   # optional tile text; the OneDrive iPhone app creates .md files
TEXT_FILES = {PINS_FILE, *ABOUT_FILES}
IMG_MAX = 1600
VID_MAX = 1280

ROOT = Path(__file__).resolve().parent.parent
warnings: list[str] = []


def warn(msg: str) -> None:
    warnings.append(msg)
    print(f"warning: {msg}", file=sys.stderr)


def slugify(name: str) -> str:
    """'Version4-FuncTest 2.HEIC' -> 'version4-functest-2-heic' (extension kept so a.jpg/a.heic don't collide)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def local_tz():
    tzname = os.environ.get("PORTFOLIO_TZ")
    if tzname:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tzname)
    return datetime.now().astimezone().tzinfo


# Earliest known time for the file being processed, from the remote listing (set per file in main()).
# Needed because editing a caption on OneDrive moves the file's modified time to "now".
DATE_HINT: float | None = None


def file_date(path: Path) -> str:
    """Date for files without EXIF/creation_time: the earliest of birth time, modified time and the listing hint."""
    st = path.stat()
    times = [t for t in (getattr(st, "st_birthtime", None), st.st_mtime, DATE_HINT) if t]
    return datetime.fromtimestamp(min(times), timezone.utc).isoformat()


def exif_date(img: Image.Image) -> str | None:
    exif = img.getexif()
    sub = exif.get_ifd(0x8769)
    raw = sub.get(36867) or sub.get(36868) or exif.get(306)  # DateTimeOriginal, DateTimeDigitized, DateTime
    if not raw:
        return None
    try:
        dt = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    offset = sub.get(36881) or sub.get(36880)  # OffsetTimeOriginal, OffsetTime, e.g. "-08:00"
    if offset and re.fullmatch(r"[+-]\d\d:\d\d", str(offset)):
        return dt.isoformat() + str(offset)
    return dt.replace(tzinfo=local_tz()).isoformat()


def open_image(path: Path, tmpdir: Path) -> Image.Image:
    if path.suffix.lower() in {".heic", ".heif"} and not HAVE_HEIF:
        if not shutil.which("sips"):
            raise RuntimeError("HEIC needs `pip install pillow-heif` (or macOS sips)")
        out = tmpdir / (path.stem + ".jpg")
        subprocess.run(["sips", "-s", "format", "jpeg", str(path), "--out", str(out)],
                       check=True, capture_output=True)
        path = out
    img = Image.open(path)
    img.load()
    return img


def process_image(src: Path, dest_dir: Path, slug: str, tmpdir: Path) -> dict:
    img = open_image(src, tmpdir)
    taken = exif_date(img) or file_date(src)
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((IMG_MAX, IMG_MAX), Image.LANCZOS)
    out = dest_dir / f"{slug}.jpg"
    img.save(out, "JPEG", quality=82, optimize=True, progressive=True)  # no exif= → metadata stripped
    return {"type": "image", "src": rel(out), "w": img.width, "h": img.height, "taken": taken}


def ffprobe(src: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(src)],
                       check=True, capture_output=True, text=True)
    return json.loads(r.stdout)


def video_date(src: Path, probe: dict) -> str:
    tags = probe.get("format", {}).get("tags", {})
    # Apple devices write the local capture time with offset here; creation_time is UTC.
    for key in ("com.apple.quicktime.creationdate", "creation_time"):
        if tags.get(key):
            try:
                return datetime.fromisoformat(tags[key].replace("Z", "+00:00")).isoformat()
            except ValueError:
                pass
    return file_date(src)


def process_video(src: Path, dest_dir: Path, slug: str, args) -> dict | None:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        warn(f"skipped video {src.name}: ffmpeg not installed (brew install ffmpeg)")
        return None
    probe = ffprobe(src)
    duration = float(probe.get("format", {}).get("duration", 0) or 0)
    if duration > args.max_seconds:
        warn(f"skipped video {src.parent.parent.name}/{src.name}: {duration:.0f}s > {args.max_seconds}s "
             "(trim it, or upload to YouTube and add the link to projects.json)")
        return None
    out = dest_dir / f"{slug}.mp4"
    poster = dest_dir / f"{slug}.poster.jpg"
    scale = f"scale='if(gte(iw,ih),min({VID_MAX},iw),-2)':'if(gte(iw,ih),-2,min({VID_MAX},ih))'"
    audio = ["-c:a", "aac", "-b:a", "96k"] if args.audio else ["-an"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", scale,
                    "-c:v", "libx264", "-preset", "medium", "-crf", "28", "-pix_fmt", "yuv420p",
                    *audio, "-map_metadata", "-1", "-movflags", "+faststart", str(out)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(min(1.0, duration / 2)), "-i", str(out),
                    "-frames:v", "1", "-q:v", "4", str(poster)], check=True)
    mb = out.stat().st_size / 1e6
    if mb > args.max_mb:
        out.unlink(); poster.unlink()
        warn(f"skipped video {src.name}: {mb:.0f} MB after compression > {args.max_mb} MB")
        return None
    with Image.open(poster) as p:
        w, h = p.size
    return {"type": "video", "src": rel(out), "poster": rel(poster), "w": w, "h": h,
            "duration": round(duration, 1), "taken": video_date(src, probe)}


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def read_pins(path: Path) -> dict[str, str]:
    pins = {}
    if path.is_file():
        for line in path.read_text(errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.rsplit(None, 1)
            if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{4,40}", parts[1]):
                pins[parts[0]] = parts[1].lower()
            else:
                warn(f"{path}: can't parse line {line!r} (expected '<filename> <commit-sha>')")
    return pins


def read_about(path: Path) -> dict:
    """about.md (or about.txt) -> tile fields.

        title: Audio Time Capsule          (or a "# Audio Time Capsule" heading)
        tags: embedded, arduino, audio     (comma-separated)
        featured: yes                      (yes/no; hidden: yes takes the tile off the site)
        Any other line is description; Markdown bullets, **bold**, `code` and [links](url) become plain text.

    <!-- HTML comments --> are ignored, and in about.txt so are lines starting with #.
    """
    if not path.is_file():
        return {}
    text = re.sub(r"<!--.*?-->", "", path.read_text(errors="replace"), flags=re.S)
    markdown = path.suffix.lower() == ".md"
    about: dict = {}
    desc: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            if markdown and line.startswith("# ") and heading and "title" not in about:
                about["title"] = heading
            continue   # other headings (and # comments in about.txt) are skipped
        line = re.sub(r"^([-*+]|\d+\.)\s+", "", line)                 # list markers
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)          # [text](url) -> text
        line = re.sub(r"(\*\*|__|\*|_|`)(.+?)\1", r"\2", line)         # emphasis, code
        m = re.match(r"(title|tags|featured|hidden|description)\s*:\s*(.*)$", line, re.I)
        if not m:
            desc.append(line)
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if key == "tags":
            about["tags"] = [t.strip() for t in val.split(",") if t.strip()]
        elif key in ("featured", "hidden"):
            about[key] = val.lower() in ("yes", "y", "true", "1")
        elif key == "description":
            desc.append(val)
        elif val:
            about[key] = val
    body = "\n".join(desc).strip()
    if body:
        about["blurb"] = re.sub(r"\s*\n\s*", " ", body)
    return about


def _ts(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def read_listing(path: Path) -> dict[str, dict[str, dict]]:
    """rclone `lsjson -R --files-only -M --hash` output -> {project: {name-in-publish: remote info}}.

    Remote info: size, mtime, hash (OneDrive quickxor, if listed), btime (upload/creation time, if listed) and
    caption (the description set on the OneDrive website, "" if none).
    """
    out: dict[str, dict[str, dict]] = {}
    for e in json.loads(path.read_text() or "[]"):
        parts = e["Path"].split("/", 2)
        if len(parts) < 3 or parts[1] != PUBLISH_DIR or Path(parts[2]).name.startswith("."):
            continue
        meta = e.get("Metadata") or {}
        out.setdefault(parts[0], {})[parts[2]] = {
            "size": int(e["Size"]),
            "mtime": _ts(e["ModTime"]),
            "hash": (e.get("Hashes") or {}).get("quickxor"),
            "btime": _ts(meta["btime"]) if meta.get("btime") else None,
            "caption": (meta.get("description") or "").strip(),
        }
    return out


def is_cached(prev: dict | None, size: int, mtime: int, hash_: str | None, force: bool) -> bool:
    """Same size, and same content hash when both are known (so a caption edit, which only moves the modified
    time, doesn't re-download), otherwise same modified time; and the converted output still exists."""
    if force or not prev or prev.get("size") != size:
        return False
    same = (hash_ == prev["hash"]) if (hash_ and prev.get("hash")) else prev.get("mtime") == mtime
    return same and all((ROOT / prev[k]).exists() for k in ("src", "poster") if prev.get(k))


def refresh(item: dict, remote: dict | None) -> dict:
    """Copy the remote's current modified time, hash and caption onto an item (captions change without the
    photo changing). Without a listing (local runs) the item keeps the caption it already had."""
    item = dict(item)
    if remote:
        item.update(mtime=remote["mtime"], caption=remote["caption"])
        if remote["hash"]:
            item["hash"] = remote["hash"]
    if not item.get("caption"):
        item.pop("caption", None)
    return item


def main() -> int:
    global DATE_HINT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, type=Path, help="folder containing <Project>/publish/")
    ap.add_argument("--listing", type=Path,
                    help="rclone lsjson of the remote: files listed here but not present in --source are "
                         "treated as unchanged and keep their already-converted output")
    ap.add_argument("--folders", type=Path,
                    help="rclone `lsf --dirs-only -R --max-depth 2` of the remote: every <Project>/publish/ folder "
                         "listed is a project even when empty, so it still gets a tile")
    ap.add_argument("--print-needed", action="store_true",
                    help="with --listing: print the remote paths that must be downloaded, then exit")
    ap.add_argument("--audio", action="store_true", help="keep audio in videos")
    ap.add_argument("--max-seconds", type=float, default=240, help="skip longer videos (default 240)")
    ap.add_argument("--max-mb", type=float, default=50, help="skip videos larger than this after compression")
    ap.add_argument("--force", action="store_true", help="re-process everything")
    args = ap.parse_args()

    manifest_path = ROOT / "data" / "media.json"
    old = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    # Project folders match case-insensitively: OneDrive doesn't always upload a rename that only changes case,
    # so the local folder and the cloud can disagree ("thermistor" vs "Thermistor").
    old = {k.lower(): v for k, v in old.items()}
    listing = read_listing(args.listing) if args.listing else {}

    if args.print_needed:
        for proj, files in sorted(listing.items()):
            cached = {i["name"]: i for i in old.get(proj.lower(), {}).get("items", [])}
            for key, r in sorted(files.items()):
                if key in TEXT_FILES or not is_cached(cached.get(key), r["size"], r["mtime"], r["hash"], args.force):
                    print(f"{proj}/{PUBLISH_DIR}/{key}")
        return 0

    source = args.source.expanduser()
    local = {d.name for d in source.iterdir() if (d / PUBLISH_DIR).is_dir()} if source.is_dir() else set()
    by_lower = {n.lower(): n for n in local}
    listing = {by_lower.get(k.lower(), k): v for k, v in listing.items()}   # use the local folder's spelling
    remote_dirs = set()
    if args.folders and args.folders.exists():
        for line in args.folders.read_text().splitlines():
            parts = line.strip().strip("/").split("/")
            if len(parts) == 2 and parts[1] == PUBLISH_DIR and not parts[0].startswith("."):
                remote_dirs.add(by_lower.get(parts[0].lower(), parts[0]))
    listed = {k.lower() for k in listing}
    projects = sorted(local | set(listing) | {d for d in remote_dirs if d.lower() not in listed})
    if not projects:
        print(f"error: no <Project>/{PUBLISH_DIR}/ folders under {source}; nothing changed", file=sys.stderr)
        return 1

    media_root = ROOT / "media"
    manifest: dict = {}

    with tempfile.TemporaryDirectory() as td:
        tmpdir = Path(td)
        for name in projects:
            pub = source / name / PUBLISH_DIR
            dest_dir = media_root / slugify(name)
            dest_dir.mkdir(parents=True, exist_ok=True)
            cached = {i["name"]: i for i in old.get(name.lower(), {}).get("items", [])}
            items = []
            present = {p.relative_to(pub).as_posix(): p for p in pub.rglob("*")
                       if p.is_file() and not p.name.startswith(".")} if pub.is_dir() else {}
            for key in sorted(set(present) | set(listing.get(name, {}))):
                ext = Path(key).suffix.lower()
                if Path(key).name in TEXT_FILES:
                    continue
                if ext not in IMAGE_EXT | VIDEO_EXT:
                    warn(f"ignored {name}/{PUBLISH_DIR}/{key}: unsupported type")
                    continue
                remote = listing.get(name, {}).get(key)
                prev = cached.get(key)
                src = present.get(key)
                if src is None:  # listed remotely but not downloaded: must be unchanged
                    if is_cached(prev, remote["size"], remote["mtime"], remote["hash"], False):
                        items.append(refresh(prev, remote))
                    else:
                        warn(f"{name}/{key} was not downloaded and has no converted copy; skipped")
                    continue
                st = src.stat()
                if is_cached(prev, st.st_size, int(st.st_mtime), remote and remote["hash"], args.force):
                    items.append(refresh(prev, remote))
                    continue
                print(f"processing {name}/{key}")
                DATE_HINT = remote and min(t for t in (remote["btime"], remote["mtime"]) if t)
                try:
                    info = (process_image(src, dest_dir, slugify(key), tmpdir) if ext in IMAGE_EXT
                            else process_video(src, dest_dir, slugify(key), args))
                except Exception as e:  # keep going; one bad file shouldn't stop the site
                    warn(f"failed {name}/{key}: {e}")
                    info = None
                if info:
                    items.append(refresh({"name": key, **info, "size": st.st_size, "mtime": int(st.st_mtime),
                                          "caption": (prev or {}).get("caption", "")}, remote))

            items.sort(key=lambda i: datetime.fromisoformat(i["taken"]).astimezone(timezone.utc))
            manifest[name] = {"items": items, "pins": read_pins(pub / PINS_FILE)}
            about = next((a for f in ABOUT_FILES if (a := read_about(pub / f))), {})
            if about:
                manifest[name]["about"] = about

            keep = {i["src"] for i in items} | {i["poster"] for i in items if i.get("poster")}
            for f in dest_dir.iterdir():
                if rel(f) not in keep:
                    f.unlink()

    # Remove output folders of projects that no longer have a publish/ folder.
    live = {slugify(n) for n in manifest}
    for d in media_root.iterdir() if media_root.exists() else []:
        if d.is_dir() and d.name not in live:
            shutil.rmtree(d)

    manifest_path.parent.mkdir(exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    total = sum(len(v["items"]) for v in manifest.values())
    print(f"media.json: {total} items in {len(manifest)} projects")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and warnings:
        with open(summary, "a") as fh:
            fh.write("### Media warnings\n" + "".join(f"- {w}\n" for w in warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
