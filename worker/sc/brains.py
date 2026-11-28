"""Who reads the transcript and picks the moments. Each backend is a coding-agent CLI the
user is already signed in to, so it runs on their own subscription (no API keys):

  claude    Claude Code       claude -p                       (prompt on stdin)
  codex     OpenAI Codex CLI  codex exec -                    (prompt on stdin)
  gemini    Gemini CLI        gemini -p "..."                 (prompt on stdin)
  opencode  OpenCode          opencode run "read <file> ..."  (prompt in a file)
  api       Gemini REST API   generativelanguage.googleapis.com (needs the
            GEMINI_API_KEY env var; used on servers / GitHub Actions where no
            AI CLI is signed in)
  agent     no CLI call: prompts are written to files and the agent running this
            skill answers them itself, then runs the same command again.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from .common import Problem

ORDER = ("claude", "codex", "gemini", "opencode")

# Environment variables these tools set for the commands they run, used to prefer the
# CLI of whichever agent launched us.
HOST_HINTS = {
    "claude": ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"),
    "codex": ("CODEX_SANDBOX", "CODEX_MANAGED_BY_NPM", "CODEX_HOME"),
    "gemini": ("GEMINI_CLI",),
    "opencode": ("OPENCODE", "OPENCODE_BIN_PATH"),
}

TIMEOUT = 300


class NeedAgent(Exception):
    """Agent mode: some prompt files still need an answer file."""

    def __init__(self, waiting):
        super().__init__(f"{len(waiting)} part(s) waiting for answers")
        self.waiting = waiting


class SignedOut(Problem):
    """The brain CLI is installed but not logged in: stop instead of retrying every part."""


def choose(wanted="auto"):
    if wanted and wanted != "auto":
        if wanted == "api":
            if not os.environ.get("GEMINI_API_KEY"):
                raise Problem("--brain api needs the GEMINI_API_KEY environment variable. "
                              "Get a free key from Google AI Studio (aistudio.google.com) "
                              "and set it, e.g. export GEMINI_API_KEY=... (on GitHub Actions: "
                              "add it as a repository secret named GEMINI_API_KEY).")
            return "api"
        if wanted != "agent" and not shutil.which(wanted):
            raise Problem(f"--brain {wanted}: the '{wanted}' command is not installed or not on "
                          f"PATH. Use --brain agent to let the current agent pick the moments.")
        return wanted
    for name, hints in HOST_HINTS.items():
        if any(os.environ.get(h) for h in hints) and shutil.which(name):
            return name
    for name in ORDER:
        if shutil.which(name):
            return name
    if os.environ.get("GEMINI_API_KEY"):
        return "api"
    return "agent"


def _child_env():
    env = dict(os.environ)
    # A nested `claude -p` refuses to start if it thinks it's inside another session.
    for key in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(key, None)
    env["NO_COLOR"] = "1"
    return env


def _call(cmd, stdin_text=None, cwd=None):
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        proc = subprocess.run([exe, *cmd[1:]], input=stdin_text, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=TIMEOUT,
                              env=_child_env(), cwd=cwd)
    except subprocess.TimeoutExpired as exc:
        raise Problem(f"{cmd[0]} failed: [BUSY timeout] no answer within {TIMEOUT // 60} min") from exc
    if proc.returncode != 0:
        blob = (proc.stderr or "") + "\n" + (proc.stdout or "")
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        text = " | ".join(detail[-4:])[:400]
        low = text.lower()
        # the real status line is usually NOT in the last 4 lines (those are stack frames), so tag it
        for pat, label in ((r"no longer available|NOT_FOUND|ModelNotFound|\b404\b", "MODEL 404"),
                           (r"RESOURCE_EXHAUSTED|exhausted your|quota|\b429\b", "QUOTA 429"),
                           (r"UNAVAILABLE|high demand|\b503\b", "BUSY 503")):
            if re.search(pat, blob, re.I):
                text = f"[{label}] " + text
                break
        if any(k in low for k in ("authenticate", "login", "log in", "oauth", "unauthorized",
                                  "api key", "credentials", "not logged")):
            raise SignedOut(f"the {cmd[0]} CLI is not signed in ({text[:160]}). Sign in once by "
                            f"running `{cmd[0]}` in a terminal (Claude Code: /login), or use "
                            f"--brain agent to let the current agent pick the moments.")
        raise Problem(f"{cmd[0]} failed: " + text)
    return proc.stdout


def _ask_api(prompt, model=None):
    """Send one prompt to the Gemini REST API (standard library only) and return the reply text."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise Problem("GEMINI_API_KEY is not set: --brain api needs a Gemini API key. "
                      "Get a free key from Google AI Studio (aistudio.google.com) and set it, "
                      "e.g. export GEMINI_API_KEY=... (on GitHub Actions: add it as a "
                      "repository secret named GEMINI_API_KEY).")
    model = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Content-Type": "application/json",
        "x-goog-api-key": key,
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            detail = ""
        text = " ".join(detail.split())[:400]
        if exc.code == 429 or re.search(r"RESOURCE_EXHAUSTED|quota", detail, re.I):
            raise Problem(f"gemini api failed: [QUOTA 429] the Gemini API quota is exhausted "
                          f"for model '{model}'. Wait and retry, or check the key's quota in "
                          f"Google AI Studio. ({text})") from exc
        if exc.code == 404 or re.search(r"NOT_FOUND|not found", detail, re.I):
            raise Problem(f"gemini api failed: [MODEL 404] model '{model}' was not found. "
                          f"Set GEMINI_MODEL to an available model (default: gemini-2.5-flash). "
                          f"({text})") from exc
        if exc.code in (400, 401, 403) and re.search(
                r"API_KEY_INVALID|api key|PERMISSION_DENIED|unauthenticated", detail, re.I):
            raise Problem(f"gemini api failed: the GEMINI_API_KEY was rejected "
                          f"(HTTP {exc.code}). Check the key in Google AI Studio. "
                          f"({text})") from exc
        if exc.code == 503 or re.search(r"UNAVAILABLE|high demand", detail, re.I):
            raise Problem(f"gemini api failed: [BUSY 503] the Gemini API is busy for model "
                          f"'{model}'. Try again in a bit. ({text})") from exc
        raise Problem(f"gemini api failed: HTTP {exc.code} for model '{model}'. ({text})") from exc
    except urllib.error.URLError as exc:
        raise Problem(f"gemini api failed: could not reach generativelanguage.googleapis.com "
                      f"({exc.reason}). Check the network connection.") from exc
    parts = []
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            if part.get("text"):
                parts.append(part["text"])
    if not parts:
        raise Problem(f"gemini api failed: empty reply from model '{model}' "
                      f"(prompt may have been blocked: {str(data.get('promptFeedback'))[:200]})")
    return "\n".join(parts)


