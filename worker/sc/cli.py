"""Command line: find / clip / doctor."""

import argparse
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

from . import brains, discover, pipeline, settings
from .common import DATA, MODELS, Problem, keywords_for, need, say

AGENT_EXIT = 3


def _common(p):
    p.add_argument("--topic", help='what the clips are about, e.g. "GTA 6", "Valorant", "chess"')
    p.add_argument("--keywords", help="comma-separated words a title must contain (default: the topic)")
    p.add_argument("--cookies",
                   help="use this browser's login, or a cookies.txt file (age-restricted YouTube, Kick, sub-only VODs)")


def parser():
    p = argparse.ArgumentParser(prog="streamclips", description="Long streams in, vertical clips out.")
    sub = p.add_subparsers(dest="command", required=True)
    f = sub.add_parser("find", help="list the biggest recent streams for a topic")
    _common(f)
    f.add_argument("--count", type=int, default=8)
    f.add_argument("--when", choices=["hour", "today", "week", "month"])
    f.add_argument("--search", help="exact YouTube search words (default: '<topic> stream')")
    c = sub.add_parser("clip", help="make clips from streams")
    _common(c)
    c.add_argument("urls", nargs="*", help="stream / video links (YouTube, Twitch, Kick, ...)")
    c.add_argument("--find", action="store_true", help="find streams for --topic and clip them")
    c.add_argument("--count", type=int, default=5, help="with --find: how many streams")
    c.add_argument("--when", choices=["hour", "today", "week", "month"])
    c.add_argument("--section", help='only use this part of the stream, e.g. "1:30-4:00"')
    c.add_argument("--clips", type=int, default=2, help="clips per stream")
    c.add_argument("--brain", choices=["api", "local"], default="api",
                   help="who picks the moments (default: api)")
    c.add_argument("--job-id", help="database row id for this job (updates the job as it goes)")
    d = sub.add_parser("doctor", help="print the setup checklist")
    d.add_argument("--brain", choices=["api", "local"], default="api")
    return p


def _run_one(a, idx, total, urls):
    say(f"{a.topic}: clip {idx + 1}/{total} — {a.urls[idx]}", "job")
    return pipeline.run(a, urls)


def find_cmd(a):
    rows = discover.find(a.topic, keywords=keywords_for(a.topic, a.keywords), when=a.when,
                         count=a.count, cookies=a.cookies, when_human=a.when)
    if not rows:
        raise Problem(f"no streams found for '{a.topic}'. Try --when week or --search 'exact words'.")
    for i, r in enumerate(rows):
        say(f"{i + 1:2d}. {r['title']}", "head")
        say(f"    {r['url']}  ·  {r['channel']}  ·  {r['age']}", "dim")
    return 0


def clip_cmd(a):
    if a.find:
        rows = discover.find(a.topic, keywords=keywords_for(a.topic, a.keywords), when=a.when,
                             count=a.count, cookies=a.cookies, when_human=a.when)
        urls = [r["url"] for r in rows]
        if not urls:
            raise Problem(f"no streams found for '{a.topic}'.")
    else:
        urls = a.urls
    if not urls:
        raise Problem("give me a stream link, or --find to pick one.")
    need(["python3", "ffmpeg", "ffprobe", "yt-dlp"], "run")
    say(f"{a.topic}: {len(urls)} stream(s), {a.clips} clip(s) each", "job")
    for i, u in enumerate(urls):
        say(f"{a.topic}: clip {i + 1}/{len(urls)} — {u}", "job")
        try:
            pipeline.run(a, [u])
        except Problem as exc:
            if len(urls) == 1:
                raise
            say(f"skipped: {exc}", "warn")
    return 0


def main(argv=None):
    a = parser().parse_args(argv)
    if a.command == "doctor":
        say("stream-clips doctor", "head")
        need(["python3", "ffmpeg", "ffprobe", "yt-dlp", "node", "bun", "deno"], "any")
        say("OK: the above are installed", "good")
        return 0
    if a.command == "find":
        return find_cmd(a)
    if a.command == "clip":
        return clip_cmd(a)
    return 2


if __name__ == "__main__":
    sys.exit(main())
