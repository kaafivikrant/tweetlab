#!/usr/bin/env python3
"""TweetLab app: localhost UI server, JSON API and CLI.

  tweetlab serve [--port 8787]        run the web UI
  tweetlab publish-due [--dry-run]    post due scheduled items
  tweetlab plan [--days 15] [--apply] preview / auto-fill the 15-day planner
  tweetlab add "text" [--pillar P] [--at "YYYY-MM-DD HH:MM"] [--format F]
  tweetlab list [--all] [--status S]
  tweetlab next                       next scheduled posts
  tweetlab post-now ID                publish one post immediately
  tweetlab remove ID | retry ID | reschedule ID --at "..."
  tweetlab status
  tweetlab legacy ...                 compatibility shim for the old tweet-schedule
"""
import argparse
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import core  # noqa: E402

WEB_DIR = os.path.join(HERE, "web")
STATIC_TYPES = {
    "app.js": "application/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}
JSON_TYPE = "application/json; charset=utf-8"


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "TweetLab/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet by default; launchd logs stay small
        pass

    # -- helpers ----------------------------------------------------------
    def _send(self, code, body, content_type, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), JSON_TYPE)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise core.ApiError("Bad Content-Length.")
        if length <= 0:
            return {}
        if length > 12_000_000:
            raise core.ApiError("Request too large (images max 5 MB each).")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise core.ApiError("Body must be valid JSON.")
        if not isinstance(data, dict):
            raise core.ApiError("Body must be a JSON object.")
        return data

    def _serve_media(self, name):
        full = core.media_path(name)
        if not full or not os.path.isfile(full):
            self._send(404, "image not found", "text/plain; charset=utf-8")
            return
        ext = os.path.splitext(name)[1].lower()
        mime = core.IMAGE_EXTS.get(ext, "application/octet-stream")
        try:
            with open(full, "rb") as f:
                body = f.read()
        except OSError:
            self._send(404, "image not found", "text/plain; charset=utf-8")
            return
        self._send(200, body, mime)

    def _serve_static(self, path):
        if path in ("/", "/index.html"):
            fname = "index.html"
        elif path.startswith("/static/"):
            fname = path[len("/static/"):]
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        allowed = set(STATIC_TYPES) | {"index.html"}
        if fname not in allowed:
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        full = os.path.join(WEB_DIR, fname)
        try:
            with open(full, "rb") as f:
                body = f.read()
        except OSError:
            self._send(404, "missing UI file: %s" % fname, "text/plain; charset=utf-8")
            return
        self._send(200, body, STATIC_TYPES.get(fname, "text/html; charset=utf-8"))

    # -- dispatch ---------------------------------------------------------
    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _handle(self, method):
        parts = urlsplit(self.path)
        path = parts.path
        query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        if method == "GET" and path.startswith("/media/"):
            self._serve_media(path[len("/media/"):])
            return
        if method == "GET" and not path.startswith("/api/"):
            self._serve_static(path)
            return
        conn = None
        try:
            data = self._read_json() if method in ("POST", "PUT") else {}
            conn = core.connect()
            code, payload = self._route(method, path, query, data, conn)
            self._json(code, payload)
        except core.PublishError as e:
            self._json(502, {"error": str(e)})
        except core.ApiError as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001 - always answer with JSON
            self._json(500, {"error": "server error: %s" % e})
        finally:
            if conn is not None:
                conn.close()

    def _route(self, method, path, query, data, conn):
        if method == "GET":
            if path == "/api/overview":
                return 200, core.overview(conn)
            if path == "/api/health":
                return 200, {"ok": True, "service": "tweetlab", "time": core.now_str(),
                             "account": core.account_status()}
            if path == "/api/formulas":
                return 200, {"formulas": core.FORMULAS, "pillars": core.PILLARS}
            if path == "/api/settings":
                return 200, {"settings": core.all_settings(conn)}
            if path == "/api/plan":
                return 200, core.plan_days(conn, days=query.get("days", 15), auto_fill=False)
            if path == "/api/posts":
                return 200, {"posts": core.list_posts(
                    conn, status=query.get("status"), pillar=query.get("pillar"),
                    limit=int(query.get("limit") or 0))}
            if path == "/api/experiences":
                return 200, {"experiences": core.list_experiences(conn)}
            if path == "/api/experience-prompt":
                kind = (query.get("kind") or "notes").strip().lower()
                return 200, {"prompt": core.experience_prompt(kind), "kind": kind,
                             "kinds": [{"key": k["key"], "label": k["label"], "hint": k["hint"]} for k in core.EXPERIENCE_PROMPT_KINDS]}
            m = re.fullmatch(r"/api/posts/(\d+)", path)
            if m:
                return 200, {"post": core.get_post(conn, int(m.group(1)))}
            m = re.fullmatch(r"/api/experiences/(\d+)", path)
            if m:
                exp = core.get_experience(conn, int(m.group(1)))
                return 200, {"experience": exp, "variants": core.generate_for_experience(exp)}
            m = re.fullmatch(r"/api/experiences/(\d+)/update-prompt", path)
            if m:
                exp = core.get_experience(conn, int(m.group(1)))
                return 200, {"prompt": core.update_experience_prompt(exp)}
            raise core.ApiError("Unknown endpoint: GET %s" % path)

        if method == "POST":
            if path == "/api/plan/auto":
                return 200, core.plan_days(conn, days=data.get("days", 15), auto_fill=True)
            if path == "/api/posts":
                return 201, {"post": core.create_post(conn, data)}
            if path == "/api/analyze":
                return 200, core.analyze(data.get("text") or "", data.get("format") or "tweet")
            if path == "/api/media":
                return 201, {"media": core.save_media(data.get("filename"), data.get("data_base64") or data.get("data"))}
            if path == "/api/run-due":
                limit = int(data.get("limit") or 0)
                return 200, core.run_due(conn, dry_run=bool(data.get("dry_run")), limit=limit,
                                         respect_autopost=False)
            if path == "/api/experiences/import":
                payload = data.get("text") if isinstance(data.get("text"), str) else data
                return 201, {"experience": core.import_experience(conn, payload)}
            if path == "/api/experiences":
                return 201, {"experience": core.create_experience(conn, data)}
            m = re.fullmatch(r"/api/posts/(\d+)/(schedule|unschedule|post-now|mark-posted|retry)", path)
            if m:
                pid, action = int(m.group(1)), m.group(2)
                if action == "schedule":
                    return 200, {"post": core.schedule_post(conn, pid, data.get("at"), require_future=True)}
                if action == "unschedule":
                    return 200, {"post": core.unschedule_post(conn, pid)}
                if action == "post-now":
                    return 200, {"post": core.publish(conn, pid, force=True)}
                if action == "mark-posted":
                    return 200, {"post": core.mark_posted(conn, pid, data.get("ref") or data.get("url"))}
                if action == "retry":
                    return 200, {"post": core.retry_post(conn, pid)}
            m = re.fullmatch(r"/api/experiences/(\d+)/(generate|drafts)", path)
            if m:
                eid, action = int(m.group(1)), m.group(2)
                if action == "generate":
                    exp = core.get_experience(conn, eid)
                    return 200, {"variants": core.generate_for_experience(exp)}
                if action == "drafts":
                    return 201, {"posts": core.save_generated_drafts(conn, eid, data.get("drafts"))}
            raise core.ApiError("Unknown endpoint: POST %s" % path)

        if method == "PUT":
            m = re.fullmatch(r"/api/posts/(\d+)", path)
            if m:
                return 200, {"post": core.update_post(conn, int(m.group(1)), data)}
            m = re.fullmatch(r"/api/experiences/(\d+)", path)
            if m:
                return 200, {"experience": core.update_experience(conn, int(m.group(1)), data)}
            if path == "/api/settings":
                return 200, {"settings": core.update_settings(conn, data)}
            raise core.ApiError("Unknown endpoint: PUT %s" % path)

        if method == "DELETE":
            m = re.fullmatch(r"/api/posts/(\d+)", path)
            if m:
                return 200, {"deleted": core.delete_post(conn, int(m.group(1)))}
            m = re.fullmatch(r"/api/experiences/(\d+)", path)
            if m:
                core.delete_experience(conn, int(m.group(1)))
                return 200, {"deleted": int(m.group(1))}
            raise core.ApiError("Unknown endpoint: DELETE %s" % path)

        raise core.ApiError("Unsupported method.")


