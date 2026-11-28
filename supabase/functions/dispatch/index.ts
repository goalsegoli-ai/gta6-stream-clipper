// dispatch — Supabase Edge Function.
//
// Purpose: whenever a new row is inserted into public.jobs (the website does
// that when a signed-in user pastes a link), start the GitHub Actions
// clipping workflow for that job.
//
// ── One-time setup ─────────────────────────────────────────────────────────
// 1. Deploy this function:
//      supabase functions deploy dispatch
//    (or paste it in Dashboard → Edge Functions → New function → "dispatch")
// 2. Set its secrets (Dashboard → Edge Functions → dispatch → Secrets, or
//    `supabase secrets set KEY=value`):
//      GITHUB_TOKEN   fine-grained PAT for the clipper repo with
//                     "Actions: Read and write" permission
//      GITHUB_OWNER   the GitHub user/org that owns the repo
//      GITHUB_REPO    the repo name, e.g. gta6-stream-clipper
//      GITHUB_REF     (optional) branch to run, default "main"
//      WEBHOOK_SECRET (optional) shared secret checked against the
//                     `x-webhook-secret` header sent by the webhook
// 3. Create the database webhook (Dashboard → Database → Webhooks →
//    Create a new hook):
//      Table: public.jobs   Events: INSERT   Type: Supabase Edge Function
//      Function: dispatch   (HTTP method POST)
//    If WEBHOOK_SECRET is set, add an HTTP header:
//      x-webhook-secret: <the same value>
// ───────────────────────────────────────────────────────────────────────────

interface JobRecord {
  id: string;
  url: string;
  topic?: string | null;
  clips_count?: number | null;
}

function env(name: string, fallback = ""): string {
  return Deno.env.get(name) ?? fallback;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return json({ error: "POST only" }, 405);

  const secret = env("WEBHOOK_SECRET");
  if (secret && req.headers.get("x-webhook-secret") !== secret) {
    return json({ error: "bad webhook secret" }, 401);
  }

  let payload: { type?: string; record?: JobRecord };
  try {
    payload = await req.json();
  } catch {
    return json({ error: "invalid JSON" }, 400);
  }

  const job = payload.record;
  if (!job || !job.id || !job.url) {
    return json({ error: "payload has no job record with id + url" }, 400);
  }

  const token = env("GITHUB_TOKEN");
  const owner = env("GITHUB_OWNER");
  const repo = env("GITHUB_REPO");
  if (!token || !owner || !repo) {
    return json({ error: "GITHUB_TOKEN / GITHUB_OWNER / GITHUB_REPO not set" }, 500);
  }

  const res = await fetch(
    `https://api.github.com/repos/${owner}/${repo}/actions/workflows/clip.yml/dispatches`,
    {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${token}`,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: env("GITHUB_REF", "main"),
        inputs: {
          url: job.url,
          topic: job.topic || "GTA 6",
          clips: "3",
          job_id: job.id,
        },
      }),
    },
  );

  if (!res.ok) {
    const detail = await res.text();
    return json({ error: "GitHub dispatch failed", status: res.status, detail }, 502);
  }

  // GitHub returns 204 No Content on a successful dispatch.
  return json({ ok: true, job_id: job.id });
});
