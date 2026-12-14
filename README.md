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

**Tiles are automatic:** every folder in `OneDrivePictures/Projects/` (dev-sync makes one for each public repo) becomes a
project, joined to your public GitHub repo of the same name. Its title comes from the name, its description from
the repo's GitHub description and its tags from the repo's GitHub topics. The build writes the result to
`data/catalog.json`, which is what the site reads.

`data/projects.json` is the only file you edit by hand, and only for overrides. An entry matches a folder by
`"media"` (folder name) or by `"repo"` and can set `title`, `blurb`, `tags`, `featured`, `youtube`, `demo`, or
`"hidden": true` to leave a folder off the site. Entries with no matching folder are shown too (e.g. a private
repo). A private repo is never linked and its commit messages are never published.
Tile order: featured, then projects with photos, then most recent commit or photo.
A tile with no photos but a public repo shows the repo's language split (from GitHub): a thin bar in shades of one
blue, largest share most prominent, up to 3 languages plus "Other", named in a list below.

### From your phone

- **New project:** in the OneDrive app, create `OneDrivePictures/Projects/<name>/publish/`. Its tile appears on the
  next daily build, or right away if you start one from the GitHub app: *Actions → Build & deploy site → Run
  workflow*. A folder named like one of your public repos is joined to that repo automatically.
- **Tile text:** add or edit `publish/about.md` in that folder (the OneDrive iPhone app can create `.md` files;
  dev-sync puts a template in the folders it makes, and `about.txt` works too). It wins over everything else:
  ```
  title: Audio Time Capsule          ← or a "# Audio Time Capsule" heading
  tags: embedded, arduino, audio
  featured: yes
  A handheld music box that plays personal recorded messages...   ← any other line is description
  ```
  `hidden: yes` takes the tile off the site. Other headings and `<!-- comments -->` are ignored; Markdown
  bullets, **bold** and [links](url) show as plain text.
- **Photos and captions:** drop them in `publish/`; add captions on onedrive.live.com.

## Day-to-day workflow

1. Take photos/videos while you work; they land in `OneDrive/.../Projects/<Project>/`.
   Screen recordings: Cmd+Shift+5 → Options → Save to → that project's `publish/` folder.
2. Move the shots worth showing into `<Project>/publish/`.
3. Commit code as usual. On the timeline, photos appear as their own **Photos** entries placed by capture date
   between commits (same-day shots are grouped). A commit message is never shown as if it described a photo.
4. Attach a photo to a specific commit only when it belongs there:
   - In a commit message: `Media: FlightTest.mp4, BeamAssembly.heic` shows those files under that commit.
   - After the fact: add `<filename> <commit-sha>` lines to `<Project>/publish/pins.txt` (this wins over trailers).
5. Captions: open the photo on onedrive.live.com and add a caption there (captions typed on the iPhone don't
   survive the sync). The next build picks it up without re-downloading the photo. Without a caption, a
   descriptive filename is shown instead (`BallOnBeam-Version4.heic` → "Ball On Beam Version 4"); camera
   names like `IMG_5585` show nothing.
6. **Highlighted commits** get their own timeline entry (other commits without photos fold into one line):
   - **You choose:** add a `Highlight:` line to the commit message. `Highlight: yes` marks it; any other text
     becomes its headline, e.g. `Highlight: First time it balanced on its own`.
   - **Releases:** commits with a git tag (`git tag v1.0 && git push --tags`).
   - **Breaking changes:** `feat!:` / `fix(scope)!:`, a `BREAKING CHANGE:` footer, or a `[BREAKING]` subject.
   - **Large commits:** the project's top 10% by lines added + removed (at least 100 lines, at most 10 per
     project). Data files, lockfiles and generated Doxygen output don't count.
   `feat:` alone doesn't highlight: it's on a third to two thirds of commits in these repos.
7. The site rebuilds daily, on every push, or on demand (Actions → *Build & deploy site* → Run workflow).

Videos over 4 minutes are skipped. Trim them, or upload them to YouTube and add the URL to the project's `"youtube"` list.

## Commit hook (optional enforcement)

```sh
scripts/install_hooks.sh ~/Dev/public/thermistor thermistor             # warn mode: reminds, never blocks
scripts/install_hooks.sh ~/Dev/public/ball-on-beam ball-on-beam --require   # blocks commits without media
```
- Rejects `Media:` names that aren't in `publish/` and suggests the closest match.
- In require mode, a commit passes if it has a `Media:` trailer, a new file has appeared in `publish/` since the last commit, or the message says `Media: none`.
- `git commit --no-verify` skips the hook once.

## Local preview

```sh
brew install ffmpeg          # once, for videos (photos work without it)
scripts/sync_local.sh        # builds from your local OneDrive folder + clones in ~/Dev (searched one level deep)
python3 -m http.server       # → http://localhost:8000
```

## One-time setup

