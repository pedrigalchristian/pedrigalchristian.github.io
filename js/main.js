/* Portfolio front end: plain JS, no build step.
 * Data files (all generated or hand-edited, served statically):
 *   data/catalog.json         every project shown (written by build_timeline.py from OneDrive folders,
 *                             GitHub and data/projects.json); data/projects.json is the fallback
 *   data/media.json           written by scripts/build_media.py
 *   data/repos.json           written by scripts/build_timeline.py (repo stars / visibility)
 *   data/timeline/<id>.json   written by scripts/build_timeline.py
 */
const Portfolio = (() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid != null) n.append(kid);
    return n;
  };

  // Hide/show without relying on CSS (a stale cached stylesheet can't break it).
  const setShown = (node, shown) => { node.hidden = !shown; node.style.display = shown ? "" : "none"; };

  const getJSON = async (url, fallback) => {
    try {
      const r = await fetch(url, { cache: "no-cache" });
      return r.ok ? await r.json() : fallback;
    } catch { return fallback; }
  };

  const fmtDate = (iso) => iso
    ? new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })
    : "";

  // Folder names match case-insensitively: OneDrive often doesn't upload a rename that only changes case.
  const mediaFor = (media, project) => {
    const want = (project.media || "").toLowerCase();
    const key = want && Object.keys(media).find((k) => k.toLowerCase() === want);
    return (key && media[key].items) || [];
  };

  // Display name from a folder/repo name: "ball-on-beam" -> "Ball On Beam", "3d-pacman" -> "3D Pacman",
  // "adaptive_navigation" -> "Adaptive Navigation", "FullAdderCircuit" -> "Full Adder Circuit".
  // In each word the first letter is capitalized, even after leading digits.
  const titleCase = (name) => name
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .split(/[-_\s]+/).filter(Boolean)
    .map((w) => w.toLowerCase().replace(/[a-z]/, (c) => c.toUpperCase()))
    .join(" ");

  // A project's title: an explicit "title" in projects.json wins; otherwise it comes from the repo name,
  // then the OneDrive media folder, then the id.
  const titleOf = (p) => p.title || titleCase((p.repo || "").split("/")[1] || p.media || p.id);

  // Tile without photos: the repo's language split as a thin segmented bar (one hue, largest share most
  // prominent, "Other" in neutral gray) above a list that names each part and its share.
  function languageThumb(langs) {
    const shade = (l, i) => (l.name === "Other" ? "other" : String(i + 1));
    const label = langs.map((l) => `${l.name} ${l.pct}%`).join(", ");
    return el("div", { class: "thumb langs", role: "img", "aria-label": `Languages: ${label}` },
      el("div", { class: "lang-bar" }, langs.map((l, i) =>
        el("span", { class: `lang-seg s-${shade(l, i)}`, style: `flex-grow: ${l.pct}`, title: `${l.name} ${l.pct}%` }))),
      el("ul", { class: "lang-list" }, langs.map((l, i) =>
        el("li", {},
          el("span", { class: `lang-dot s-${shade(l, i)}` }),
          el("span", { class: "lang-name", text: l.name }),
          el("span", { class: "lang-pct", text: `${l.pct < 1 ? "<1" : l.pct}%` })))),
    );
  }

  const repoUrl = (repo) => `https://github.com/${repo}`;

  /* ---------- index.html ---------- */
  async function renderIndex() {
    const [site, media, repos] = await Promise.all([
      getJSON("data/catalog.json", null).then((c) => c || getJSON("data/projects.json", { projects: [] })),
      getJSON("data/media.json", {}),
      getJSON("data/repos.json", {}),
    ]);

    document.title = site.name || "Portfolio";
    $("#site-name").textContent = site.name || "Portfolio";
    $("#site-tagline").textContent = site.tagline || "";
    const links = $("#site-links");
    if (site.links?.github) links.append(el("a", { href: site.links.github, text: "GitHub" }));
    if (site.links?.email) links.append(el("a", { href: `mailto:${site.links.email}`, text: "Email" }));

    const projects = [...site.projects].sort((a, b) => (b.featured === true) - (a.featured === true));
    const grid = $("#project-grid");

    const cards = projects.map((p) => {
      const items = mediaFor(media, p);
      const images = items.filter((m) => m.type === "image");
      const thumbItem = images[images.length - 1] || items.find((m) => m.poster);
      const thumbSrc = thumbItem && (thumbItem.type === "image" ? thumbItem.src : thumbItem.poster);
      const info = p.repo ? repos[p.repo] : null;

      const card = el("a", { class: "card", href: `project.html?id=${encodeURIComponent(p.id)}` },
        thumbSrc
          ? el("img", { class: "thumb", src: thumbSrc, alt: "", loading: "lazy" })
          : p.languages && p.languages.length
            ? languageThumb(p.languages)
            : el("div", { class: "thumb placeholder", text: "⌁" }),
        el("div", { class: "body" },
          p.featured ? el("span", { class: "badge", text: "Featured" }) : null,
          el("h3", { text: titleOf(p) }),
          el("p", { text: p.blurb }),
          el("div", { class: "chips" }, (p.tags || []).map((t) => el("span", { class: "chip", text: t }))),
          el("div", { class: "meta" },
            el("span", { text: items.length ? `${items.length} photo${items.length === 1 ? "" : "s"}/video${items.length === 1 ? "" : "s"}` : "" }),
            el("span", { text: info?.pushed_at ? `updated ${fmtDate(info.pushed_at)}` : "" }),
          ),
        ),
      );
      card.dataset.tags = (p.tags || []).join("|");
      return card;
    });
    grid.append(...cards);

    // Tag filter
    const tags = [...new Set(projects.flatMap((p) => p.tags || []))].sort();
    const filter = $("#tag-filter");
    let active = null;
    const apply = () => {
      for (const c of cards) setShown(c, !active || c.dataset.tags.split("|").includes(active));
      for (const b of filter.children) b.classList.toggle("active", b.dataset.tag === (active || ""));
    };
    const chip = (label, tag) => el("button", {
      class: "chip", text: label, "data-tag": tag,
      onclick: () => { active = tag || null; apply(); },
    });
    filter.append(chip("All", ""), ...tags.map((t) => chip(t, t)));
    apply();
  }

  /* ---------- project.html ---------- */
  // Caption: the one set on the OneDrive website; otherwise a tidied file name ("BallOnBeam-Version4.heic" ->
  // "Ball On Beam Version 4"), except camera-generated names like IMG_5585, which say nothing.
  const CAMERA_NAME = /^(img|dsc|dscn|dscf|pxl|mvimg|vid|gopr|screenshot|screen recording)[\s_-]?\d/i;
  function captionOf(item) {
    if (item.caption) return item.caption;
    const stem = item.name.split("/").pop().replace(/\.[^.]+$/, "");
    if (CAMERA_NAME.test(stem)) return "";
    return stem.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/([A-Za-z])(\d)/g, "$1 $2")
      .split(/[-_\s]+/).filter(Boolean).join(" ");
  }
  // Why a commit is highlighted on the timeline (see build_timeline.py): a git tag, a "Highlight:" trailer,
  // a breaking change, or one of the project's largest commits by lines changed.
  function badges(c) {
    const out = [];
    for (const t of c.tags || []) out.push(el("span", { class: "hl hl-tag", text: t, title: "Tagged release" }));
    for (const r of c.highlight.reasons) {
      if (r === "highlight") out.push(el("span", { class: "hl hl-star", text: "★ highlight" }));
      if (r === "breaking") out.push(el("span", { class: "hl hl-breaking", text: "breaking change" }));
      if (r === "large") out.push(el("span", { class: "hl", text: `${c.lines.toLocaleString()} lines`,
        title: "One of this project's largest commits (lines added + removed)" }));
    }
    return out;
  }
  function tile(item, onOpen) {
    const isVideo = item.type === "video";
    const caption = captionOf(item);
    const button = el("button", { class: "tile", title: caption || item.name, onclick: () => onOpen(item) },
      el("img", { src: isVideo ? item.poster : item.src, alt: caption || item.name, loading: "lazy" }),
      isVideo ? el("span", { class: "play", text: "▶" }) : null,
    );
    return el("figure", { class: "fig" }, button, caption ? el("figcaption", { text: caption }) : null);
  }

  function openLightbox(item) {
    const dlg = $("#lightbox");
    const body = $(".lb-body", dlg);
    body.replaceChildren(item.type === "video"
      ? el("video", { src: item.src, poster: item.poster, controls: true, autoplay: true, playsinline: true })
      : el("img", { src: item.src, alt: item.name }));
    $(".lb-caption", dlg).textContent = [item.caption, fmtDate(item.taken), item.name].filter(Boolean).join(" · ");
    dlg.showModal();
  }

  // Used when no data/timeline/<id>.json exists: group media by day.
  function timelineFromMedia(items) {
    const byDay = new Map();
    for (const m of items) {
      const day = (m.taken || "").slice(0, 10) || "undated";
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day).push(m);
    }
    return [...byDay.entries()].sort(([a], [b]) => a.localeCompare(b))
      .map(([day, media]) => ({ commit: null, date: media[0].taken, label: day === "undated" ? "Undated" : "", media }));
  }

  async function renderProject() {
    const id = new URLSearchParams(location.search).get("id");
    const [site, media, repos] = await Promise.all([
      getJSON("data/catalog.json", null).then((c) => c || getJSON("data/projects.json", { projects: [] })),
      getJSON("data/media.json", {}),
      getJSON("data/repos.json", {}),
    ]);
    const p = site.projects.find((x) => x.id === id);
    if (!p) { $("#p-title").textContent = "Project not found"; return; }

    const title = titleOf(p);
    document.title = `${title} · ${site.name || "Portfolio"}`;
    $("#p-title").textContent = title;
    $("#p-blurb").textContent = p.blurb || "";
    $("#p-tags").append(...(p.tags || []).map((t) => el("span", { class: "chip", text: t })));

    const links = $("#p-links");
    const info = p.repo ? repos[p.repo] : null;
    if (p.repo && !(info && info.missing)) links.append(el("a", { href: repoUrl(p.repo), text: "Source on GitHub" }));
    if (p.demo) links.append(el("a", { href: p.demo, text: "Live demo" }));
    for (const yt of p.youtube || []) {
      const vid = (yt.match(/(?:v=|youtu\.be\/|embed\/)([\w-]{11})/) || [])[1];
      if (vid) $("#p-youtube").append(el("iframe", {
        class: "yt", src: `https://www.youtube-nocookie.com/embed/${vid}`, loading: "lazy",
        allow: "encrypted-media; picture-in-picture", allowfullscreen: true, title,
      }));
    }

    const items = mediaFor(media, p);
    const tl = await getJSON(`data/timeline/${encodeURIComponent(p.id)}.json`, null);
    const entries = tl?.entries || timelineFromMedia(items);

    // Timeline: commits with media get full entries; runs of media-less commits collapse to one line.
    // Order (oldest or newest first) applies to the timeline and the gallery and is remembered per browser.
    const list = $("#timeline");
    const gallery = $("#gallery");
    const ORDER_KEY = "portfolio.order";
    const render = (newestFirst) => {
      const ordered = newestFirst ? [...entries].reverse() : entries;
      const inOrder = (arr) => (newestFirst ? [...arr].reverse() : arr);
      list.replaceChildren();
      let quietRun = [];
      const flushQuiet = () => {
        if (!quietRun.length) return;
        const dates = quietRun.map((e) => e.commit.date).sort();
        const only = quietRun[0].commit;
        list.append(el("li", { class: "quiet" },
          el("div", { class: "tl-msg collapsed" },
            quietRun.length === 1
              ? [el("a", { class: "tl-sha", href: only.url, text: only.short }), " ", only.message.split("\n")[0]]
              : `${quietRun.length} commits without media · ${[...new Set([fmtDate(dates[0]), fmtDate(dates[dates.length - 1])])].join(" – ")}`)));
        quietRun = [];
      };
      for (const e of ordered) {
        if (e.commit && !e.media.length && !e.commit.highlight) { quietRun.push(e); continue; }
        flushQuiet();
        const c = e.commit;
        // A commit entry shows only media attached to it (Media: trailer or pins.txt); photo entries stand alone.
        const h = c && c.highlight;
        const subject = c ? c.message.split("\n")[0] : "";
        list.append(el("li", { class: c ? (h ? "highlight" : "") : "photos" },
          el("div", { class: "tl-head" },
            c ? el("a", { class: "tl-sha", href: c.url, text: c.short }) : el("span", { class: "tl-kind", text: "Photos" }),
            el("span", { class: "tl-date", text: c ? fmtDate(c.date) : (e.label || fmtDate(e.date)) }),
            ...(h ? badges(c) : []),
          ),
          h && h.title ? el("p", { class: "tl-title", text: h.title }) : null,
          c ? el("p", { class: "tl-msg" + (h && h.title ? " sub" : ""), text: subject }) : null,
          el("div", { class: "tl-media" }, inOrder(e.media).map((m) => tile(m, openLightbox))),
        ));
      }
      flushQuiet();
      if (!entries.length) list.append(el("li", { class: "no-commit" }, el("p", { class: "empty", text: "No build log yet." })));

      gallery.replaceChildren(...inOrder(items).map((m) => tile(m, openLightbox)));
      if (!items.length) gallery.append(el("p", { class: "empty", text: "No published media yet." }));

      for (const o of document.querySelectorAll("[data-order]")) o.classList.toggle("active", (o.dataset.order === "newest") === newestFirst);
    };
    let newestFirst = localStorage.getItem(ORDER_KEY) === "newest";
    render(newestFirst);
    for (const b of document.querySelectorAll("[data-order]")) {
      b.addEventListener("click", () => {
        newestFirst = b.dataset.order === "newest";
        localStorage.setItem(ORDER_KEY, newestFirst ? "newest" : "oldest");
        render(newestFirst);
      });
    }

    for (const b of document.querySelectorAll("[data-view]")) {
      b.addEventListener("click", () => {
        for (const o of document.querySelectorAll("[data-view]")) o.classList.toggle("active", o === b);
        setShown(list, b.dataset.view === "timeline");
        setShown(gallery, b.dataset.view === "gallery");
      });
    }

    const dlg = $("#lightbox");
    $(".lb-close", dlg).addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", (ev) => { if (ev.target === dlg) dlg.close(); });
    dlg.addEventListener("close", () => $(".lb-body", dlg).replaceChildren());
  }

  return { renderIndex, renderProject };
})();
