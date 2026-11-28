# GTA 6 Stream Clipper

Paste a stream/video link, get ready-to-post vertical clips back.

You sign in with Google, paste a long stream or video (YouTube, Twitch,
Kick, …), and a few minutes later your clips are ready to download. Behind
the scenes the video is transcribed with Whisper, Gemini picks the best
moments, and the clips are cut vertical (9:16) with captions, a facecam-aware
layout and a title card — the format that works on TikTok, Reels and Shorts.

At launch the tool is **free, unlimited and fast for everyone** while traffic
builds; paid plans may come later. Everything runs on free tiers — see the
honest limits at the bottom.

## How it works

```
Cloudflare Pages website (web/)          Google sign-in required
        │  user pastes a link → new row in Supabase `jobs`
        ▼
Supabase (login + job status database)
        │  database webhook → Edge Function (supabase/functions/dispatch)
        ▼
GitHub Actions worker (.github/workflows/clip.yml)
        │  downloads the video, Whisper transcription,
        │  Gemini picks the moments (--brain api), ffmpeg cuts the clips
        ▼
Cloudflare R2 (clip storage)  →  job marked done in Supabase
        ▼
Website shows the finished clips in "My clips" → user downloads
```

- **Website** — static site in `web/`, hosted on Cloudflare Pages. Sign-in is
  Google-only (via Supabase Auth), so every job belongs to a real account.
  Fair use: one running job at a time per account.
- **Supabase** — Postgres `jobs` table (schema in `supabase/schema.sql`) with
  Row Level Security: users can only see and create their own jobs. The
  worker updates job rows with the service-role key.
- **Worker** — `worker/` is the clipping engine, run by GitHub Actions, so
  there is no server to pay for. On a server there is no signed-in AI CLI, so
  it uses the `--brain api` backend, which talks to the Gemini REST API
  directly with a free API key.
- **R2** — finished clips are uploaded to a Cloudflare R2 bucket and linked
  from the job row; the website renders the download links. Clips are also
  kept as a workflow artifact as a backup.

## One-time setup (in this order)

### 1. Supabase project (login + database)

