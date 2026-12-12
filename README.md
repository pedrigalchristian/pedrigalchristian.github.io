# pedrigalchristian.github.io

Personal portfolio: plain HTML/CSS/JS on GitHub Pages. Project photos and videos come from OneDrive and appear on a per-project **build-log timeline** next to the git commits.

## How it fits together

```
OneDrive/.../Projects/<Project>/            raw phone dump (never published)
OneDrive/.../Projects/<Project>/publish/    files you choose to show  ──┐
OneDrive/.../Projects/<Project>/publish/pins.txt  optional pins         │
                                                                         ▼
scripts/build_media.py   → media/<project>/*.jpg|mp4  + data/media.json   (resized, EXIF/GPS stripped)
scripts/build_timeline.py → data/timeline/<id>.json  + data/repos.json    (commits + media interleaved)
index.html / project.html + js/main.js read the JSON → cards, timeline, gallery
```

`data/projects.json` is the only file you edit by hand. Add a project with `"media": "<OneDrive folder name>"` and `"repo": "owner/name"`.

## Day-to-day workflow

1. Take photos/videos while you work; they land in `OneDrive/.../Projects/<Project>/`.
   Screen recordings: Cmd+Shift+5 → Options → Save to → that project's `publish/` folder.
2. Move the shots worth showing into `<Project>/publish/`.
3. Commit code as usual. Each file goes under the **latest commit at or before its capture time**.
4. Optional overrides:
   - In a commit message: `Media: FlightTest.mp4, BeamAssembly.heic` pins those files to that commit.
   - After the fact: add `<filename> <commit-sha>` lines to `<Project>/publish/pins.txt` (this wins over trailers).
5. The site rebuilds daily, on every push, or on demand (Actions → *Build & deploy site* → Run workflow).

Videos over 90 s are skipped. Trim them, or upload them to YouTube and add the URL to the project's `"youtube"` list.

## Commit hook (optional enforcement)

```sh
scripts/install_hooks.sh ~/Dev/thermistor Thermistor             # warn mode: reminds, never blocks
scripts/install_hooks.sh ~/Dev/ballonbeam BallOnBeam --require   # blocks commits without media
```
- Rejects `Media:` names that aren't in `publish/` and suggests the closest match.
- In require mode, a commit passes if it has a `Media:` trailer, a new file has appeared in `publish/` since the last commit, or the message says `Media: none`.
- `git commit --no-verify` skips the hook once.

## Local preview

```sh
brew install ffmpeg          # once, for videos (photos work without it)
scripts/sync_local.sh        # builds from your local OneDrive folder + ~/Dev clones
python3 -m http.server       # → http://localhost:8000
```

## One-time setup

1. Create a **public** repo named `pedrigalchristian.github.io` and push this folder to `main`.
2. Settings → Pages → Source: **GitHub Actions**.
3. OneDrive access for the workflow:
   ```sh
   brew install rclone
   rclone config            # new remote, name it exactly: onedrive  (type: onedrive, personal)
   cat ~/.config/rclone/rclone.conf
   ```
   Copy the whole file into Settings → Secrets and variables → Actions → New secret **`RCLONE_CONFIG`**.
4. If your OneDrive folder path isn't `OneDrivePictures/Projects`, set a repository **variable** `ONEDRIVE_PATH`.
   Check with `rclone lsd onedrive:`. Set `PORTFOLIO_TZ` too if you're not in `America/Los_Angeles`.
5. Actions → *Build & deploy site* → Run workflow.

If the sync step starts failing with an auth/token error (Microsoft tokens expire after long inactivity), run
`rclone config reconnect onedrive:` locally and paste the updated config into the secret again.

Private repos are detected and not linked on the site; their photos still show, grouped by date.
