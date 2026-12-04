// Reel Notes front end (Pastel Kitsune theme). Hash routes:
//   #/            main page: category cards with 2x2 reel tiles
//   #/folder/X    every reel in folder X
//   #/reel/ID     topic page for one reel
//   #/profile     profile page

const $ = (id) => document.getElementById(id);
const view = $("view");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = (s) => DOMPurify.sanitize(marked.parse(s || ""));
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const enc = encodeURIComponent;

// ---------------------------------------------------------------- artwork (inline SVG)
const KITSUNE = `
<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect width="120" height="120" fill="#D5E6DF"/>
  <path d="M0 96 C30 84 50 100 70 92 S110 82 120 90 V120 H0Z" fill="#EAF2EE"/>
  <g stroke="#584152" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round">
    <path d="M28 30 L40 64 L54 50 Z" fill="#FBF8F1"/><path d="M33 40 L40 58 L47 51 Z" fill="#F2D5DC" stroke-width="1.4"/>
    <path d="M92 30 L80 64 L66 50 Z" fill="#FBF8F1"/><path d="M87 40 L80 58 L73 51 Z" fill="#F2D5DC" stroke-width="1.4"/>
    <path d="M60 46 C40 46 30 60 32 72 C34 84 46 96 60 100 C74 96 86 84 88 72 C90 60 80 46 60 46Z" fill="#FBF8F1"/>
    <path d="M60 80 C54 86 48 92 60 100 C72 92 66 86 60 80Z" fill="#F5EFE2" stroke-width="1.4"/>
    <path d="M46 70 Q50 66 54 70" fill="none"/>
    <circle cx="50" cy="71" r="3.4" fill="#7BA39C" stroke-width="1.4"/>
    <circle cx="70" cy="71" r="3.4" fill="#DFB45F" stroke-width="1.4"/>
    <path d="M57 83 L60 86 L63 83 Z" fill="#584152" stroke-width="1.2"/>
    <path d="M60 86 Q56 90 53 88 M60 86 Q64 90 67 88" fill="none" stroke-width="1.4"/>
    <path d="M38 76 L44 77 M38 80 L44 79 M82 76 L76 77 M82 80 L76 79" stroke="#CE6B8A" stroke-width="1.6"/>
    <path d="M56 54 L60 60 L64 54" fill="none" stroke="#CE6B8A" stroke-width="1.8"/>
  </g>
  <circle cx="74" cy="69.6" r="1" fill="#FBF8F1"/><circle cx="54" cy="69.6" r="1" fill="#FBF8F1"/>
</svg>`;