def ask(brain, prompt, model=None, scratch: Path = None):
    """Send one prompt, return the raw text reply."""
    scratch = scratch or Path(tempfile.gettempdir())
    if brain == "api":
        return _ask_api(prompt, model)
    if brain == "claude":
        return _call(["claude", "-p", *(["--model", model] if model else [])], prompt)
    if brain == "codex":
        out = scratch / f"codex_reply_{os.getpid()}_{id(prompt)}.txt"
        _call(["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only",
               "--color", "never", "--output-last-message", str(out),
               *(["-m", model] if model else []), "-"], prompt, cwd=str(scratch))
        try:
            return out.read_text(encoding="utf-8")
        finally:
            out.unlink(missing_ok=True)
    if brain == "gemini":
        return _call(["gemini", *(["-m", model] if model else []), "-p",
                      "Follow the instructions in the text above and reply with only the JSON array"],
                     prompt, cwd=str(scratch))
    if brain == "opencode":
        task = scratch / f"opencode_task_{os.getpid()}_{id(prompt)}.txt"
        task.write_text(prompt, encoding="utf-8")
        try:
            return _call(["opencode", "run", *(["-m", model] if model else []),
                          f"Read the file {task} and do exactly what it asks. "
                          f"Reply with only the JSON array it asks for"], cwd=str(scratch))
        finally:
            task.unlink(missing_ok=True)
    raise Problem(f"unknown brain '{brain}'")