1. Create a **public** repo named `pedrigalchristian.github.io` and push this folder to `main`.
2. Settings → Pages → Source: **GitHub Actions**.
3. OneDrive access for the workflow. Use a **separate login just for GitHub**, kept in its own file so it never shares a token with your Mac:
   ```sh
   rclone config create onedrive onedrive drive_type personal drive_id <your-drive-id> --config ~/rclone-ci.conf
   gh secret set RCLONE_CONFIG -R pedrigalchristian/pedrigalchristian.github.io < ~/rclone-ci.conf && rm ~/rclone-ci.conf
   ```
   (Find the drive id with `rclone backend drives onedrive:`; for this account it is the one named "OneDrive".)
4. Let the workflow save the renewed login after each run. Microsoft rotates the token on every use and revokes it if an old one is reused.
   Create a **fine-grained personal access token** at https://github.com/settings/personal-access-tokens/new with
   *Repository access: Only select repositories → this repo* and *Permissions → Secrets: Read and write*, then store it:
   ```sh
   gh secret set RCLONE_SECRET_TOKEN -R pedrigalchristian/pedrigalchristian.github.io   # paste the token when prompted
   ```
5. If your OneDrive folder path isn't `OneDrivePictures/Projects`, set a repository **variable** `ONEDRIVE_PATH`.
   Set `PORTFOLIO_TZ` too if you're not in `America/Los_Angeles`.
6. Actions → *Build & deploy site* → Run workflow.

If the sync step warns that the token expired, redo step 3. A failed sync never blocks the deploy; the site keeps the media already in the repo.
Your Mac's own rclone login (`~/.config/rclone/rclone.conf`) is separate; refresh it with `rclone config reconnect onedrive:`.

Private repos are detected and not linked on the site; their photos still show, grouped by date.

## ~/Dev ↔ GitHub visibility (dev-sync)

`scripts/dev_sync.py` keeps GitHub in step with where repos live:

| Folder | GitHub |
|---|---|
| `~/Dev/public/**` | public |
| `~/Dev/private/**` and any other top-level folder | private |
| `~/Dev/archived/**`, hidden folders | left alone |

- Group folders (e.g. `public/utilities/`) are just organization; repos inside, up to 3 levels deep, are handled one by one.
- Going **private** and creating **private** repos happen automatically.
- Going **public** first scans the whole history with `gitleaks` for secrets and files over 100 MB. If anything turns up it's blocked; if clean, you're asked to confirm (a macOS dialog when run in the background).
- Skipped: other people's repos, forks (can't be private), repos archived on GitHub, repos with no commits, folders without a git repo, and any repo with `git config devsync.ignore true`. Nothing is ever deleted.
- **OneDrive media folders:** every public repo gets an empty `<repo-name>/publish/` folder in
  `OneDrivePictures/Projects/`, made on each run if missing (any capitalization counts). The Pages site repo is
  excluded; a deleted folder comes back on the next run unless the repo has `devsync.ignore` set.

```sh
scripts/dev_sync.py --dry-run                 # preview
scripts/dev_sync.py                           # apply, asking before anything goes public
scripts/dev_sync.py --approve name1,name2     # apply; only these may go public, no prompts
scripts/install_dev_sync.sh                   # run automatically on folder changes + daily (log: ~/Library/Logs/dev-sync.log)
scripts/install_dev_sync.sh --remove          # stop the automation
```
Re-run `install_dev_sync.sh` if this portfolio folder moves.

### Running it now (instead of waiting)

It runs by itself when folders in `~/Dev`, `~/Dev/public` or `~/Dev/private` change, and daily at 09:00.
Changes deeper down (e.g. a new repo inside `public/utilities/`) and new OneDrive folders wait for the next run
unless you start one yourself. From any folder:

```sh
# Preview, then apply in this terminal (prompts appear here):
python3 ~/Dev/public/portfolio/scripts/dev_sync.py --dry-run
python3 ~/Dev/public/portfolio/scripts/dev_sync.py

# Or start the background job now (waits 30 s, then prompts with a macOS dialog):
launchctl kickstart gui/$(id -u)/com.banditgawd.dev-sync
tail -f ~/Library/Logs/dev-sync.log          # watch it; Ctrl+C to stop watching

# Is the background job loaded?
launchctl list | grep dev-sync
```
If a run says "another dev-sync run is in progress", one is already going: wait for it to finish (check the log).

## Future to-dos

- **Private projects with the same timeline view** (unpublished repos, or personal/sentimental projects with no
  repo). This site is public: everything in this repo, photos included, is downloadable by anyone, and GitHub Pages
  can't require a login on a personal account. A password typed into the page would only hide things, not protect
  them. The plan that does protect them:
  1. A second OneDrive folder, e.g. `OneDrivePictures/PrivateProjects/`, and the same scripts run on it plus
     private repos (commit messages included).
  2. The output goes to a separate **private** repo and is deployed to Cloudflare Pages behind Cloudflare Access
     (free for personal use): you sign in with an emailed one-time code, from any device including your phone.
  3. The public site stays exactly as it is; nothing private ever enters this repo.
  Setup needed: a Cloudflare account, the private repo and its workflow (a copy of this one), an Access policy
  allowing your email, and the same rclone secret setup as here.

- **Project READMEs on the site:** consider showing all or part of each repo's README on its project page,
  where it describes the project better than the short blurb in `data/projects.json`. Open questions: the whole
  README or a chosen section, fetching it at build time (like the timelines) vs. in the browser, and handling
  relative image links and repos without a README.
