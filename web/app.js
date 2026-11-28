// GTA 6 Stream Clipper — front-end logic.
// Auth + job storage: Supabase (Google OAuth + Postgres `jobs` table).
// Processing happens in GitHub Actions; a Supabase Edge Function dispatches
// the workflow whenever a new job row is inserted (see supabase/).

"use strict";

const cfg = window.APP_CONFIG || {};
const configured =
  cfg.SUPABASE_URL && !cfg.SUPABASE_URL.includes("YOUR-PROJECT-REF") &&
  cfg.SUPABASE_ANON_KEY && cfg.SUPABASE_ANON_KEY !== "YOUR-ANON-PUBLIC-KEY";

const $ = (id) => document.getElementById(id);
const els = {
  setupWarning: $("setup-warning"),
  loginCard: $("login-card"),
  loginBtn: $("login-btn"),
  loginMsg: $("login-msg"),
  app: $("app"),
  avatar: $("user-avatar"),
  email: $("user-email"),
  logoutBtn: $("logout-btn"),
  form: $("job-form"),
  url: $("url"),
  topic: $("topic"),
  formMsg: $("form-msg"),
  jobsList: $("jobs-list"),
};

if (!configured) {
  els.setupWarning.classList.remove("hidden");
  els.loginBtn.disabled = true;
}

const sb = configured
  ? window.supabase.createClient(cfg.SUPABASE_URL, cfg.SUPABASE_ANON_KEY)
  : null;

let currentUser = null;
let refreshTimer = null;

// ── helpers ────────────────────────────────────────────────────────────────

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function clipLinks(clips) {
  // clips is a JSON array: either ["https://…", …] or [{url, name}, …]
  if (!Array.isArray(clips) || clips.length === 0) return "";
  const items = clips.map((c, i) => {
    const url = typeof c === "string" ? c : c && c.url;
    if (!url) return "";
    const name = (c && c.name) || `Clip ${i + 1}`;
    return `<li><a href="${esc(url)}" target="_blank" rel="noopener">${esc(name)} — download</a></li>`;
  }).join("");
  return items ? `<ul>${items}</ul>` : "";
}

function renderJobs(jobs) {
  if (!jobs || jobs.length === 0) {
    els.jobsList.innerHTML = '<p class="msg">No jobs yet — paste a link above.</p>';
    return;
  }
  els.jobsList.innerHTML = jobs.map((j) => {
    const when = new Date(j.created_at).toLocaleString();
    const err = j.status === "error" && j.error
      ? `<p class="err-text">${esc(j.error)}</p>` : "";
    return `
      <div class="job">
        <span class="badge ${esc(j.status)}">${esc(j.status)}</span>
        <span class="meta"> ${esc(when)} · ${esc(j.topic || "GTA 6")}</span>
        <div class="url">${esc(j.url)}</div>
        ${j.status === "done" ? clipLinks(j.clips) : ""}
        ${err}
      </div>`;
  }).join("");
}

// ── data ───────────────────────────────────────────────────────────────────

async function loadJobs() {
  if (!sb || !currentUser) return;
  const { data, error } = await sb
    .from("jobs")
    .select("*")
    .eq("user_id", currentUser.id)
    .order("created_at", { ascending: false })
    .limit(50);
  if (error) {
    els.jobsList.innerHTML = `<p class="msg error">Could not load jobs: ${esc(error.message)}</p>`;
    return;
  }
  renderJobs(data);
}

async function submitJob(ev) {
  ev.preventDefault();
  els.formMsg.textContent = "";
  els.formMsg.classList.remove("error");
  const url = els.url.value.trim();
  const topic = els.topic.value.trim() || "GTA 6";
  if (!url) return;

  // Fair use: one running job at a time per user.
  const { data: active, error: checkErr } = await sb
    .from("jobs")
    .select("id, status")
    .eq("user_id", currentUser.id)
    .in("status", ["queued", "processing"])
    .limit(1);
  if (checkErr) {
    els.formMsg.textContent = "Something went wrong — please try again.";
    els.formMsg.classList.add("error");
    return;
  }
  if (active && active.length > 0) {
    els.formMsg.textContent =
      "You already have a job running. Wait for it to finish, then submit the next link.";
    return;
  }

  const { error } = await sb.from("jobs").insert({
    user_id: currentUser.id,
    url,
    topic,
    status: "queued",
  });
  if (error) {
    els.formMsg.textContent = `Could not submit: ${error.message}`;
    els.formMsg.classList.add("error");
    return;
  }
  els.url.value = "";
  els.formMsg.textContent = "Job queued — your clips are being made. This page refreshes itself.";
  loadJobs();
}

// ── auth / session ─────────────────────────────────────────────────────────

function showApp(user) {
  currentUser = user;
  els.loginCard.classList.add("hidden");
  els.app.classList.remove("hidden");
  els.email.textContent = user.email || "";
  const avatar = user.user_metadata && user.user_metadata.avatar_url;
  if (avatar) els.avatar.src = avatar; else els.avatar.removeAttribute("src");
  loadJobs();
  if (refreshTimer) clearInterval(refreshTimer);
  refreshTimer = setInterval(loadJobs, 15000); // auto-refresh every 15s
}

function showLogin() {
  currentUser = null;
  els.app.classList.add("hidden");
  els.loginCard.classList.remove("hidden");
  if (refreshTimer) { clearInterval(refreshTimer); refreshTimer = null; }
}

if (sb) {
  els.loginBtn.addEventListener("click", async () => {
    els.loginMsg.textContent = "";
    const { error } = await sb.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin + window.location.pathname },
    });
    if (error) els.loginMsg.textContent = error.message;
  });

  els.logoutBtn.addEventListener("click", async () => {
    await sb.auth.signOut();
  });

  els.form.addEventListener("submit", submitJob);

  sb.auth.onAuthStateChange((_event, session) => {
    if (session && session.user) showApp(session.user); else showLogin();
  });

  sb.auth.getSession().then(({ data }) => {
    if (data.session && data.session.user) showApp(data.session.user);
    else showLogin();
  });
}
