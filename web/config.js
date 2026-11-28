// ── Site configuration ──────────────────────────────────────────────────────
// Fill these in AFTER creating the Supabase project (see README → Setup).
// Supabase Dashboard → Project Settings → API:
//   - "Project URL"  → SUPABASE_URL
//   - "anon public"  → SUPABASE_ANON_KEY   (safe to expose: Row Level Security
//     in supabase/schema.sql is what actually protects the data)
window.APP_CONFIG = {
  SUPABASE_URL: "https://YOUR-PROJECT-REF.supabase.co", // ← REPLACE ME
  SUPABASE_ANON_KEY: "YOUR-ANON-PUBLIC-KEY",           // ← REPLACE ME
};
