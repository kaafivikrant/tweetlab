#!/usr/bin/env python3
"""Regenerate README screenshots from a local demo database.

Seeds a throwaway SQLite database with sample content (never touches your real
TweetLab DB or X), starts the local server, and captures each tab with
Playwright (headless Chromium). Requires: pip install playwright && playwright
install chromium-headless-shell.

Usage: python3 scripts/make_screenshots.py
"""
import datetime as dt
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

DEMO_TWEETKIT = """#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if "whoami" in args:
    print(json.dumps({"ready": True, "user_id": "42"}))
    sys.exit(0)
print(json.dumps({"ok": True, "id": "9001", "url": "https://x.com/i/status/9001"}))
"""


def seed(db_path, tmp):
    os.environ["TWEETLAB_DB"] = db_path
    os.environ["TWEETLAB_MEDIA_DIR"] = os.path.join(tmp, "media")
    os.environ["TWEETLAB_STATE_LOG"] = os.path.join(tmp, "state.log")
    cookie = os.path.join(tmp, "cookie.txt")
    with open(cookie, "w", encoding="utf-8") as f:
        f.write("auth_token=demo; ct0=demo")
    tk = os.path.join(tmp, "tweetkit")
    with open(tk, "w", encoding="utf-8") as f:
        f.write(DEMO_TWEETKIT)
    os.chmod(tk, os.stat(tk).st_mode | stat.S_IEXEC)
    os.environ["TWEETLAB_COOKIE"] = cookie
    os.environ["TWEETLAB_TWEETKIT_BIN"] = tk

    # Import after env vars are set so paths point at the demo files.
    import core

    core.init_db()
    conn = core.connect()
    core.update_settings(conn, {"account_name": "Maya Chen", "account_handle": "@mayabuilds"})

    exps = [
        {
            "title": "Quantized 35B model on a 16 GB laptop",
            "pillar": "lab",
            "body": "Ran a 35B MoE at 64K context on a 16 GB machine by choosing the quant, KV cache dtype, and context size deliberately.",
            "numbers": "IQ2_XXS weights, q8_0 KV, 24 tok/s decode",
            "details": "MoE activates about 3B params per token\nq8_0 KV cache keeps 64K context inside RAM\nTurning off MTP avoids the 42% prefill hit",
            "lesson": "RAM is the budget. Every flag spends from it.",
            "old_belief": "You need a 48 GB machine to run a 35B model.",
            "happened_on": "2026-12-20",
        },
        {
            "title": "Cut our agent's tool calls in half",
            "pillar": "build",
            "link": "https://example.com/agent-tool-calls",
            "body": "Replaced repeated schema fetches in the tool loop with one cached schema per session and measured the difference on a 40-task suite.",
            "numbers": "Tool calls down 52%, task pass rate up 9%",
            "details": "Cache the tool schema at session start\nDeduplicate identical calls inside one turn\nLog cache hits so regressions are visible",
            "lesson": "Measure the loop before making the prompt longer.",
            "happened_on": "2026-12-18",
        },
        {
            "title": "Finished a game without fast travel",
            "pillar": "life",
            "body": "Played through a 30 hour game with no fast travel and kept track of what made the world feel bigger.",
            "numbers": "30 hours, 0 fast travels",
            "details": "The map started to read like a real place\nSide routes became the main content\nPacing slowed down in a good way",
            "lesson": "Constraints are a feature, not a bug.",
            "happened_on": "2026-12-15",
        },
    ]
    for e in exps:
        core.create_experience(conn, e)

    today = core.now()
    tomorrow = today + dt.timedelta(days=1)
    day_after = today + dt.timedelta(days=2)

    def at(d, hm):
        return d.strftime("%Y-%m-%d") + " " + hm

    posts = [
        {"text": "A 35B model at 24 tok/s on 16 GB is not a trick.\n\nIt is a budget.\n\n- IQ2_XXS weights\n- q8_0 KV cache\n- 64K context, not 131K\n\nPick the quant, pick the cache, pick the context. Then it fits.", "pillar": "lab", "scheduled_at": at(today, "15:30"), "experience_id": 1},
        {"text": "Cut our agent tool calls in half without touching the model.\n\n- cache the schema per session\n- dedupe identical calls in one turn\n- log cache hits\n\nTool calls down 52%. Task pass rate up 9%.", "pillar": "build", "scheduled_at": at(today, "19:30"), "experience_id": 2},
        {"text": "I finished a 30 hour game without fast travel.\n\nThe map started to read like a real place.\nSide routes became the main content.\n\nThe slow way was the good way.", "pillar": "life", "scheduled_at": at(tomorrow, "21:30"), "experience_id": 3},
        {"text": "What most people think running a 35B model on 16 GB looks like\n\nYou need a 48 GB machine, or you quantize until the model is useless.\n\nWhat actually happened\n\nA 35B MoE activates about 3B params per token. IQ2_XXS, 64K context, q8_0 KV, 24 tok/s.\n\nRAM is the budget. Every flag spends from it.", "pillar": "lab", "format": "long", "scheduled_at": at(day_after, "20:00"), "experience_id": 1},
        {"text": "The best productivity tip I used this month\n\nLog the next physical action, not the project name. \"Write the failing test\" gets done. \"Fix the build\" sits there for a week.", "pillar": "life", "scheduled_at": at(day_after, "21:30")},
        {"text": "Draft idea. Our build loop got faster when we stopped asking the model to re-read the schema every turn. Worth writing up the numbers next week.", "pillar": "build", "experience_id": 2},
        {"text": "I keep a list of tools that quietly saved me an hour.\n\nA good diff viewer.\nA fast test runner.\nA tiny script that restarts the local server.\n\nThe boring tools compound.", "pillar": "build", "scheduled_at": at(tomorrow, "19:30")},
        {"text": "Weekend note. I am slowly moving my notes from three apps into one plain text folder.\n\nSearch works. Sync works. Nothing asks me to upgrade.", "pillar": "life"},
    ]
    created = []
    for p in posts:
        created.append(core.create_post(conn, p))

    # One sent post so the Posts tab shows the full lifecycle.
    sent = {"text": "Small win. Moved my morning reading list into a single RSS file and cancelled two subscriptions.\n\nLess input, better input.", "pillar": "life"}
    posted = core.create_post(conn, sent)
    core.mark_posted(conn, posted["id"], "https://x.com/mayabuilds/status/1234567890123456789")

    # One failed post so the failure path is visible.
    failed = core.create_post(conn, {"text": "Test post that will show an error state while checking the runner.", "pillar": "build"})
    conn.execute("UPDATE posts SET status='failed', error=? WHERE id=?", ("Authorization: rate limited (429)", failed["id"]))
    conn.commit()

    core.plan_days(conn, days=15, auto_fill=True)
    conn.close()