const ICON_PATHS = {
  recipe: '<path d="M4 12h16a8 8 0 0 1-16 0Z"/><path d="M9 8c0-2 2-2 2-4M13 8c0-2 2-2 2-4"/>',
  decoration: '<path d="M12 3v3M7 9h10l-2 8H9Z"/><path d="M10 17v3h4v-3"/>',
  tech: '<rect x="4" y="5" width="16" height="11" rx="2"/><path d="M2 19h20"/>',
  fitness: '<path d="M3 10v4M6 8v8M18 8v8M21 10v4M6 12h12"/>',
  travel: '<path d="M2 16l20-8-6 12-3-5Z"/>',
  default: '<path d="M12 3l2.2 5.6L20 9.4l-4.5 3.8L17 19l-5-3.1L7 19l1.5-5.8L4 9.4l5.8-.8Z"/>',
};
const icon = (folder) => {
  const p = ICON_PATHS[(folder || "").toLowerCase()] || ICON_PATHS.default;
  return `<svg viewBox="0 0 24 24" fill="none" stroke="#584152" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
};
const BIO_ICONS = [
  '<path d="M10 14a4 4 0 0 0 5.6 0l3-3a4 4 0 0 0-5.6-5.6l-1 1M14 10a4 4 0 0 0-5.6 0l-3 3a4 4 0 0 0 5.6 5.6l1-1"/>',
  '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3.5"/>',
  '<path d="M12 21s-6-5.6-6-10a6 6 0 0 1 12 0c0 4.4-6 10-6 10Z"/><circle cx="12" cy="11" r="2"/>',
];
const BIO_HINTS = ["Portfolio or zine link", "Current focus or status", "Location or studio note"];
const svgIcon = (p) => `<svg viewBox="0 0 24 24" fill="none" stroke="#584152" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;

const GALLERY_PLACEHOLDER = `
<svg viewBox="0 0 160 100" aria-hidden="true">
  <g stroke="#584152" stroke-width="1.5" fill="#FBF8F1" stroke-linejoin="round">
    <path d="M58 30 L66 52 L76 44 Z"/><path d="M102 30 L94 52 L84 44 Z"/>
    <path d="M80 40 C66 40 60 50 61 58 C62 67 70 75 80 78 C90 75 98 67 99 58 C100 50 94 40 80 40Z"/>
  </g>
  <circle cx="73" cy="58" r="2.4" fill="#7BA39C" stroke="#584152"/><circle cx="87" cy="58" r="2.4" fill="#DFB45F" stroke="#584152"/>
  <g fill="#F2D5DC" stroke="#584152" stroke-width="1.2"><circle cx="30" cy="30" r="5"/><circle cx="130" cy="70" r="5"/></g>
  <g fill="#DFB45F"><circle cx="30" cy="30" r="1.6"/><circle cx="130" cy="70" r="1.6"/></g>
</svg>`;

// ---------------------------------------------------------------- API
const ls = {
  get(k) { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
  set(k, v) { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} },
};
let pw = ls.get("reelnotes_pw");

// Password gate: one themed screen (no iPhone pop-up, so no auto-capitals or smart quotes),
// shared by every request that needs it.
let unlocking = null;
function askPassword(wrong = false) {
  if (unlocking) return unlocking;
  unlocking = new Promise((resolve) => {
    const lock = $("lock"), input = $("lockInput"), err = $("lockError");
    lock.hidden = false; err.hidden = !wrong; input.value = "";
    setTimeout(() => input.focus(), 50);
    $("lockForm").onsubmit = async (e) => {
      e.preventDefault();
      const tryPw = input.value.trim();
      if (!tryPw) return;
      $("lockGo").disabled = true;
      try {
        const r = await fetch("/api/ping", { headers: { "x-app-password": enc(tryPw) } });
        if (r.ok) {
          pw = tryPw; ls.set("reelnotes_pw", pw);
          lock.hidden = true; unlocking = null; resolve();
        } else {
          err.textContent = r.status === 401 ? "That's not it. Check the APP_PASSWORD you set in Render." : "Couldn't reach the app. Try again.";
          err.hidden = false; input.select();
        }
      } catch { err.textContent = "Couldn't reach the app. Try again."; err.hidden = false; }
      finally { $("lockGo").disabled = false; }
    };
  });
  return unlocking;
}

async function api(path, opts = {}) {
  const bodyJson = opts.json;
  for (let attempt = 0; attempt < 3; attempt++) {
    const o = { ...opts, headers: { ...(opts.headers || {}), "x-app-password": enc(pw) } };
    if (bodyJson !== undefined) {
      o.body = JSON.stringify(bodyJson);
      o.headers["content-type"] = "application/json";
      delete o.json;
    }
    const r = await fetch(path, o);
    if (r.status === 401) { await askPassword(!!pw); continue; }
    if (!r.ok) {
      let msg = "Something went wrong";
      try { msg = (await r.json()).detail || msg; } catch {}
      throw new Error(msg);
    }
    return r;
  }
  throw new Error("Password needed.");
}
const getJSON = async (p) => (await api(p)).json();
const img = (id, name) => `/api/reels/${enc(id)}/img/${enc(name)}?pw=${enc(pw)}`;

function toast(text) {
  const t = $("toast"); t.textContent = text; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 2200);
}

