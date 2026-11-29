"""yt-dlp wrappers. A stream is fetched as audio first; video only for the seconds that
become clips, so a 6-hour stream costs a few hundred MB instead of many GB."""

import shutil
import time
from pathlib import Path

from . import apifetch
from .common import Problem, read_json, run, say, write_json

META_KEYS = ("id", "title", "channel", "uploader", "duration", "view_count", "live_status",
             "is_live", "was_live", "webpage_url", "extractor_key", "timestamp",
             "release_timestamp", "upload_date")


def ytdlp_args(url, cookies=None):
    """Options every yt-dlp call for this URL needs."""
    args = ["--no-playlist", "--no-warnings"]
    youtube = "youtu" in url
    if youtube:
        # Cookie-free route (proven on the runners 2026-11-29): these embedded /
        # TV / VR clients answer from datacenter IPs where the default web
        # client hits the "sign in to confirm you're not a bot" wall. yt-dlp
        # tries them in order; their media URLs are bound to this machine, so
        # downloads work too — no cookies, no third-party API.
        args += ["--extractor-args",
                 "youtube:player_client=android_vr,tv_embedded,web_embedded,ios,mweb"]
    if youtube and not shutil.which("deno"):
        for runtime in ("node", "bun"):
            path = shutil.which(runtime)
            if path:
                args += ["--js-runtimes", f"{runtime}:{path}"]
                break
    if cookies:
        if cookies.endswith(".txt"):
            args += ["--cookies", cookies]
        else:
            args += ["--cookies-from-browser", cookies]
    return args


def friendly(exc, url):
    """Turn common yt-dlp failures into the fix the user needs."""
    text = str(exc)
    low = text.lower()
    if "confirm your age" in low or "sign in to confirm" in low or "age-restricted" in low:
        return Problem("YouTube needs a login for this video (age-restricted). Run again with "
                       "--cookies chrome (or the browser you are signed in with).")
    if "kick" in url and ("403" in text or "forbidden" in low):
        return Problem("Kick blocked the download. Run again with --cookies chrome.")
    if "subscriber" in low or "sub-only" in low or "only available to" in low:
        return Problem("This VOD is subscriber-only. Run again with --cookies <browser> from an "
                       "account that can watch it.")
    if "not a bot" in low:
        return Problem("YouTube is asking to confirm you're not a bot. Run again with "
                       "--cookies chrome, or wait a while.")
    return exc if isinstance(exc, Problem) else Problem(text)


def _meta_from_api(url, work):
    """Metadata via the API fallback (see apifetch) when yt-dlp is walled off."""
    say("yt-dlp is blocked; looking the video up through the API instead...", "step")
    data = apifetch.api_data(url, work)
    meta = {k: None for k in META_KEYS}
    meta.update({
        "id": data.get("videoId"),
        "title": data.get("title"),
        "channel": data.get("author"),
        "uploader": data.get("author"),
        "duration": data.get("lengthSeconds"),
        "view_count": data.get("viewCount"),
        "live_status": "is_live" if data.get("liveNow") else "not_live",
        "is_live": bool(data.get("liveNow")),
        "was_live": False,
        "webpage_url": url,
        "extractor_key": "Youtube",
        "timestamp": data.get("published"),
    })
    meta["name"] = meta.get("channel") or meta.get("uploader") or "creator"
    meta["_at"] = time.time()
    write_json(work / "meta.json", meta)
    return meta


def metadata(url, args, work, refresh=False):
    cached = work / "meta.json"
    meta = read_json(cached)
    stale = meta and meta.get("live_status") == "is_live" and time.time() - meta.get("_at", 0) > 300
    if meta and not refresh and not stale:
        return meta
    import json
    try:
        full = json.loads(run(["yt-dlp", "-J", *args, url], timeout=240))
    except Problem as exc:
        say(f"yt-dlp metadata error: {str(exc)[:500]}", "warn")
        if "youtu" in url:
            try:
                return _meta_from_api(url, work)
            except Problem as api_exc:
                say(f"API fallback failed: {str(api_exc)[:600]}", "warn")
        raise friendly(exc, url) from None
    meta = {k: full.get(k) for k in META_KEYS}
    meta["name"] = meta.get("channel") or meta.get("uploader") or "creator"
    meta["_at"] = time.time()
    write_json(cached, meta)
    return meta


def _finished(folder, stem):
    return [p for p in folder.glob(stem + ".*")
            if not p.name.endswith((".part", ".ytdl", ".json", ".tmp")) and ".part-" not in p.name]