def make_server(host="127.0.0.1", port=8787):
    core.init_db()
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _preview(text, n=96):
    s = " ".join((text or "").split())
    return s if len(s) <= n else s[: n - 3] + "..."


def _fmt_when(p):
    if p.get("status") == "posted":
        return "posted %s %s" % (p.get("posted_at") or "", p.get("url") or "")
    if p.get("status") == "failed":
        return "%s  !! %s" % (p.get("scheduled_at") or "", p.get("error") or "failed")
    return p.get("scheduled_at") or "(no time)"


def print_post_line(p):
    print("#%-4s %-9s %-8s %-5s %-8s %s" % (
        p["id"], p["status"], p.get("pillar") or "", p.get("format") or "",
        (p.get("scheduled_at") or p.get("posted_at") or "")[-11:], _preview(p["text"])))
    if p.get("status") == "failed" and p.get("error"):
        print("      error: %s" % p["error"])
    if p.get("url"):
        print("      %s" % p["url"])


def cmd_serve(args):
    server = make_server(args.host, args.port)
    url = "http://%s:%d" % (args.host, args.port)
    print("TweetLab running on %s  (Ctrl+C to stop)" % url, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


def cmd_publish_due(args):
    conn = core.connect()
    try:
        res = core.run_due(conn, dry_run=args.dry_run, limit=args.limit, respect_autopost=not args.force)
    finally:
        conn.close()
    if res.get("busy"):
        for m in res.get("messages", []):
            print(m)
        return 0
    if res.get("skipped"):
        if args.verbose:
            print("tweetlab: %s — skipping (use --force to publish anyway)" % res["skipped"])
        return 0
    if not res.get("results"):
        if args.verbose:
            print("tweetlab: nothing due")
        for m in res.get("messages", []):
            print(m)
        return 0
    for m in res.get("messages", []):
        print(m)
    for r in res["results"]:
        if args.dry_run:
            print("DRY RUN: would post #%s [%s]: %s" % (r["id"], r.get("message", ""), _preview(r.get("text", ""), 100)))
        elif r["ok"]:
            print("posted #%s -> %s" % (r["id"], r.get("url")))
        else:
            print("FAIL #%s: %s" % (r["id"], r["message"]))
    return 0


def cmd_status(args):
    conn = core.connect()
    try:
        ov = core.overview(conn)
    finally:
        conn.close()
    acct = ov["account"]
    print("TweetLab  %s  (%s)" % (ov["now"], ov["tz"]))
    print("  account   : %s %s  [%s]" % (acct.get("handle"), acct.get("name"), "ready" if acct.get("ready") else "NOT READY"))
    if not acct.get("ready") and acct.get("error"):
        print("              %s" % acct["error"])
    st = ov["settings"]
    print("  web UI    : http://127.0.0.1:8787")
    print("  autopost  : %s   max/day: %s" % ("ON" if st["autopost"] else "OFF", st["max_per_day"]))
    c = ov["counts"]
    print("  posts     : %d draft, %d scheduled, %d posted, %d failed   (due now: %d)"
          % (c.get("draft", 0), c.get("scheduled", 0), c.get("posted", 0), c.get("failed", 0), ov["due"]))
    print("  experiences: %d   db: %s" % (ov["experiences"], ov["db_path"]))
    if ov["next"]:
        print("  next up:")
        for p in ov["next"]:
            print("    #%-4s %s  %s" % (p["id"], p["scheduled_at"], _preview(p["text"])))
    if ov["failed"]:
        print("  needs attention:")
        for p in ov["failed"]:
            print("    #%-4s %s" % (p["id"], _preview(p.get("error") or "failed", 80)))
    return 0


def cmd_plan(args):
    conn = core.connect()
    try:
        res = core.plan_days(conn, days=args.days, auto_fill=args.apply)
    finally:
        conn.close()
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.apply:
        if res["assigned"]:
            print("auto-filled %d slot(s):" % len(res["assigned"]))
            for a in res["assigned"]:
                print("  #%-4s %s  [%s]" % (a["post_id"], a["at"], a["slot"]))
        else:
            print("no drafts matched the empty slots")
    print("next %d days — %d scheduled, %d drafts waiting" % (
        args.days, res["counts"]["scheduled_in_range"], res["counts"]["draft_pool"]))
    for day in res["days"]:
        items = []
        for s in day["slots"]:
            if s["post"]:
                items.append((s["at"], s["post"]))
        for e in day["extras"]:
            items.append((e["at"], e["post"]))
        for at, p in sorted(items, key=lambda x: x[0]):
            print("  %s %s  #%-4s %-8s %s" % (day["date"], at[11:16], p["id"], p["pillar"], _preview(p["text"])))
    return 0


def _add_post(conn, text, pillar, fmt, at, quote_of, origin="cli"):
    p = core.create_post(conn, {"text": text, "pillar": pillar, "format": fmt, "scheduled_at": at,
                                "quote_of": quote_of, "origin": origin})
    return p


def cmd_add(args):
    text = " ".join(args.text).strip() if args.text else sys.stdin.read().strip()
    if not text:
        print("tweetlab add: empty text", file=sys.stderr)
        return 2
    conn = core.connect()
    try:
        p = _add_post(conn, text, args.pillar, args.format, args.at, args.quote_of)
    finally:
        conn.close()
    if p["status"] == "scheduled":
        print("scheduled #%s at %s (%d chars)" % (p["id"], p["scheduled_at"], p["x_chars"]))
    else:
        print("draft #%s (%d chars) — schedule it in the UI or with: tweetlab reschedule %s --at \"YYYY-MM-DD HH:MM\""
              % (p["id"], p["x_chars"], p["id"]))
    print(p["text"])
    return 0


def cmd_list(args):
    status = args.status
    if not status:
        status = "all" if args.all else None
    conn = core.connect()
    try:
        posts = core.list_posts(conn, status=status, pillar=args.pillar, limit=args.limit)
    finally:
        conn.close()
    if not posts:
        print("no posts")
        return 0
    for p in posts:
        print_post_line(p)
    return 0


def cmd_next(args):
    conn = core.connect()
    try:
        rows = conn.execute(
            "SELECT p.*, e.title AS experience_title FROM posts p LEFT JOIN experiences e ON e.id = p.experience_id"
            " WHERE p.status='scheduled' ORDER BY p.scheduled_at, p.id LIMIT ?", (args.limit,)
        ).fetchall()
        posts = [core.post_to_dict(r) for r in rows]
    finally:
        conn.close()
    if not posts:
        print("nothing scheduled")
        return 0
    for p in posts:
        print("#%-4s %s  %-5s %-6s %s" % (p["id"], p["scheduled_at"], p["pillar"], p["format"], _preview(p["text"])))
    return 0


def cmd_post_now(args):
    conn = core.connect()
    try:
        p = core.publish(conn, args.id, force=True)
    except core.ApiError as e:
        print("tweetlab: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print("posted #%s -> %s" % (p["id"], p.get("url")))
    return 0


def cmd_remove(args):
    conn = core.connect()
    try:
        pid = core.delete_post(conn, args.id)
    except core.ApiError as e:
        print("tweetlab: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print("removed #%s" % pid)
    return 0


def cmd_retry(args):
    conn = core.connect()
    try:
        p = core.retry_post(conn, args.id)
    except core.ApiError as e:
        print("tweetlab: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print("requeued #%s (status %s, time %s)" % (p["id"], p["status"], p.get("scheduled_at") or "none"))
    return 0


def cmd_reschedule(args):
    conn = core.connect()
    try:
        p = core.schedule_post(conn, args.id, args.at)
    except core.ApiError as e:
        print("tweetlab: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print("scheduled #%s at %s" % (p["id"], p["scheduled_at"]))
    return 0


def cmd_exp_prompt(args):
    try:
        print(core.experience_prompt(getattr(args, "kind", None) or "notes"))
    except core.ApiError as e:
        print("tweetlab exp prompt: %s" % e, file=sys.stderr)
        return 2
    return 0


def cmd_exp_add(args):
    if args.file:
        try:
            with open(args.file, "r", encoding="utf-8") as f:
                raw = f.read()
        except OSError as e:
            print("tweetlab exp add: cannot read %s: %s" % (args.file, e), file=sys.stderr)
            return 2
    else:
        raw = sys.stdin.read()
    conn = core.connect()
    try:
        exp = core.import_experience(conn, raw)
    except core.ApiError as e:
        print("tweetlab exp add: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print("created experience #%s — %s (%s)" % (exp["id"], exp["title"], exp["pillar"]))
    print("open TweetLab → Experiences → Generate posts, or POST /api/experiences/%s/generate" % exp["id"])
    return 0


def cmd_exp_update_prompt(args):
    conn = core.connect()
    try:
        exp = core.get_experience(conn, args.id)
    except core.ApiError as e:
        print("tweetlab exp update-prompt: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(core.update_experience_prompt(exp))
    return 0


def cmd_exp_list(args):
    conn = core.connect()
    try:
        exps = core.list_experiences(conn)
    finally:
        conn.close()
    if not exps:
        print("no experiences yet")
        return 0
    for e in exps:
        print("#%-4s %-5s %-10s %-3s %s" % (e["id"], e["pillar"], e.get("happened_on") or "",
                                             "%dp" % e["derived_count"], e["title"]))
    return 0


# -- legacy tweet-schedule compatibility -----------------------------------

def build_legacy_parser():
    ap = argparse.ArgumentParser(prog="tweet-schedule", description="Compatibility shim; storage moved to TweetLab's SQLite DB.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="queue a tweet")
    p.add_argument("--at", required=True, help='local time, "YYYY-MM-DD HH:MM"')
    p.add_argument("-f", "--file", help="read text from file")
    p.add_argument("--pillar", default="lab", choices=list(core.PILLARS))
    p.add_argument("--format", default="tweet", choices=list(core.FORMATS))
    p.add_argument("--quote-of", type=int)
    p.add_argument("text", nargs="*")
    p.set_defaults(func=legacy_add)

    p = sub.add_parser("list", help="list posts (default: scheduled)")
    p.add_argument("--all", action="store_true", help="include drafts/posted/failed")
    p.set_defaults(func=legacy_list)

    p = sub.add_parser("remove", help="delete a post")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_remove)

    p = sub.add_parser("retry", help="requeue a failed post")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_retry)

    p = sub.add_parser("reschedule", help="change a post's time")
    p.add_argument("id", type=int)
    p.add_argument("--at", required=True)
    p.set_defaults(func=cmd_reschedule)

    p = sub.add_parser("run", help="publish due scheduled posts")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--force", action="store_true", help="ignore the autopost setting")
    p.set_defaults(func=cmd_publish_due)
    return ap


def legacy_add(args):
    if args.file:
        try:
            with open(args.file, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            print("tweet-schedule: cannot read %s: %s" % (args.file, e), file=sys.stderr)
            return 2
    elif args.text:
        text = " ".join(args.text)
    else:
        text = sys.stdin.read()
    text = text.strip()
    if not text:
        print("tweet-schedule: empty text", file=sys.stderr)
        return 2
    conn = core.connect()
    try:
        p = _add_post(conn, text, args.pillar, args.format, args.at, args.quote_of, origin="tweet-schedule")
    except core.ApiError as e:
        print("tweet-schedule: %s" % e, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print("scheduled #%s at %s (%d chars)" % (p["id"], p["scheduled_at"], p["x_chars"]))
    print(p["text"])
    return 0


def legacy_list(args):
    conn = core.connect()
    try:
        posts = core.list_posts(conn, status="all" if args.all else "scheduled")
    finally:
        conn.close()
    if not posts:
        print("no items" if args.all else "queue empty")
        return 0
    for p in posts:
        print("#%-4s %-9s %s" % (p["id"], p["status"], _fmt_when(p)))
        print("    %s" % _preview(p["text"], 90))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="tweetlab", description="Localhost X/Twitter manager: plan, write, schedule, post.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("serve", help="run the web UI + API server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("publish-due", help="post due scheduled items (used by launchd)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--force", action="store_true", help="publish even if autopost is off")
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(func=cmd_publish_due)

    p = sub.add_parser("status", help="account, settings, counts, next posts")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("plan", help="show (or auto-fill) the next N days")
    p.add_argument("--days", type=int, default=15)
    p.add_argument("--apply", action="store_true", help="schedule matching drafts into empty slots")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("add", help="create a draft or scheduled post")
    p.add_argument("--pillar", default="lab", choices=list(core.PILLARS))
    p.add_argument("--format", default="tweet", choices=list(core.FORMATS))
    p.add_argument("--at", help='local time, "YYYY-MM-DD HH:MM" (omit for a draft)')
    p.add_argument("--quote-of", type=int, help="post id to quote (format=quote)")
    p.add_argument("text", nargs="*")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="list posts")
    p.add_argument("--all", action="store_true", help="all statuses (default: all)")
    p.add_argument("--status", choices=list(core.STATUSES))
    p.add_argument("--pillar", choices=list(core.PILLARS))
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("next", help="show upcoming scheduled posts")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(func=cmd_next)

    p = sub.add_parser("post-now", help="publish one post immediately")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_post_now)

    p = sub.add_parser("remove", help="delete a post")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_remove)

    p = sub.add_parser("retry", help="requeue a failed post")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_retry)

    p = sub.add_parser("reschedule", help="set/correct a post's time")
    p.add_argument("id", type=int)
    p.add_argument("--at", required=True)
    p.set_defaults(func=cmd_reschedule)

    p = sub.add_parser("exp", help="experiences: print the chat prompt, import JSON, list")
    esub = p.add_subparsers(dest="exp_cmd", required=True)
    q = esub.add_parser("prompt", help="print the copy-paste prompt for any chat")
    q.add_argument("kind", nargs="?", default="notes", choices=list(core._EXPERIENCE_PROMPT_KEYS),
                   help="notes (default), blog, x, or reddit")
    q.set_defaults(func=cmd_exp_prompt)
    q = esub.add_parser("add", help="create a new experience from JSON (stdin or -f FILE)")
    q.add_argument("-f", "--file", help="read the JSON from this file instead of stdin")
    q.set_defaults(func=cmd_exp_add)
    q = esub.add_parser("update-prompt", help="print the prompt to update one experience")
    q.add_argument("id", type=int)
    q.set_defaults(func=cmd_exp_update_prompt)
    q = esub.add_parser("list", help="list experiences")
    q.set_defaults(func=cmd_exp_list)

    p = sub.add_parser("legacy", help="old tweet-schedule commands (internal)")
    p.add_argument("legacy_args", nargs=argparse.REMAINDER)
    p.set_defaults(func=cmd_legacy)
    return ap


def cmd_legacy(args):
    legacy_argv = list(args.legacy_args)
    if legacy_argv and legacy_argv[0] == "--":
        legacy_argv = legacy_argv[1:]
    parser = build_legacy_parser()
    ns = parser.parse_args(legacy_argv)
    if hasattr(ns, "id") and isinstance(ns.id, list):
        ns.id = int(ns.id[0])
    return ns.func(ns) or 0


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    core.init_db()
    rc = args.func(args)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