// Shrink a photo in the browser to a JPEG (handles iPhone HEIC too, via the browser's decoder).
function shrinkImage(file, maxSide, quality = 0.85) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const im = new Image();
    im.onload = () => {
      const k = Math.min(1, maxSide / Math.max(im.width, im.height));
      const c = document.createElement("canvas");
      c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
      c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      c.toBlob((b) => (b ? resolve(b) : reject(new Error("Couldn't read that photo."))), "image/jpeg", quality);
    };
    im.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Couldn't read that photo.")); };
    im.src = url;
  });
}
function pickPhoto() {
  return new Promise((resolve) => {
    const input = $("photoInput");
    input.value = "";
    input.onchange = () => resolve(input.files[0] || null);
    input.click();
  });
}

// ---------------------------------------------------------------- shared bits
let profile = null;
const avatarMarkup = () => (profile?.avatar ? `<img src="${esc(profile.avatar)}" alt="">` : KITSUNE);
const back = (href) => `<a class="back" href="${href}" aria-label="Back">‹</a>`;

// ---------------------------------------------------------------- main page
async function home() {
  const [lib, prof] = await Promise.all([getJSON("/api/library"), getJSON("/api/profile")]);
  profile = prof;
  const cards = lib.folders.map((f, i) => {
    const tiles = f.count
      ? `<div class="tiles">${[0, 1, 2, 3].map((k) => f.thumbs[k]
          ? `<button class="tile" data-reel="${esc(f.thumbs[k])}" aria-label="Open reel"><img loading="lazy" src="${img(f.thumbs[k], "thumb.jpg")}" alt=""></button>`
          : `<div class="tile blank"></div>`).join("")}</div>`
      : `<button class="tiles-empty" data-folder="${esc(f.name)}">Empty</button>`;
    return `<div class="cat ${i % 4 === 1 || i % 4 === 2 ? "alt" : ""}">
      <button class="head" data-folder="${esc(f.name)}"><span class="sage-pill">${esc(f.name)}</span>${f.count ? `<span class="count">${f.count}</span>` : ""}</button>
      ${tiles}</div>`;
  }).join("");
  const caption = lib.reels.length
    ? `${plural(lib.reels.length, "reel")} saved · tap ＋ to add another`
    : "Tap ＋ to add your first reel";
  view.innerHTML = `
    <div class="home-head">
      <div class="crest" aria-hidden="true"><span>狐之精靈</span></div>
      <div class="plaque"><h1>${esc(prof.name ? `${prof.name}'s Notes` : "Reel Notes")}</h1></div>
      <button class="avatar-btn" id="toProfile" aria-label="Profile">${avatarMarkup()}</button>
    </div>
    <div class="cat-grid">${cards}
      <button class="cat new" id="newFolder"><span class="sage-pill">Custom</span><span class="plus">＋</span></button>
    </div>
    <div class="footer-pill">${esc(caption)}</div>`;
  view.querySelectorAll("[data-folder]").forEach((b) => (b.onclick = () => go(`#/folder/${enc(b.dataset.folder)}`)));
  view.querySelectorAll("[data-reel]").forEach((b) => (b.onclick = () => go(`#/reel/${enc(b.dataset.reel)}`)));
  $("toProfile").onclick = () => go("#/profile");
  $("newFolder").onclick = async () => {
    const name = prompt("Name your new folder");
    if (!name || !name.trim()) return;
    try { await api("/api/folders", { method: "POST", json: { name } }); render(); } catch (e) { toast(e.message); }
  };
}

// ---------------------------------------------------------------- folder
const reelRow = (r) => `
  <a class="reel-row" href="#/reel/${enc(r.id)}">
    <img loading="lazy" src="${img(r.id, "thumb.jpg")}" alt="">
    <div><div class="t">${esc(r.title)}</div><div class="s">${esc(r.tldr)}</div></div>
  </a>`;