1. Create a free project at [supabase.com](https://supabase.com).
2. **SQL Editor** → paste and run `supabase/schema.sql`.
3. **Authentication → Providers → Google** → enable it. This needs a free
   Google Cloud OAuth client (Google Cloud Console → APIs & Services →
   Credentials → OAuth client ID, type *Web application*) with the
   authorised redirect URL set to
   `https://<your-project-ref>.supabase.co/auth/v1/callback`.
   Put that client's ID/secret into the Supabase Google provider settings.
4. **Authentication → URL Configuration** → set *Site URL* to your
   Cloudflare Pages URL (step 4 below), once it exists.
5. Note from **Project Settings → API**: the *Project URL*, the *anon
   public* key, and the *service_role* key.

### 2. GitHub repo + secrets

Push this repo to GitHub (public — public repos get free Actions minutes),
then **Settings → Secrets and variables → Actions → New repository secret**
for each of:

| Secret | Where it comes from |
|---|---|
| `GEMINI_API_KEY` | Free key from [Google AI Studio](https://aistudio.google.com) (no card needed) |
| `SUPABASE_URL` | Supabase → Project Settings → API → Project URL |
| `SUPABASE_SERVICE_KEY` | Supabase → Project Settings → API → service_role key (keep private!) |
| `R2_ACCOUNT_ID` | Cloudflare dashboard → R2 → your account ID |
| `R2_ACCESS_KEY_ID` | Cloudflare → R2 → Manage R2 API Tokens → create token |
| `R2_SECRET_ACCESS_KEY` | Shown once with the token above |
| `R2_BUCKET` | The R2 bucket name you create in step 3 |
| `R2_PUBLIC_BASE` | Public base URL of the bucket, e.g. `https://pub-xxxx.r2.dev` or your custom domain |

Optional: a `GEMINI_MODEL` secret/variable overrides the default model
(`gemini-2.5-flash`).

### 3. Cloudflare R2 (clip storage)

1. Cloudflare dashboard → **R2** → create a bucket (e.g. `gta6-clips`).
2. Make the bucket publicly readable (R2 → bucket → Settings → Public
   access via `r2.dev` subdomain, or attach a custom domain) — the URL you
   get is `R2_PUBLIC_BASE` above.
3. Create the API token used by the GitHub secrets above.

### 4. Cloudflare Pages (website)

1. Cloudflare dashboard → **Workers & Pages → Create → Pages → Connect to
   Git** → pick this repo.
2. Build settings: **no build command**, output directory **`web`**.
3. Put your Supabase values into `web/config.js` (`SUPABASE_URL`,
   `SUPABASE_ANON_KEY`) and commit — the anon key is safe to expose because
   Row Level Security protects the data.
4. Copy the Pages URL into Supabase *Site URL* (step 1.4).

### 5. Supabase dispatch function (jobs → GitHub)

1. Deploy `supabase/functions/dispatch/index.ts` as an Edge Function named
   `dispatch` (CLI: `supabase functions deploy dispatch`, or paste it in the
   dashboard).
2. Set its secrets: `GITHUB_TOKEN` (a fine-grained GitHub PAT for this repo
   with **Actions: Read and write**), `GITHUB_OWNER`, `GITHUB_REPO`
   (optionally `GITHUB_REF`, `WEBHOOK_SECRET`).
3. Create the database webhook: **Database → Webhooks** → INSERT on
   `public.jobs` → Edge Function `dispatch`. The full steps are in the
   header comment of the function file.

## Run a job manually (no website needed)

1. Open the **Actions** tab → **clip** workflow → **Run workflow**.
2. Fill in `url` (required), `topic` (default `GTA 6`), `clips` (default
   `3`); leave `job_id` empty.
3. Download the **`clips`** artifact from the run page when it finishes.

## Run it locally

```bash
python3 worker/streamclips.py setup    # one-time: venv, packages, Whisper models
python3 worker/streamclips.py doctor   # check the install
export GEMINI_API_KEY=...              # free key from Google AI Studio
python3 worker/streamclips.py clip "https://…" --topic "GTA 6" --brain api
```

Without `GEMINI_API_KEY`, `--brain auto` falls back to a locally installed
AI CLI (Claude Code, Codex, Gemini CLI, OpenCode) if one is signed in.

Output goes to `~/StreamClips` by default, or to the folder named by the
`STREAMCLIPS_HOME` environment variable (the workflow sets it to `out/`).

## Free-tier limits (honest notes)

Everything runs on free tiers, so these ceilings exist:

- **GitHub Actions** — free for public repos on standard runners; each job
  here is capped at 350 minutes, and long streams take real time to process.
  Jobs queue if many users submit at once.
- **Gemini API free tier** — daily/minute quotas apply; this is the first
  ceiling heavy traffic will hit. An exhausted quota fails the job with a
  clear `QUOTA 429` message; it can simply be re-run later.
- **Supabase free tier** — 500 MB database and 50,000 monthly active auth
  users; far more than launch traffic needs.
- **Cloudflare Pages** — free with unlimited bandwidth for static sites.
- **Cloudflare R2 free tier** — 10 GB storage; old clips should be deleted
  periodically (a lifecycle rule on the bucket is a good idea) so the free
  tier lasts. Workflow artifacts are also kept by GitHub for 90 days by
  default.
- **Speed** — free users get the same fast processing as everyone at launch;
  the only throttle is one running job per account (fair use).

## Layout

```
web/                        the website (Cloudflare Pages, no build step)
  index.html  app.js  config.js  style.css
supabase/
  schema.sql                jobs table + Row Level Security
  functions/dispatch/       Edge Function: new job → GitHub Actions dispatch
worker/
  streamclips.py            entry point (setup / doctor / find / clip)
  setup_env.py              one-time environment setup
  sc/                       the clipping engine (download, transcribe, pick, produce)
.github/workflows/
  clip.yml                  the GitHub Actions worker described above
watchlist.txt               creators checked by the `find` command
```
