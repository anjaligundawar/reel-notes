// Reel Notes front end: a small hash-routed app.
//   #/            folders (home)
//   #/folder/X    reels in folder X
//   #/reel/ID     one reel's notes
//   #/profile     profile + all reels

const $ = (id) => document.getElementById(id);
const view = $("view");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = (s) => DOMPurify.sanitize(marked.parse(s || ""));

// ---------------------------------------------------------------- storage helpers + API
const ls = {
  get(k) { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
  set(k, v) { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} },
};
let pw = ls.get("reelnotes_pw");

async function api(path, opts = {}) {
  opts.headers = { ...(opts.headers || {}), "x-app-password": pw };
  if (opts.json !== undefined) {
    opts.body = JSON.stringify(opts.json);
    opts.headers["content-type"] = "application/json";
    delete opts.json;
  }
  let r = await fetch(path, opts);
  if (r.status === 401) {
    const entered = window.prompt("Password for Reel Notes");
    if (entered === null) throw new Error("Password needed.");
    pw = entered; ls.set("reelnotes_pw", pw);
    opts.headers["x-app-password"] = pw;
    r = await fetch(path, opts);
    if (r.status === 401) throw new Error("Wrong password.");
  }
  if (!r.ok) {
    let msg = "Something went wrong";
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r;
}
const getJSON = async (p) => (await api(p)).json();
const img = (id, name) => `/api/reels/${encodeURIComponent(id)}/img/${name}?pw=${encodeURIComponent(pw)}`;

function toast(text) {
  const t = $("toast"); t.textContent = text; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 2200);
}

// ---------------------------------------------------------------- views
const topbar = (title, { back, right = "", center = false } = {}) => `
  <div class="topbar">
    ${back ? `<a class="iconbtn" href="${back}" aria-label="Back">‹</a>` : ""}
    <h1 class="${center ? "center" : ""}">${esc(title)}</h1>
    ${right || (back ? `<span style="width:40px"></span>` : "")}
  </div>`;

let profile = null;
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const initial = () => ((profile?.name || profile?.instagram || "R").trim()[0] || "R").toUpperCase();

async function home() {
  const [lib, prof] = await Promise.all([getJSON("/api/library"), getJSON("/api/profile")]);
  profile = prof;
  const cards = lib.folders.map((f) => {
    const cells = [0, 1, 2, 3].map((i) => f.thumbs[i]
      ? `<div class="cell"><img loading="lazy" src="${img(f.thumbs[i], "thumb.jpg")}" alt=""></div>`
      : `<div class="cell"></div>`).join("");
    return `<button class="folder" data-folder="${esc(f.name)}">
      <div class="label">${esc(f.name)}<span>${f.count || ""}</span></div>
      <div class="quad">${cells}</div></button>`;
  }).join("");
  view.innerHTML = `
    ${topbar("Reel Notes", { right: `<button class="avatar" id="toProfile" aria-label="Profile">${esc(initial())}</button>` })}
    <div class="folders">${cards}
      <button class="folder new" id="newFolder"><div class="label">New folder</div><div class="quad">+</div></button>
    </div>
    ${lib.reels.length ? "" : `<p class="empty">Tap + to add your first reel. It'll be sorted into a folder for you.</p>`}`;
  view.querySelectorAll("[data-folder]").forEach((b) => (b.onclick = () => go(`#/folder/${encodeURIComponent(b.dataset.folder)}`)));
  $("toProfile").onclick = () => go("#/profile");
  $("newFolder").onclick = async () => {
    const name = prompt("Folder name");
    if (!name || !name.trim()) return;
    await api("/api/folders", { method: "POST", json: { name } });
    render();
  };
}

const reelRow = (r) => `
  <a class="reelrow" href="#/reel/${encodeURIComponent(r.id)}">
    <img loading="lazy" src="${img(r.id, "thumb.jpg")}" alt="">
    <div><div class="t">${esc(r.title)}</div><div class="s">${esc(r.tldr)}</div></div>
  </a>`;