async function folderView(name) {
  const lib = await getJSON("/api/library");
  const reels = lib.reels.filter((r) => r.folder.toLowerCase() === name.toLowerCase());
  view.innerHTML = `
    <div class="topbar">${back("#/")}<span class="sage-pill">${esc(name)}</span><span class="spacer"></span>
      <button class="pill-btn cream" id="fmenu">Edit</button></div>
    <div class="reel-list">${reels.map(reelRow).join("") || `<div class="empty">No reels here yet. Tap ＋ to add one.</div>`}</div>`;
  $("fmenu").onclick = async () => {
    const choice = prompt(`Rename "${name}" (type a new name), or type DELETE to remove this folder.`);
    if (!choice || !choice.trim()) return;
    try {
      if (choice.trim() === "DELETE") {
        await api(`/api/folders/${enc(name)}`, { method: "DELETE" });
        go("#/");
      } else {
        await api(`/api/folders/${enc(name)}`, { method: "PATCH", json: { name: choice } });
        go(`#/folder/${enc(choice.trim())}`, true);
      }
    } catch (e) { toast(e.message); }
  };
}

// ---------------------------------------------------------------- topic page (one reel)
async function reelView(id) {
  const [r, lib] = await Promise.all([getJSON(`/api/reels/${enc(id)}`), getJSON("/api/library")]);
  const folderOpts = lib.folders.map((f) => `<option ${f.name === r.folder ? "selected" : ""}>${esc(f.name)}</option>`).join("")
    + `<option value="__new">＋ New folder…</option>`;
  const links = r.links || [];
  const atPills = links.map((l) => {
    const href = l.url || `https://www.google.com/search?q=${enc(l.name)}`;
    return `<a class="at-pill" href="${esc(href)}" target="_blank" rel="noopener"><b>@</b><span>${esc(l.name)}</span></a>`;
  }).join("");
  const linkNotes = links.map((l) => `<li><b>${esc(l.name)}</b> — ${esc(l.description)}<span class="src">${esc(l.source)}</span></li>`).join("");
  const pics = r.pictures || [];
  const gallery = pics.length
    ? pics.map((p) => `<figure><img loading="lazy" src="${img(r.id, p.file)}" alt="${esc(p.caption)}">
        ${p.caption ? `<figcaption>${esc(p.caption)}</figcaption>` : ""}
        <button class="rm" data-rm="${esc(p.file)}" aria-label="Remove picture">×</button></figure>`).join("")
    : `<div class="placeholder">${GALLERY_PLACEHOLDER}</div>`;
  const handle = r.author_handle || "";

  view.innerHTML = `
    <div class="topbar">${back(`#/folder/${enc(r.folder)}`)}
      <label class="cat-badge" title="Move to another folder"><span class="sage-pill">${esc(r.folder)} ▾</span>
        <select id="moveTo" aria-label="Folder">${folderOpts}</select></label>
      <span class="spacer"></span>
    </div>

    <div class="sub-card">
      <h1>${esc(r.title)}</h1>
      <div class="sub-tag">${r.author ? `<span class="tag">${esc(r.author)}</span>` : ""}<span class="tag">${esc(new Date(r.created_at).toLocaleDateString())}</span></div>
      <div class="tldr">${esc(r.tldr)}</div>
      <div class="panel-title">Notes</div>
      <div class="notes">${md(r.notes_md)}</div>
      ${r.steps?.length ? `<div class="panel-title">Steps</div><ol class="notes">${r.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
      ${r.on_screen_text_md ? `<div class="panel-title">On screen</div><div class="notes">${md(r.on_screen_text_md)}</div>` : ""}
    </div>

    ${links.length ? `<div class="section-card celadon"><div class="panel-title">Other links</div>
      <div class="at-links">${atPills}</div><ul class="link-notes">${linkNotes}</ul></div>` : ""}

    <div class="section-card"><div class="panel-title">Other impo pics</div>
      <div class="gallery"><div class="gallery-inner">${gallery}</div></div>
      ${pics.length > 1 ? `<div class="gallery-dots">${pics.map(() => "<i></i>").join("")}</div>` : ""}
      <div class="gallery-row"><button class="pill-btn mint" id="addPhoto">＋ Upload Photo</button></div>
    </div>

    ${r.url ? `<a class="insta-pill" href="${esc(r.url)}" target="_blank" rel="noopener"><span class="at">@</span>
      <span>Open on Instagram${handle ? ` · @${esc(handle)}` : ""}</span><span class="arrow">↗</span></a>` : ""}

    <div class="actions">
      ${navigator.share ? `<button class="pill-btn cream" id="share">Share</button>` : ""}
      <button class="pill-btn cream" id="copy">Copy</button>
      <a class="pill-btn cream" href="/api/reels/${enc(r.id)}/markdown?download=1&pw=${enc(pw)}">Download</a>
      <button class="pill-btn rose" id="del">Delete</button>
    </div>
    ${r.transcript ? `<details class="raw"><summary>Full transcript</summary><pre>${esc(r.transcript)}</pre></details>` : ""}
    ${r.caption ? `<details class="raw"><summary>Original caption</summary><pre>${esc(r.caption)}</pre></details>` : ""}`;

  $("moveTo").onchange = async (e) => {
    let folder = e.target.value;
    if (folder === "__new") {
      folder = prompt("New folder name");
      if (!folder || !folder.trim()) { e.target.value = r.folder; return; }
    }
    try {
      await api(`/api/reels/${enc(r.id)}`, { method: "PATCH", json: { folder } });
      toast(`Moved to ${folder.trim()}`); render();
    } catch (err) { toast(err.message); }
  };
  $("addPhoto").onclick = async () => {
    const file = await pickPhoto();
    if (!file) return;
    try {
      toast("Uploading…");
      const blob = await shrinkImage(file, 1600);
      const fd = new FormData();
      fd.append("image", blob, "photo.jpg");
      fd.append("caption", prompt("Caption for this photo (optional)") || "");
      await api(`/api/reels/${enc(r.id)}/pictures`, { method: "POST", body: fd });
      toast("Photo added"); render();
    } catch (err) { toast(err.message); }
  };
  view.querySelectorAll("[data-rm]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Remove this picture?")) return;
    await api(`/api/reels/${enc(r.id)}/pictures/${enc(b.dataset.rm)}`, { method: "DELETE" });
    render();
  }));
  const mdText = async () => (await api(`/api/reels/${enc(r.id)}/markdown`)).text();
  $("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(await mdText()); toast("Copied"); } catch { toast("Couldn't copy"); }
  };
  if ($("share")) $("share").onclick = async () => { try { await navigator.share({ title: r.title, text: await mdText() }); } catch {} };
  $("del").onclick = async () => {
    if (!confirm(`Delete "${r.title}"?`)) return;
    await api(`/api/reels/${enc(r.id)}`, { method: "DELETE" });
    toast("Deleted");
    go(`#/folder/${enc(r.folder)}`, true);
  };
}