def audio(url, args, work, live=False, section=None):
    """Audio track (only the requested --section if given, otherwise full stream)."""
    have = _finished(work, "audio")
    if have and not live and (not section or (work / 'audio_section.txt').exists() and (work / 'audio_section.txt').read_text() == section):
        say(f"reusing downloaded audio ({have[0].stat().st_size / 1e6:.0f} MB)", "good")
        return have[0]
    for old in work.glob("audio.*"):
        old.unlink(missing_ok=True)
    say("downloading the audio track (video comes later, only for the clips)...", "step")
    extra = ["--live-from-start"] if live and "youtu" in url else []
    if section and not live:
        sec = section.replace(" ", "").lstrip("*")
        extra += ["--download-sections", f"*{sec}", "--downloader-args", "ffmpeg_i:-rw_timeout 15000000 -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"]
    net_opts = [
        "--retries", "10",
        "--fragment-retries", "10",
        "--retry-sleep", "fragment:exp=1:10",
        "--abort-on-unavailable-fragments",
        "--downloader-args", "ffmpeg_i:-rw_timeout 15000000 -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    ]
    if section and not live and "youtu" in url:
        # YouTube: --download-sections goes through ffmpeg and can hang at 0 MB. Instead fetch
        # the whole audio with yt-dlp's own downloader (small), then cut the section locally.
        def _secs(t):
            v = 0.0
            for p in t.split(":"):
                v = v * 60 + float(p)
            return v
        try:
            if not _finished(work, "fullaudio"):
                for old in work.glob("fullaudio.*"):
                    old.unlink(missing_ok=True)
                run(["yt-dlp", *args, "--retries", "10", "--fragment-retries", "10",
                     "-f", "139/ba[abr<=64]/wa/ba/w/b", "-N", "8", "-o", str(work / "fullaudio.%(ext)s"), url],
                    timeout=4 * 3600)
            src = _finished(work, "fullaudio")
            if not src:
                raise Problem("the download finished but no audio file appeared")
            a, b = section.replace(" ", "").lstrip("*").split("-", 1)
            run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{_secs(a):.3f}", "-i", str(src[0]),
                 "-t", f"{_secs(b) - _secs(a):.3f}", "-vn", "-c:a", "aac", "-b:a", "96k",
                 str(work / "audio.m4a")], timeout=3600)
        except Problem as exc:
            raise friendly(exc, url) from None
        have = _finished(work, "audio")
        if not have:
            raise Problem("the download finished but no audio file appeared")
        say(f"audio ready ({have[0].stat().st_size / 1e6:.0f} MB)", "good")
        (work / 'audio_section.txt').write_text(section or '')
        return have[0]
    try:
        run(["yt-dlp", *args, *extra, *net_opts, "-f", "ba/w/b", "-N", "8",
             "-o", str(work / "audio.%(ext)s"), url], timeout=4 * 3600)
    except Problem as exc:
        say(f"yt-dlp audio error: {str(exc)[:500]}", "warn")
        if "youtu" in url and not live and not section:
            try:
                return _audio_from_api(url, work)
            except Problem as api_exc:
                say(f"API fallback failed: {str(api_exc)[:600]}", "warn")
        raise friendly(exc, url) from None
    have = _finished(work, "audio")
    if not have:
        raise Problem("the download finished but no audio file appeared")
    say(f"audio ready ({have[0].stat().st_size / 1e6:.0f} MB)", "good")
    (work / 'audio_section.txt').write_text(section or '')
    return have[0]


def _audio_from_api(url, work):
    """Full audio track via the API fallback when yt-dlp is walled off."""
    say("yt-dlp is blocked; fetching the audio through the API instead...", "step")
    last = None
    for refresh in (False, True):
        try:
            data = apifetch.api_data(url, work, refresh=refresh)
            fmt = apifetch.pick_audio(data)
            ext = "m4a" if "mp4" in str(fmt.get("type", "")) else "webm"
            dest = work / f"audio.{ext}"
            apifetch.download(fmt["url"], dest, timeout=4 * 3600)
            say(f"audio ready ({dest.stat().st_size / 1e6:.0f} MB)", "good")
            (work / 'audio_section.txt').write_text('')
            return dest
        except Problem as exc:
            last = exc
    raise last


def _slice_from_api(url, start, end, dest, max_height):
    """Cut [start, end] with ffmpeg straight from the API's media URLs."""
    say("yt-dlp is blocked; cutting this clip through the API instead...", "step")
    last = None
    for refresh in (False, True):
        try:
            data = apifetch.api_data(url, dest.parent, refresh=refresh)
            vurl = apifetch.pick_video(data, max_height)["url"]
            aurl = apifetch.pick_audio(data)["url"]
            run(["ffmpeg", "-y", "-v", "error", "-nostdin",
                 "-ss", f"{max(0, start):.2f}", "-i", vurl,
                 "-ss", f"{max(0, start):.2f}", "-i", aurl,
                 "-t", f"{max(0.1, end - start):.2f}",
                 "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
                 str(dest)], timeout=1800)
            if dest.exists() and dest.stat().st_size > 50_000:
                return dest
            raise Problem(f"no video came back for {start:.0f}-{end:.0f}s")
        except Problem as exc:
            last = exc
    raise last


def video_slice(url, args, start, end, dest: Path, max_height):
    """Only [start, end] seconds of the video, as an mp4."""
    if dest.exists() and dest.stat().st_size > 50_000:
        return dest
    for old in dest.parent.glob(dest.stem + ".*"):
        old.unlink(missing_ok=True)
    fmt = (f"bv*[height<={max_height}][vcodec^=avc1]+ba/bv*[height<={max_height}]+ba/"
           f"b[height<={max_height}]/bv*+ba/b")
    try:
        run(["yt-dlp", *args, "-f", fmt, "--merge-output-format", "mp4",
             "--download-sections", f"*{max(0, start):.2f}-{end:.2f}",
             "-o", str(dest.with_suffix(".%(ext)s")), url], timeout=1800)
    except Problem as exc:
        say(f"yt-dlp slice error: {str(exc)[:500]}", "warn")
        if "youtu" in url:
            try:
                return _slice_from_api(url, start, end, dest, max_height)
            except Problem as api_exc:
                say(f"API fallback failed: {str(api_exc)[:600]}", "warn")
        raise friendly(exc, url) from None
    got = _finished(dest.parent, dest.stem)
    if not got:
        raise Problem(f"no video came back for {start:.0f}-{end:.0f}s")
    if got[0] != dest:
        got[0].replace(dest)
    return dest
