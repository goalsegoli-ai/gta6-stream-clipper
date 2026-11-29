"""Fallback fetcher for YouTube videos yt-dlp cannot reach from this machine.

GitHub's datacenter IPs get YouTube's "sign in to confirm you're not a bot" wall
even with cookies, and cookie sessions die quickly there. A public Invidious
instance's API talks to YouTube itself and hands back direct media URLs that
download fine from anywhere. No login, no cookies.
"""

import json
import os
import re
import shutil
import urllib.request
from pathlib import Path

from .common import Problem, read_json, run, say, write_json

INSTANCES = ("yt.chocolatemoo53.com",)

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/|/embed/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None


def _get_json(url, timeout=60):
    """GET JSON via curl: the instance refuses Python-urllib fingerprints from
    datacenter IPs but answers a browser-headed curl from the same machine."""
    if shutil.which("curl"):
        out = run(["curl", "-s", "--fail", "-m", str(timeout),
                   "-H", f"User-Agent: {_UA}", "-H", "Accept: application/json",
                   url], timeout=timeout + 15)
        return json.loads(out)
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as fh:
        return json.loads(fh.read().decode("utf-8"))


def api_data(url, work: Path, refresh=False):
    """The instance's JSON for this video, cached as api.json in the work dir."""
    vid = video_id(url)
    if not vid:
        raise Problem("apifetch: not a YouTube video URL")
    cached = work / "api.json"
    if not refresh:
        data = read_json(cached)
        if data and data.get("videoId") == vid:
            return data
    last = None
    for host in INSTANCES:
        try:
            data = _get_json(f"https://{host}/api/v1/videos/{vid}")
            if data.get("videoId") == vid and (data.get("adaptiveFormats") or data.get("formatStreams")):
                write_json(cached, data)
                return data
            last = Problem(f"{host} returned no formats")
        except Exception as exc:  # noqa: BLE001 - try the next instance
            last = exc
    raise Problem(f"apifetch: no instance could fetch this video ({last})")


def _bitrate(fmt):
    try:
        return int(fmt.get("bitrate") or 0)
    except (TypeError, ValueError):
        return 0


def _height(fmt):
    m = re.match(r"(\d+)p", str(fmt.get("qualityLabel") or ""))
    return int(m.group(1)) if m else 0


def pick_audio(data):
    """Best audio format dict (mp4a preferred, it drops into every pipeline)."""
    fmts = [f for f in data.get("adaptiveFormats") or [] if str(f.get("type", "")).startswith("audio")]
    if not fmts:
        raise Problem("apifetch: no audio formats")
    mp4 = [f for f in fmts if "audio/mp4" in str(f.get("type", ""))]
    return max(mp4 or fmts, key=_bitrate)


def pick_video(data, max_height):
    """Best video format dict at or under max_height (avc1 mp4 preferred)."""
    fmts = [f for f in data.get("adaptiveFormats") or []
            if str(f.get("type", "")).startswith("video") and 0 < _height(f) <= max_height]
    if not fmts:
        fmts = [f for f in data.get("adaptiveFormats") or [] if str(f.get("type", "")).startswith("video")]
    if not fmts:
        raise Problem("apifetch: no video formats")
    avc = [f for f in fmts if "avc1" in str(f.get("type", ""))]
    return max(avc or fmts, key=_bitrate)


def _remote_size(media_url):
    """Total byte size from a 1-byte range request's Content-Range, or None."""
    try:
        headers = run(["curl", "-sL", "-m", "60", "-r", "0-0",
                       "-o", os.devnull, "-D", "-", media_url], timeout=90)
    except Problem:
        return None
    m = re.search(r"[Cc]ontent-[Rr]ange:\s*bytes\s+0-0/(\d+)", headers)
    return int(m.group(1)) if m else None


def _download_ranged(media_url, dest: Path, timeout):
    """Fetch in ranged chunks — YouTube's media hosts serve ranged requests
    at full speed but refuse or throttle a plain full-file GET."""
    size = _remote_size(media_url)
    if not size:
        raise Problem("no Content-Range from the size probe")
    chunk = 8 * 1024 * 1024
    part = dest.with_name(dest.name + ".part")
    pos = 0
    with open(dest, "wb") as out:
        while pos < size:
            end = min(size - 1, pos + chunk - 1)
            run(["curl", "-sL", "--fail", "--retry", "3", "--retry-delay", "5",
                 "-r", f"{pos}-{end}", "-o", str(part), media_url],
                timeout=timeout)
            out.write(part.read_bytes())
            pos = end + 1
    part.unlink(missing_ok=True)
    if dest.stat().st_size != size:
        raise Problem("the download came back incomplete")


def download(media_url, dest: Path, timeout=3600):
    """Fetch a media URL, trying each transport in turn: ffmpeg stream copy
    (it range-requests internally and is proven against these hosts), then
    ranged-chunk curl, then a plain curl GET. Every failure reason is kept
    and reported, so a dead end is diagnosable from the log."""
    errors = []
    try:
        run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-i", media_url,
             "-vn", "-c:a", "copy", str(dest)], timeout=timeout)
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        errors.append("ffmpeg produced no file")
    except Problem as exc:
        errors.append(f"ffmpeg: {str(exc)[:250]}")
    try:
        _download_ranged(media_url, dest, timeout)
        return dest
    except Problem as exc:
        errors.append(f"ranged: {str(exc)[:250]}")
    try:
        run(["curl", "-sL", "--fail", "--retry", "3", "--retry-delay", "5",
             "-o", str(dest), media_url], timeout=timeout)
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        errors.append("plain curl produced no file")
    except Problem as exc:
        errors.append(f"plain: {str(exc)[:250]}")
    raise Problem("apifetch download failed — " + " || ".join(errors))