// ---------------------------------------------------------------- profile
async function profileView() {
  const [prof, lib] = await Promise.all([getJSON("/api/profile"), getJSON("/api/library")]);
  profile = prof;
  const h = prof.instagram;
  const rows = [0, 1, 2].map((i) => {
    const text = (prof.bio || [])[i] || "";
    const isLink = /^https?:\/\//.test(text) || /^[\w-]+\.[a-z]{2,}(\/|$)/i.test(text);
    const href = isLink ? (text.startsWith("http") ? text : `https://${text}`) : "";
    const inner = `<span class="ic">${svgIcon(BIO_ICONS[i])}</span><span class="txt ${text ? "" : "muted"}">${esc(text || BIO_HINTS[i])}</span>`;
    return href ? `<a class="bio-row" href="${esc(href)}" target="_blank" rel="noopener">${inner}</a>` : `<div class="bio-row">${inner}</div>`;
  }).join("");

  view.innerHTML = `
    <div class="topbar">${back("#/")}<span class="sage-pill">Profile</span><span class="spacer"></span>
      <button class="pill-btn cream" id="editBtn">Edit</button></div>
    <div class="portrait-wrap">
      <div class="portrait">${avatarMarkup()}</div>
      <i class="blossom p1"></i><i class="blossom p2"></i><span class="spark s1">✦</span><span class="spark s2">✦</span>
    </div>
    ${prof.name ? `<div class="pname">${esc(prof.name)}</div>` : ""}
    <div class="handle-row">${h
      ? `<a class="handle-pill" href="https://www.instagram.com/${enc(h)}/" target="_blank" rel="noopener">@${esc(h)}</a>`
      : `<button class="handle-pill" id="addHandle">@insta_username</button>`}</div>
    <div class="stats">${plural(lib.reels.length, "reel")} · ${plural(lib.folders.filter((f) => f.count).length, "folder")}</div>
    <div class="bio-rows">${rows}</div>

    <form class="soft-card edit-card" id="editForm" hidden>
      <label for="pName">Name</label><input id="pName" type="text" value="${esc(prof.name)}" autocomplete="name">
      <label for="pHandle">Instagram username</label><input id="pHandle" type="text" value="${esc(h)}" placeholder="yourname" autocapitalize="off" autocorrect="off">
      ${[0, 1, 2].map((i) => `<label for="bio${i}">${BIO_HINTS[i]}</label><input id="bio${i}" type="text" value="${esc((prof.bio || [])[i] || "")}">`).join("")}
      <div class="edit-row">
        <button type="button" class="pill-btn mint" id="pickAvatar">Change photo</button>
        ${prof.avatar ? `<button type="button" class="pill-btn cream" id="resetAvatar">Use kitsune</button>` : ""}
      </div>
      <button class="pill-btn sage wide">Save</button>
    </form>

    ${lib.reels.length ? `<div class="panel-title" style="color:#FBF8F1;margin-top:18px">All reels</div><div class="reel-list">${lib.reels.map(reelRow).join("")}</div>` : ""}`;

  const toggle = () => { $("editForm").hidden = !$("editForm").hidden; if (!$("editForm").hidden) $("editForm").scrollIntoView({ behavior: "smooth" }); };
  $("editBtn").onclick = toggle;
  if ($("addHandle")) $("addHandle").onclick = toggle;
  $("pickAvatar").onclick = async () => {
    const file = await pickPhoto();
    if (!file) return;
    try {
      const blob = await shrinkImage(file, 256, 0.82);
      const dataUrl = await new Promise((res) => { const fr = new FileReader(); fr.onload = () => res(fr.result); fr.readAsDataURL(blob); });
      await api("/api/profile", { method: "PUT", json: { avatar: dataUrl } });
      toast("Photo updated"); render();
    } catch (e) { toast(e.message); }
  };
  if ($("resetAvatar")) $("resetAvatar").onclick = async () => { await api("/api/profile", { method: "PUT", json: { avatar: "" } }); render(); };
  $("editForm").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/profile", { method: "PUT", json: {
        name: $("pName").value, instagram: $("pHandle").value,
        bio: [0, 1, 2].map((i) => $(`bio${i}`).value),
      } });
      toast("Saved"); render();
    } catch (err) { toast(err.message); }
  };
}

