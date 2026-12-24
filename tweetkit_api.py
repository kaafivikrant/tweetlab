#!/usr/bin/env python3
"""JSON bridge into the tweetkit_x client (run with the tweetkit venv python).

Reads one JSON object on stdin:
  {"cookie_file": "...", "text": "...", "images": ["/path/a.png", ...],
   "reply_to": "<tweet id or null>", "quote_id": "<tweet id or null>"}

Uploads 1-4 images (png/jpg/gif/webp), then creates one tweet, optionally as a
reply and/or a quote. Prints one JSON line: {"ok": true, "id", "url"} or
{"ok": false, "error"}. Used by core.py; the CLI `tweetkit post` only takes one
image and `tweetkit thread` has no image/reply support.
"""
import json
import os
import sys


def main():
    try:
        req = json.load(sys.stdin)
        from tweetkit_x.client import TweetKit  # imported lazily so errors stay JSON

        cookie_file = req.get("cookie_file")
        if not cookie_file or not os.path.isfile(cookie_file):
            raise ValueError("cookie file missing: %s" % cookie_file)
        tk = TweetKit(cookie_file=cookie_file)
        paths = [os.path.expanduser(p) for p in (req.get("images") or []) if p]
        if len(paths) > 4:
            raise ValueError("X allows at most 4 images per tweet")
        for p in paths:
            if not os.path.isfile(p):
                raise ValueError("image file not found: %s" % p)
        mids = [tk.upload_media(p) for p in paths] or None
        r = tk.create_tweet(
            req["text"],
            mids,
            reply_to=req.get("reply_to") or None,
            quote_tweet_id=req.get("quote_id") or None,
        )
    except Exception as e:  # noqa: BLE001 - always answer with JSON
        r = {"ok": False, "error": str(e)[:500]}
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