def wait_for(url, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("server did not start: " + url)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Install playwright first: python3 -m pip install playwright && python3 -m playwright install chromium-headless-shell")
        return 1

    out_dir = os.path.join(ROOT, "docs", "screenshots")
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "tweets.db")
        seed(db, tmp)
        env = dict(os.environ)
        env.update({
            "TWEETLAB_DB": db,
            "TWEETLAB_MEDIA_DIR": os.path.join(tmp, "media"),
            "TWEETLAB_STATE_LOG": os.path.join(tmp, "state.log"),
            "TWEETLAB_COOKIE": os.path.join(tmp, "cookie.txt"),
            "TWEETLAB_TWEETKIT_BIN": os.path.join(tmp, "tweetkit"),
        })
        port = 8799
        server = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "app.py"), "serve", "--port", str(port)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            base = "http://127.0.0.1:%d" % port
            wait_for(base + "/api/health")
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=2)

                # Show the documented default DB path instead of the temp demo path.
                def rewrite_overview(route):
                    resp = route.fetch()
                    data = resp.json()
                    data["db_path"] = "~/.config/tweetkit/tweets.db"
                    route.fulfill(status=resp.status, content_type="application/json", body=json.dumps(data))

                page.route("**/api/overview", rewrite_overview)
                page.goto(base + "/#planner")
                page.wait_for_selector(".slot")
                page.wait_for_timeout(900)
                page.screenshot(path=os.path.join(out_dir, "planner.png"), full_page=True)

                # Open a filled post so Write shows the composer, preview and checks.
                page.goto(base + "/#planner")
                page.wait_for_selector(".slot.filled")
                page.click(".slot.filled")
                page.wait_for_selector("#writeRight .xtweet")
                page.wait_for_timeout(900)
                page.screenshot(path=os.path.join(out_dir, "write.png"), full_page=True)

                for tab in ("posts", "experiences", "setup"):
                    page.goto(base + "/#" + tab)
                    page.wait_for_selector("#view h1")
                    if tab == "experiences":
                        page.wait_for_selector(".expcard")
                    if tab == "posts":
                        page.wait_for_selector(".postcard")
                    page.wait_for_timeout(700)
                    page.screenshot(path=os.path.join(out_dir, tab + ".png"), full_page=True)
                browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
    print("screenshots written to", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