// ---------------------------------------------------------------- router
function go(hash, replace = false) {
  if (replace) { history.replaceState(null, "", hash); render(); } else location.hash = hash;
}
async function render() {
  const [, kind, arg] = (location.hash || "#/").match(/^#\/?([^/]*)\/?(.*)$/) || [];
  view.scrollTop = 0;
  try {
    if (kind === "folder") await folderView(decodeURIComponent(arg));
    else if (kind === "reel") await reelView(decodeURIComponent(arg));
    else if (kind === "profile") await profileView();
    else await home();
  } catch (e) {
    view.innerHTML = `<div class="topbar">${kind ? back("#/") : ""}</div><div class="error">${esc(e.message)}</div>`;
  }
}
window.addEventListener("hashchange", render);

// ---------------------------------------------------------------- add a reel
const sheet = $("sheet"), fileInput = $("file"), drop = $("drop");
const openSheet = () => { sheet.hidden = false; $("formError").hidden = true; };
const closeSheet = () => { sheet.hidden = true; };
$("fab").onclick = openSheet;
sheet.querySelector("[data-close]").onclick = closeSheet;

drop.onclick = () => fileInput.click();
drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") fileInput.click(); };
fileInput.onchange = showFile;
function showFile() {
  const f = fileInput.files[0];
  drop.textContent = f ? `🎬 ${f.name}` : "Choose a saved video";
  drop.classList.toggle("has", !!f);
}

function findUrl(text) {
  const m = (text || "").match(/https?:\/\/[^\s"'<>]+/g) || [];
  return m.find((u) => /instagram\.com|instagr\.am/.test(u)) || m[0] || "";
}
$("paste").onclick = async () => {
  try { const t = await navigator.clipboard.readText(); $("url").value = findUrl(t) || t.trim(); }
  catch { $("url").focus(); }
};

$("form").onsubmit = async (e) => {
  e.preventDefault();
  const url = $("url").value.trim(), file = fileInput.files[0];
  if (!url && !file) { $("formError").textContent = "Paste a reel link or choose a video."; $("formError").hidden = false; return; }
  const fd = new FormData();
  fd.append("url", url);
  fd.append("caption", $("caption").value);
  if (file) fd.append("video", file);
  $("go").disabled = true;
  try {
    banner(file ? "Uploading video…" : "Starting…");
    closeSheet();
    const j = await (await api("/api/process", { method: "POST", body: fd })).json();
    $("url").value = ""; $("caption").value = ""; fileInput.value = ""; showFile();
    ls.set("reelnotes_job", j.id);
    await watch(j.id);
  } catch (err) {
    banner(null);
    openSheet(); $("formError").textContent = err.message; $("formError").hidden = false;
  } finally { $("go").disabled = false; }
};

function banner(text, isErr = false) {
  const b = $("banner");
  if (!text) { b.hidden = true; return; }
  b.hidden = false; b.classList.toggle("err", isErr);
  b.querySelector(".spin").hidden = isErr;
  $("bannerText").textContent = text;
  b.onclick = isErr ? () => (b.hidden = true) : null;
}

const STAGE_LABEL = {
  "Downloading reel": "Fetching the reel", "Sending video to Gemini": "Sending the video",
  "Watching and listening": "Watching & writing your notes", "Saving pictures": "Saving pictures", "Saving": "Saving",
};
async function watch(id) {
  while (true) {
    let j;
    try {
      const r = await fetch(`/api/jobs/${id}`, { headers: { "x-app-password": enc(pw) } });
      if (r.status === 404) { ls.set("reelnotes_job", ""); banner("That reel was interrupted (the server restarted). Please add it again. Tap to hide.", true); return; }
      j = await r.json();
    } catch { await sleep(3000); continue; }   // offline for a moment: keep trying
    if (j.status === "running") { banner(`${STAGE_LABEL[j.stage] || j.stage}…`); await sleep(1500); continue; }
    ls.set("reelnotes_job", "");
    if (j.status === "done") {
      banner(null);
      toast(`Saved to ${j.folder}`);
      go(`#/reel/${enc(j.reel_id)}`);
    } else {
      banner(`${j.error} Tap to hide.`, true);
    }
    return;
  }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- start
(async () => {
  // Shared from Instagram (iPhone Shortcut / Android share sheet) -> start right away.
  const q = new URLSearchParams(location.search);
  const shared = findUrl([q.get("url"), q.get("text"), q.get("title")].filter(Boolean).join(" "));
  if (shared) history.replaceState(null, "", "/" + location.hash);
  await render();
  if (shared) { $("url").value = shared; $("form").requestSubmit(); return; }
  const pending = ls.get("reelnotes_job");
  if (pending) watch(pending);
})();

// iOS: after the keyboard closes, snap the page back so nothing stays hidden under the status bar.
document.addEventListener("focusout", () => setTimeout(() => window.scrollTo(0, 0), 50));

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