async function folderView(name) {
  const lib = await getJSON("/api/library");
  const reels = lib.reels.filter((r) => r.folder.toLowerCase() === name.toLowerCase());
  view.innerHTML = `
    ${topbar(name, { back: "#/", center: true, right: `<button class="iconbtn" id="fmenu" aria-label="Folder options">⋯</button>` })}
    <div class="reels">${reels.map(reelRow).join("") || `<p class="empty">No reels here yet.</p>`}</div>`;
  $("fmenu").onclick = async () => {
    const choice = prompt(`Type a new name to rename "${name}", or type DELETE to remove this folder.`);
    if (!choice || !choice.trim()) return;
    try {
      if (choice.trim() === "DELETE") {
        await api(`/api/folders/${encodeURIComponent(name)}`, { method: "DELETE" });
        go("#/");
      } else {
        await api(`/api/folders/${encodeURIComponent(name)}`, { method: "PATCH", json: { name: choice } });
        go(`#/folder/${encodeURIComponent(choice.trim())}`, true);
      }
    } catch (e) { toast(e.message); }
  };
}

let currentReel = null;

async function reelView(id) {
  const [r, lib] = await Promise.all([getJSON(`/api/reels/${encodeURIComponent(id)}`), getJSON("/api/library")]);
  currentReel = r;
  const folderOpts = lib.folders.map((f) => `<option ${f.name === r.folder ? "selected" : ""}>${esc(f.name)}</option>`).join("")
    + `<option value="__new">+ New folder…</option>`;
  const links = (r.links || []).map((l) => `
    <li><span class="ic">🔗</span><div>
      <div class="nm">${l.url ? `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.name)}</a>` : esc(l.name)}
        <span class="src">${esc(l.source)}</span></div>
      <div class="ds">${esc(l.description)}${!l.url ? ` · <a href="https://www.google.com/search?q=${encodeURIComponent(l.name)}" target="_blank" rel="noopener">search</a>` : ""}</div>
    </div></li>`).join("");
  const pics = (r.pictures || []).map((p) => `
    <figure><img loading="lazy" src="${img(r.id, p.file)}" alt="${esc(p.caption)}"><figcaption>${esc(p.caption)}</figcaption></figure>`).join("");
  const handle = r.author_handle || "";

  view.innerHTML = `
    ${topbar(r.title, { back: `#/folder/${encodeURIComponent(r.folder)}`, center: true })}
    <div class="chiprow">
      <select class="chip" id="moveTo" aria-label="Folder">${folderOpts}</select>
      ${r.author ? `<span class="chip">${esc(r.author)}</span>` : ""}
    </div>
    <div class="tldr">${esc(r.tldr)}</div>
    <div class="md">${md(r.notes_md)}</div>
    ${r.steps?.length ? `<div class="section"><h3>Steps</h3><ol class="md">${r.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol></div>` : ""}
    ${links ? `<div class="section"><h3>Links & resources</h3><ul class="links">${links}</ul></div>` : ""}
    ${pics ? `<div class="section"><h3>Pictures</h3><div class="pics ${r.pictures.length === 1 ? "one" : ""}">${pics}</div></div>` : ""}
    ${r.on_screen_text_md ? `<div class="section"><h3>On-screen text</h3><div class="md">${md(r.on_screen_text_md)}</div></div>` : ""}
    ${r.url ? `<a class="insta" href="${esc(r.url)}" target="_blank" rel="noopener"><span class="ic">↗</span>Open the original reel on Instagram${handle ? ` · @${esc(handle)}` : ""}</a>` : ""}
    <div class="actions">
      ${navigator.share ? `<button class="btn ghost" id="share">Share</button>` : ""}
      <button class="btn ghost" id="copy">Copy</button>
      <a class="btn ghost" href="/api/reels/${encodeURIComponent(r.id)}/markdown?download=1&pw=${encodeURIComponent(pw)}">Download</a>
      <button class="btn danger" id="del">Delete</button>
    </div>
    ${r.transcript ? `<details class="raw"><summary>Full transcript</summary><pre>${esc(r.transcript)}</pre></details>` : ""}
    ${r.caption ? `<details class="raw"><summary>Original caption</summary><pre>${esc(r.caption)}</pre></details>` : ""}`;

  $("moveTo").onchange = async (e) => {
    let folder = e.target.value;
    if (folder === "__new") {
      folder = prompt("New folder name");
      if (!folder || !folder.trim()) { e.target.value = r.folder; return; }
    }
    await api(`/api/reels/${encodeURIComponent(r.id)}`, { method: "PATCH", json: { folder } });
    toast(`Moved to ${folder.trim()}`);
    render();
  };
  const mdText = async () => (await api(`/api/reels/${encodeURIComponent(r.id)}/markdown`)).text();
  $("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(await mdText()); toast("Copied"); } catch { toast("Couldn't copy"); }
  };
  if ($("share")) $("share").onclick = async () => {
    try { await navigator.share({ title: r.title, text: await mdText() }); } catch {}
  };
  $("del").onclick = async () => {
    if (!confirm(`Delete "${r.title}"?`)) return;
    await api(`/api/reels/${encodeURIComponent(r.id)}`, { method: "DELETE" });
    toast("Deleted");
    go(`#/folder/${encodeURIComponent(r.folder)}`, true);
  };
}

