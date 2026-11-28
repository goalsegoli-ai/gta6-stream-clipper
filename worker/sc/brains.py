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

API_MODELS = ("gemini-3-flash-preview", "gemini-flash-lite-latest", "gemini-3.8-flash",
              "gemini-3.5-flash", "gemini-flash-latest", "gemma-4-31b-it")

_api_model_ok = None


def _ask_api(prompt, model=None):
    """Send one prompt to the Gemini REST API (standard library only) and return the reply text.

    Without an explicit model, try the known models in order and use the first
    one this API key can actually work with: a model that is not found (404) or
    whose quota is used up (429) is skipped for the next one, and the model
    that worked is remembered for the rest of the run.
    """
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise Problem("GEMINI_API_KEY is not set: --brain api needs a Gemini API key. "
                      "Get a free key from Google AI Studio (aistudio.google.com) and set it, "
                      "e.g. export GEMINI_API_KEY=... (on GitHub Actions: add it as a "
                      "repository secret named GEMINI_API_KEY).")
    chosen = model or os.environ.get("GEMINI_MODEL")
    if chosen:
        return _ask_api_model(prompt, key, chosen)
    global _api_model_ok
    order = list(API_MODELS)
        if _api_model_ok in order:
                    order.remove(_api_model_ok)
                    order.insert(0, _api_model_ok)
            last = None
    for candidate in order:
        try:
            reply = _ask_api_model(prompt, key, candidate)
        except Problem as exc:
            if "MODEL 404" not in str(exc) and "QUOTA 429" not in str(exc) and "BUSY 503" not in str(exc):
                raise
            if candidate == _api_model_ok:
                                _api_model_ok = None
                last = exc
            continue
        _api_model_ok = candidate
        return reply
    raise last


def _ask_api_model(prompt, key, model):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Content-Type": "application/json",
        "X-goog-api-key": key,
    })
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        if exc.code == 404:
            raise Problem(f"[MODEL 404] model '{model}' was not found. Set GEMINI_MODEL to an "
                          f"available model (default: gemini-2.5-flash). ({detail[:400]}") from None
        if exc.code == 429:
            raise Problem(f"[QUOTA 429] the Gemini API is out of quota for model '{model}'. "
                          f"Wait a bit or set GEMINI_MODEL to another model. ({detail[:400]}") from None
        if exc.code == 503:
            raise Problem(f"[BUSY 503] the Gemini API is busy for model '{model}'. ({detail[:400]}") from None
        raise Problem(f"Gemini API failed ({exc.code}): {detail[:400]}") from None
    except urllib.error.URLError as exc:
        raise Problem(f"could not reach the Gemini API: {exc}") from None
    if not data.get("candidates"):
        raise Problem(f"the Gemini API returned nothing for model '{model}'")
    parts = []
    for part in data["candidates"][0].get("content", {}).get("parts", []):
        if part.get("text"):
            parts.append(part["text"])
    return "\n".join(parts)


def ask(brain, prompt, model=None, scratch=None):
    """Ask one prompt. CLI backends run with the prompt on stdin; api calls the REST API."""
    backend = brain
    if backend == "api":
        return _ask_api(prompt, model)
    if backend == "opencode":
        fd, path = tempfile.mkstemp(prefix="sc-prompt-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(prompt)
        try:
            out = subprocess.run(["opencode", "run", f"read {path} and reply with just the answer"],
                                 capture_output=True, text=True, timeout=600)
        finally:
            Path(path).unlink(missing_ok=True)
        if out.returncode:
            raise Problem(f"OpenCode failed: {out.stderr[:500]}")
        return out.stdout.strip()
    if backend in ("claude", "codex", "gemini"):
        try:
            if backend == "claude":
                cmd = ["claude", "-p", "--output-format", "text"]
            elif backend == "codex":
                cmd = ["codex", "exec", "-"]
            else:
                cmd = ["gemini", "-p", prompt]
            out = subprocess.run(cmd, input=None if backend == "gemini" else prompt,
                                 capture_output=True, text=True, timeout=600)
        except FileNotFoundError:
            raise Problem(f"{backend} is not installed; pick another --brain") from None
        if out.returncode:
            detail = (out.stderr or out.stdout)[:500]
            if "login" in detail.lower() or "signed" in detail.lower():
                raise SignedOut(f"the {backend} CLI is not signed in. Sign in to {backend}, "
                                "or use --brain api.")
            raise Problem(f"{backend} failed: {detail}")
        return out.stdout.strip()
    raise Problem(f"unknown brain: {backend}")


class SignedOut(Problem):
    """Raised when a CLI is not signed in (a user can fix it) rather than any other error."""


class NeedAgent(Exception):
    """Prompt files to answer: (.prompt, .answer) pairs. main() prints them and exits 3."""

    def __init__(self, waiting):
        super().__init__("agent answers needed")
        self.waiting = waiting


def _strip_code_fence(text):
    """Remove a single markdown code fence (``` or ```json) around the answer."""
    text = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.S)
    if match:
        return match.group(1)
    return text


def _json_answer(text, prompt, tag):
    """Parse a JSON array out of an AI reply."""
    text = _strip_code_fence(text)
    try:
        answer = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\[[^\]]*\])", text, flags=re.S)
        if not match:
            raise Problem(f"{tag} could not be read as JSON: {text[:200]}") from None
        try:
            answer = json.loads(match.group(1))
        except json.JSONDecodeError:
            raise Problem(f"{tag} could not be read as JSON: {text[:200]}") from None
    if not isinstance(answer, list):
        raise Problem(f"{tag} was not a JSON array: {text[:200]}")
    return answer


def _clip_times(text, prompt, tag):
    """Parse [start, end] seconds out of an AI reply."""
    try:
        numbers = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)][:2]
        if len(numbers) != 2 or numbers[1] <= numbers[0]:
            raise ValueError
        return numbers[0], numbers[1]
    except ValueError:
        raise Problem(f"{tag} did not give a start and end time: {text[:200]}") from None


def ask_json(prompt, backend="api", model=None, tag="reply"):
    """Ask for a JSON array; CLI backends are asked again with a plain 'JSON only' reply."""
    try:
        text = ask(prompt, backend, model)
    except SignedOut as exc:
        raise Problem(str(exc)) from None
    return _json_answer(text, prompt, tag)


def choose(name):
    """Which backend to use for --brain: 'auto' picks a signed-in CLI, else the REST API."""
    if name == "api":
        return "api"
    if name != "auto":
        return name
    for hint, envs in HOST_HINTS.items():
        if any(os.environ.get(v) for v in envs):
            return hint
    for hint in ORDER:
        if shutil.which(hint):
            return hint
    return "api"