async function profileView() {
  const [prof, lib] = await Promise.all([getJSON("/api/profile"), getJSON("/api/library")]);
  profile = prof;
  const h = prof.instagram;
  view.innerHTML = `
    ${topbar("", { back: "#/" })}
    <div class="profile">
      <div class="avatar big">${esc(initial())}</div>
      ${prof.name ? `<div class="name">${esc(prof.name)}</div>` : ""}
      ${h ? `<a class="handle" href="https://www.instagram.com/${encodeURIComponent(h)}/" target="_blank" rel="noopener">@${esc(h)}</a>`
          : `<button class="btn ghost" id="editBtn2">Add your Instagram</button>`}
      <div class="stats">${plural(lib.reels.length, "reel")} · ${plural(lib.folders.filter((f) => f.count).length, "folder")}
        · <a href="#" id="editBtn">Edit</a></div>
    </div>
    <form class="edit" id="editForm" hidden>
      <label for="pName">Name</label><input id="pName" type="text" value="${esc(prof.name)}" autocomplete="name">
      <label for="pHandle">Instagram username</label><input id="pHandle" type="text" value="${esc(h)}" placeholder="yourname" autocapitalize="off">
      <button class="btn primary">Save</button>
    </form>
    <div class="reels">${lib.reels.map(reelRow).join("") || `<p class="empty">No reels yet.</p>`}</div>`;
  const openEdit = (e) => { e?.preventDefault(); $("editForm").hidden = !$("editForm").hidden; };
  $("editBtn").onclick = openEdit;
  if ($("editBtn2")) $("editBtn2").onclick = openEdit;
  $("editForm").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/profile", { method: "PUT", json: { name: $("pName").value, instagram: $("pHandle").value } });
    toast("Saved"); render();
  };
}

// ---------------------------------------------------------------- router
function go(hash, replace = false) {
  if (replace) { history.replaceState(null, "", hash); render(); } else location.hash = hash;
}
async function render() {
  const [, kind, arg] = (location.hash || "#/").match(/^#\/?([^/]*)\/?(.*)$/) || [];
  window.scrollTo(0, 0);
  try {
    if (kind === "folder") await folderView(decodeURIComponent(arg));
    else if (kind === "reel") await reelView(decodeURIComponent(arg));
    else if (kind === "profile") await profileView();
    else await home();
  } catch (e) {
    view.innerHTML = `${topbar("Reel Notes", { back: kind ? "#/" : "" })}<p class="error">${esc(e.message)}</p>`;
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
  if (isErr) b.onclick = () => (b.hidden = true);
}

async function watch(id) {
  while (true) {
    let j;
    try {
      const r = await fetch(`/api/jobs/${id}`, { headers: { "x-app-password": pw } });
      if (r.status === 404) { ls.set("reelnotes_job", ""); banner("That reel was interrupted (the server restarted). Please add it again. Tap to hide.", true); return; }
      j = await r.json();
    } catch { await sleep(3000); continue; }   // offline for a moment: keep trying
    if (j.status === "running") { banner(`${j.stage}…`); await sleep(1500); continue; }
    ls.set("reelnotes_job", "");
    if (j.status === "done") {
      banner(null);
      toast(`Saved to ${j.folder}`);
      go(`#/reel/${encodeURIComponent(j.reel_id)}`);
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
  if (shared) {
    $("url").value = shared;
    $("form").requestSubmit();
    return;
  }
  const pending = ls.get("reelnotes_job");
  if (pending) watch(pending);
})();

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
