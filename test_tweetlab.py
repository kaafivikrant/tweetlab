#!/usr/bin/env python3
"""TweetLab tests. Run: /usr/bin/python3 -m unittest discover -s ~/tweetlab -p 'test_*.py' -v

Uses a temp SQLite DB and a fake tweetkit binary; never touches the live DB or X.
"""
import base64
import datetime as dt
import http.client
import json
import os
import stat
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import core  # noqa: E402
import app as webapp  # noqa: E402

FAKE_TWEETKIT = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
log = os.environ.get("FAKE_TK_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(args) + "\n")
rest = list(args)
if "--cookie-file" in rest:
    i = rest.index("--cookie-file")
    rest = rest[i + 2:]
if rest and rest[0] == "whoami":
    print(json.dumps({"ready": True, "user_id": "42"}))
    sys.exit(0)
action = rest[0] if rest else ""
mode_file = os.environ.get("FAKE_TK_MODE_FILE")
mode = "ok"
if mode_file and os.path.exists(mode_file):
    mode = open(mode_file).read().strip() or "ok"
if mode == "fail":
    print(json.dumps({"ok": False, "error": "Authorization: Tweet needs to be a bit shorter. (186)"}))
    sys.exit(1)
if action == "thread":
    path = rest[1] if len(rest) > 1 else ""
    try:
        raw = open(path, encoding="utf-8").read()
    except OSError:
        print(json.dumps({"ok": False, "error": "cannot read thread file"}))
        sys.exit(1)
    tlog = os.environ.get("FAKE_TK_THREAD_LOG")
    if tlog:
        with open(tlog, "w", encoding="utf-8") as f:
            f.write(raw)
    parts = [p.strip() for p in raw.split("\n\n") if p.strip()]
    all_ok = True
    for i, part in enumerate(parts, 1):
        if len(part) > 280:
            d = {"ok": False, "error": "Tweet needs to be a bit shorter. (186)"}
            all_ok = False
        elif mode == "fail_thread_second" and i == 2:
            d = {"ok": False, "error": "Authorization: rate limited (429)"}
            all_ok = False
        else:
            tid = str(8000 + i)
            d = {"ok": True, "id": tid, "url": "https://x.com/i/status/" + tid}
        print("[%d/%d] %s" % (i, len(parts), json.dumps(d)))
    sys.exit(0 if all_ok else 1)
ids = {"post": "9001", "note": "9002", "quote": "9003"}
tid = ids.get(action, "9999")
print(json.dumps({"ok": True, "id": tid, "url": "https://x.com/i/status/" + tid}))
'''


FAKE_TK_PY = r'''#!/usr/bin/env python3
import json, os, sys
req = json.load(sys.stdin)
log = os.environ.get("FAKE_TK_LOG")
count = 0
if log and os.path.exists(log):
    with open(log, encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if isinstance(o, dict) and o.get("helper"):
                count += 1
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"helper": True, "request": req}) + "\n")
mode = "ok"
mf = os.environ.get("FAKE_TK_MODE_FILE")
if mf and os.path.exists(mf):
    mode = open(mf).read().strip() or "ok"
if mode == "fail":
    print(json.dumps({"ok": False, "error": "Authorization: Tweet needs to be a bit shorter. (186)"}))
    sys.exit(1)
if mode == "fail_thread_second" and count == 1:
    print(json.dumps({"ok": False, "error": "Authorization: rate limited (429)"}))
    sys.exit(1)
tid = str(9100 + count)
print(json.dumps({"ok": True, "id": tid, "url": "https://x.com/i/status/" + tid}))
'''

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        core.DB_PATH = os.path.join(d, "tweets.db")
        core.COOKIE_PATH = os.path.join(d, "cookie.txt")
        with open(core.COOKIE_PATH, "w", encoding="utf-8") as f:
            f.write("auth_token=x; ct0=y")
        core.TWEETKIT_BIN = os.path.join(d, "tweetkit")
        with open(core.TWEETKIT_BIN, "w", encoding="utf-8") as f:
            f.write(FAKE_TWEETKIT)
        os.chmod(core.TWEETKIT_BIN, 0o755)
        self.py_path = os.path.join(d, "fake_tk_py")
        with open(self.py_path, "w", encoding="utf-8") as f:
            f.write(FAKE_TK_PY)
        os.chmod(self.py_path, 0o755)
        core.TWEETKIT_PY = self.py_path
        core.TWEETKIT_HELPER = os.path.join(d, "tweetkit_api.py")
        with open(core.TWEETKIT_HELPER, "w", encoding="utf-8") as f:
            f.write("# fake helper; the fake python ignores this path\n")
        core.MEDIA_DIR = os.path.join(d, "media")
        core.STATE_LOG = os.path.join(d, "state.log")
        core.LEGACY_QUEUE = os.path.join(d, "queue.jsonl")
        core.PUBLISH_LOCK = core.DB_PATH + ".publish.lock"
        core.RUN_LOCK = core.DB_PATH + ".run.lock"
        self.log_path = os.path.join(d, "calls.jsonl")
        os.environ["FAKE_TK_LOG"] = self.log_path
        self.thread_log = os.path.join(d, "thread.txt")
        os.environ["FAKE_TK_THREAD_LOG"] = self.thread_log
        self.mode_file = os.path.join(d, "mode")
        os.environ["FAKE_TK_MODE_FILE"] = self.mode_file
        self.set_mode("ok")
        core.init_db()
        self.conn = core.connect()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def set_mode(self, mode):
        with open(self.mode_file, "w", encoding="utf-8") as f:
            f.write(mode)

    def calls(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, "r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def helper_calls(self):
        return [c["request"] for c in self.calls() if isinstance(c, dict) and c.get("helper")]

    def save_image(self, name="shot.png", data=None):
        data = PNG_BYTES if data is None else data
        return core.save_media(name, base64.b64encode(data).decode("ascii"))

    def past(self, minutes=5):
        return (core.now() - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")

    def future(self, hours=2):
        return (core.now() + dt.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")

    def make_due(self, text="Scheduled test post.", pillar="lab", fmt="tweet", **extra):
        data = {"text": text, "pillar": pillar, "format": fmt, "scheduled_at": self.past()}
        data.update(extra)
        return core.create_post(self.conn, data)

    def sample_experience(self, pillar="lab", **over):
        data = {
            "title": "ngram-mod on a 16 GB Mac mini",
            "pillar": pillar,
            "body": "I upgraded llama.cpp to 1.2.0 and tested speculative decoding on Qwen4-35B-A3B at 64K context.",
            "numbers": "+31% decode on copy-heavy text, prefill untouched.",
            "details": "ngram-mod is draftless: no draft model, no extra RAM\nMTP acceptance was high but prefill dropped 42%\nngram-map-k loses 6% on novel chat",
            "lesson": "Kept ngram-mod as the default. Left MTP off until the prefill hit is fixed.",
            "old_belief": "Speculative decoding needs a draft model and extra RAM.",
        }
        data.update(over)
        return core.create_experience(self.conn, data)


class AnalyzeTests(Base):
    def test_basic_analysis(self):
        text = "ngram-mod on the 16 GB Mac mini:\n\n+31% decode for zero extra weights."
        a = core.analyze(text, "tweet")
        self.assertFalse(a["over_limit"])
        self.assertTrue(a["has_number"])
        self.assertFalse(a["ends_question"])
        self.assertEqual(a["fails"], 0)
        self.assertEqual(a["hook"], "ngram-mod on the 16 GB Mac mini:")
        self.assertEqual(a["hook_words"], 7)
        self.assertEqual([c["label"] for c in a["checks"] if c["level"] == "pass"][:3], ["Length", "Hook", "Number"])

    def test_warns(self):
        a = core.analyze("This is a game-changer. Is it not?", "tweet")
        self.assertTrue(a["ends_question"])
        self.assertIn("game-changer", a["hype"])
        labels = {c["label"]: c["level"] for c in a["checks"]}
        self.assertEqual(labels["Ending"], "warn")
        self.assertEqual(labels["Hype"], "warn")
        self.assertEqual(labels["Number"], "warn")

    def test_rhythm_warning(self):
        a = core.analyze("Hook line\nsecond line right after", "tweet")
        labels = {c["label"]: c["level"] for c in a["checks"]}
        self.assertEqual(labels["Rhythm"], "warn")
        b = core.analyze("Hook line\n\nsecond block", "tweet")
        self.assertNotIn("Rhythm", {c["label"] for c in b["checks"]})

    def test_link_weighting(self):
        self.assertEqual(core.x_length("https://example.com/"), 23)
        a = core.analyze("https://example.com/", "tweet")
        self.assertEqual(a["chars"], 20)
        self.assertEqual(a["x_chars"], 23)
        self.assertEqual(a["links"], 1)

    def test_punctuation_warning_ignores_urls(self):
        labels = {c["label"]: c["level"] for c in core.analyze("This — has: punctuation", "tweet")["checks"]}
        self.assertEqual(labels.get("Punctuation"), "warn")
        labels2 = {c["label"]: c["level"] for c in core.analyze("Read https://example.com/a:b", "tweet")["checks"]}
        self.assertNotIn("Punctuation", labels2)
        labels3 = {c["label"]: c["level"] for c in core.analyze("Plain post with a comma", "tweet")["checks"]}
        self.assertNotIn("Punctuation", labels3)

    def test_humanize_punctuation(self):
        out = core.humanize_punctuation("Wait: this — that: https://x.com/a:b")
        self.assertIn("https://x.com/a:b", out)
        self.assertNotIn("—", out)
        self.assertNotIn(":", out.replace("https://x.com/a:b", ""))
        out2 = core.humanize_punctuation("What I kept:\n- one: two\n- three — four")
        self.assertNotIn(":", out2)
        self.assertNotIn("—", out2)
        self.assertIn("What I kept", out2)

    def test_limits(self):
        self.assertFalse(core.analyze("a" * 280, "tweet")["over_limit"])
        self.assertTrue(core.analyze("a" * 281, "tweet")["over_limit"])
        self.assertFalse(core.analyze("a" * 500, "long")["over_limit"])
        with self.assertRaises(core.ApiError):
            core.validate_text("a" * 281, "tweet")
        with self.assertRaises(core.ApiError):
            core.validate_text("   ", "tweet")


class GenerateTests(Base):
    def test_all_variants(self):
        exp = self.sample_experience()
        variants = core.generate_for_experience(exp)
        by = {v["template"]: v for v in variants}
        self.assertEqual(list(by.keys()), ["result", "arrow", "contrast", "list", "tip", "one_liner", "long",
                                           "quote_numbers", "quote_lesson"])
        self.assertIn("+31% decode", by["result"]["text"])
        self.assertTrue(by["arrow"]["text"].startswith("-> ngram-mod on a 16 GB Mac mini"))
        self.assertIn("How most people think ngram-mod on a 16 GB Mac mini works\n", by["contrast"]["text"])
        self.assertIn("How it actually works\n", by["contrast"]["text"])
        self.assertTrue(by["arrow"]["text"].startswith("-> ngram-mod on a 16 GB Mac mini"))
        self.assertTrue(by["list"]["text"].startswith("What I learned from ngram-mod on a 16 GB Mac mini\n"))
        self.assertIn("- ngram-mod is draftless", by["list"]["text"])
        self.assertIn("The details\n", by["long"]["text"])
        self.assertEqual(by["long"]["format"], "long")
        self.assertFalse(by["long"]["over_limit"])
        self.assertGreater(by["long"]["x_chars"], 280)
        for v in variants:
            self.assertNotIn("\u2014", v["text"])
            self.assertNotIn(":", v["text"])
        for key in ("quote_numbers", "quote_lesson"):
            self.assertEqual(by[key]["format"], "quote")
            self.assertEqual(by[key]["quote_of_template"], "long")
            self.assertIn("Full breakdown in the long post.", by[key]["text"])

    def test_link_and_images_propagate_to_variants_and_drafts(self):
        media = self.save_image()
        exp = self.sample_experience(link="https://example.com/ngram", images=[media["name"]])
        variants = core.generate_for_experience(exp)
        by = {v["template"]: v for v in variants}
        self.assertIn("https://example.com/ngram", by["result"]["text"])
        self.assertNotIn("https://example.com/ngram", by["quote_numbers"]["text"])
        for v in variants:
            self.assertEqual(v["images"], [media["name"]])
        created = core.save_generated_drafts(self.conn, exp["id"], [
            {"template": "long", "format": "long", "text": by["long"]["text"]},
        ])
        self.assertEqual(created[0]["images"], [media["name"]])
        self.assertIn("https://example.com/ngram", created[0]["text"])

    def test_optional_fields_skip_variants(self):
        exp = core.create_experience(self.conn, {"title": "A PS5 tip", "pillar": "life", "lesson": "Lower the camera sensitivity first."})
        keys = [v["template"] for v in core.generate_for_experience(exp)]
        self.assertIn("tip", keys)
        self.assertIn("one_liner", keys)
        self.assertNotIn("result", keys)
        self.assertNotIn("arrow", keys)
        self.assertNotIn("contrast", keys)
        self.assertNotIn("list", keys)
        self.assertNotIn("long", keys)
        self.assertFalse(any(k.startswith("quote") for k in keys))

    def test_life_experience_variants(self):
        exp = core.create_experience(self.conn, {
            "title": "beating a boss in Sekiro", "pillar": "life",
            "body": "Spent three evenings on one boss and finally stopped dodging on instinct.",
            "numbers": "47 attempts.", "details": "Stop attacking when it is not safe\nWatch the hands, not the health bar\nSleep on it",
            "lesson": "The bottleneck was patience, not reflexes.",
        })
        keys = [v["template"] for v in core.generate_for_experience(exp)]
        self.assertIn("long", keys)
        self.assertIn("list", keys)
        self.assertIn("quote_numbers", keys)

    def test_save_drafts_links_quotes_to_long(self):
        exp = self.sample_experience()
        by = {v["template"]: v for v in core.generate_for_experience(exp)}
        drafts = [
            {"template": "long", "format": "long", "text": by["long"]["text"]},
            {"template": "quote_numbers", "format": "quote", "text": by["quote_numbers"]["text"]},
            {"template": "quote_lesson", "format": "quote", "text": by["quote_lesson"]["text"]},
        ]
        created = core.save_generated_drafts(self.conn, exp["id"], drafts)
        self.assertEqual(len(created), 3)
        long_post = [p for p in created if p["format"] == "long"][0]
        quotes = [p for p in created if p["format"] == "quote"]
        self.assertEqual(len(quotes), 2)
        for q in quotes:
            self.assertEqual(q["quote_of"], long_post["id"])
            self.assertEqual(q["status"], "draft")
            self.assertEqual(q["pillar"], exp["pillar"])
            self.assertEqual(q["experience_id"], exp["id"])
            self.assertTrue(q["origin"].startswith("generated:"))
        self.assertEqual(core.get_experience(self.conn, exp["id"])["derived_count"], 3)

    def test_quote_without_long_fails(self):
        exp = core.create_experience(self.conn, {"title": "Solo", "pillar": "build", "body": "Something", "lesson": "A lesson"})
        with self.assertRaises(core.ApiError):
            core.save_generated_drafts(self.conn, exp["id"], [
                {"template": "quote_lesson", "format": "quote", "text": "Lesson\n\nFull breakdown in the long post."}])
        self.assertEqual(len(core.list_posts(self.conn)), 0)

    def test_quote_links_to_existing_long(self):
        exp = self.sample_experience()
        long_post = core.create_post(self.conn, {"text": "x" * 400, "format": "long", "pillar": "lab", "experience_id": exp["id"]})
        created = core.save_generated_drafts(self.conn, exp["id"], [
            {"template": "quote_lesson", "format": "quote", "text": "Lesson\n\nFull breakdown in the long post."}])
        self.assertEqual(created[0]["quote_of"], long_post["id"])


class PublishTests(Base):
    def test_schedule_publish_due(self):
        p = self.make_due("First scheduled test post.")
        res = core.run_due(self.conn, dry_run=True)
        self.assertEqual(len(res["results"]), 1)
        self.assertEqual(self.calls(), [])  # dry run never calls tweetkit
        self.assertEqual(core.get_post(self.conn, p["id"])["status"], "scheduled")

        res = core.run_due(self.conn)
        self.assertEqual(res["posted"], 1)
        self.assertTrue(res["results"][0]["ok"])
        posted = core.get_post(self.conn, p["id"])
        self.assertEqual(posted["status"], "posted")
        self.assertEqual(posted["posted_via"], "auto")
        self.assertEqual(posted["tweet_id"], "9001")
        self.assertEqual(posted["url"], "https://x.com/i/status/9001")
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        self.assertIn("post", calls[0])
        self.assertEqual(calls[0][calls[0].index("--") + 1], "First scheduled test post.")
        # second run: nothing due, no extra call
        self.assertEqual(core.run_due(self.conn)["results"], [])
        self.assertEqual(len(self.calls()), 1)

    def test_publish_refuses_future_unless_forced(self):
        p = core.create_post(self.conn, {"text": "Future post.", "scheduled_at": self.future(3)})
        with self.assertRaises(core.ApiError):
            core.publish(self.conn, p["id"], force=False)
        self.assertEqual(self.calls(), [])
        done = core.publish(self.conn, p["id"], force=True)
        self.assertEqual(done["status"], "posted")

    def test_failure_is_recorded_not_retried(self):
        p = self.make_due("This one fails.")
        self.set_mode("fail")
        res = core.run_due(self.conn)
        self.assertEqual(res["posted"], 0)
        self.assertFalse(res["results"][0]["ok"])
        failed = core.get_post(self.conn, p["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("186", failed["error"])
        # runner does not retry failed posts
        self.assertEqual(core.run_due(self.conn)["results"], [])
        self.assertEqual(len(self.calls()), 1)
        # manual retry requeues, then succeeds
        self.set_mode("ok")
        r = core.retry_post(self.conn, p["id"])
        self.assertEqual(r["status"], "scheduled")
        self.assertEqual(core.run_due(self.conn)["posted"], 1)
        self.assertEqual(core.get_post(self.conn, p["id"])["status"], "posted")

    def test_autopost_off_waits(self):
        p = self.make_due("Waits for a click.")
        core.set_setting(self.conn, "autopost", "0")
        res = core.run_due(self.conn)
        self.assertEqual(res["skipped"], "autopost is off")
        self.assertEqual(core.get_post(self.conn, p["id"])["status"], "scheduled")
        # explicit manual run ignores autopost
        res = core.run_due(self.conn, respect_autopost=False)
        self.assertEqual(res["posted"], 1)

    def test_daily_cap(self):
        p1 = self.make_due("Cap test one.", minutes=2)
        p2 = self.make_due("Cap test two.", minutes=1)
        core.set_setting(self.conn, "max_per_day", "1")
        res = core.run_due(self.conn)
        self.assertEqual(res["posted"], 1)
        self.assertTrue(any("Daily cap" in m for m in res["messages"]))
        statuses = sorted([core.get_post(self.conn, p1["id"])["status"], core.get_post(self.conn, p2["id"])["status"]])
        self.assertEqual(statuses, ["posted", "scheduled"])
        core.set_setting(self.conn, "max_per_day", "3")
        self.assertEqual(core.run_due(self.conn)["posted"], 1)

    def test_quote_order_and_publish(self):
        long = core.create_post(self.conn, {"text": ("Long post body. " * 30).strip(), "format": "long", "pillar": "lab"})
        quote = core.create_post(self.conn, {"text": "Short quote take.", "format": "quote", "quote_of": long["id"], "pillar": "lab"})
        with self.assertRaises(core.ApiError):
            core.schedule_post(self.conn, quote["id"], self.future(5))
        with self.assertRaises(core.ApiError):
            core.publish(self.conn, quote["id"], force=True)
        self.assertEqual(self.calls(), [])
        posted_long = core.publish(self.conn, long["id"], force=True)
        self.assertEqual(posted_long["status"], "posted")
        self.assertIn("thread", self.calls()[0])
        self.assertNotIn("note", self.calls()[0])
        # first tweet of the thread is what quote posts point at
        self.assertEqual(core.get_post(self.conn, long["id"])["tweet_id"], "8001")
        core.schedule_post(self.conn, quote["id"], self.future(6))
        posted_quote = core.publish(self.conn, quote["id"], force=True)
        self.assertEqual(posted_quote["status"], "posted")
        call = self.calls()[-1]
        self.assertIn("quote", call)
        self.assertEqual(call[-1], "8001")
        self.assertEqual(call[call.index("--") + 1], "Short quote take.")

    def test_short_long_uses_normal_post(self):
        p = core.create_post(self.conn, {"text": "Short enough to be a normal tweet.", "format": "long"})
        core.publish(self.conn, p["id"], force=True)
        call = self.calls()[-1]
        self.assertIn("post", call)
        self.assertNotIn("note", call)

    def test_mark_posted_manual_unlocks_quote(self):
        parent = core.create_post(self.conn, {"text": "I posted this by hand.", "pillar": "build"})
        done = core.mark_posted(self.conn, parent["id"], "https://x.com/someone/status/1234567890123456789?s=20")
        self.assertEqual(done["status"], "posted")
        self.assertEqual(done["posted_via"], "manual")
        self.assertEqual(done["tweet_id"], "1234567890123456789")
        self.assertEqual(done["url"], "https://x.com/i/status/1234567890123456789")
        q = core.create_post(self.conn, {"text": "Quoting my manual post.", "format": "quote", "quote_of": parent["id"]})
        core.publish(self.conn, q["id"], force=True)
        self.assertEqual(self.calls()[-1][-1], "1234567890123456789")

    def test_mark_posted_blank_and_raw_id(self):
        p = core.create_post(self.conn, {"text": "Blank url is fine."})
        done = core.mark_posted(self.conn, p["id"], "")
        self.assertEqual(done["status"], "posted")
        self.assertIsNone(done["url"])
        with self.assertRaises(core.ApiError) as ctx:
            core.create_post(self.conn, {"text": "Quote without id.", "format": "quote", "quote_of": p["id"]})
        self.assertIn("tweet id", str(ctx.exception))
        p2 = core.create_post(self.conn, {"text": "Raw id is fine."})
        done2 = core.mark_posted(self.conn, p2["id"], "9876543210987654321")
        self.assertEqual(done2["url"], "https://x.com/i/status/9876543210987654321")
        with self.assertRaises(core.ApiError):
            core.mark_posted(self.conn, p2["id"], "not a url")

    def test_edit_and_unschedule_rules(self):
        p = core.create_post(self.conn, {"text": "Draft.", "pillar": "lab"})
        up = core.update_post(self.conn, p["id"], {"text": "Edited draft.", "pillar": "life"})
        self.assertEqual(up["text"], "Edited draft.")
        self.assertEqual(up["pillar"], "life")
        at = self.future(4)
        sch = core.update_post(self.conn, p["id"], {"scheduled_at": at})
        self.assertEqual(sch["status"], "scheduled")
        self.assertEqual(sch["scheduled_at"], at)
        cleared = core.update_post(self.conn, p["id"], {"scheduled_at": None})
        self.assertEqual(cleared["status"], "draft")
        self.assertIsNone(cleared["scheduled_at"])
        core.publish(self.conn, p["id"], force=True)
        with self.assertRaises(core.ApiError):
            core.update_post(self.conn, p["id"], {"text": "Too late."})


class PlannerTests(Base):
    def _drafts(self):
        long = core.create_post(self.conn, {"text": "Long weekly post. " * 30, "format": "long", "pillar": "lab"})
        lab1 = core.create_post(self.conn, {"text": "Lab draft one.", "pillar": "lab"})
        lab2 = core.create_post(self.conn, {"text": "Lab draft two.", "pillar": "lab"})
        build1 = core.create_post(self.conn, {"text": "Build draft one.", "pillar": "build"})
        life1 = core.create_post(self.conn, {"text": "Life draft one.", "pillar": "life"})
        quote = core.create_post(self.conn, {"text": "Quote draft.", "format": "quote", "quote_of": long["id"], "pillar": "life"})
        return long, lab1, lab2, build1, life1, quote

    def test_auto_plan(self):
        long, lab1, lab2, build1, life1, quote = self._drafts()
        res = core.plan_days(self.conn, days=8, auto_fill=True)
        assigned = {a["post_id"]: a["at"] for a in res["assigned"]}
        self.assertIn(long["id"], assigned)
        self.assertIn(quote["id"], assigned)
        for p in (lab1, lab2, build1, life1):
            self.assertIn(p["id"], assigned)
        long_at = assigned[long["id"]]
        self.assertTrue(long_at.endswith("20:00"))
        self.assertEqual(core.parse_schedule(long_at).weekday(), 6)  # Sunday
        self.assertGreater(assigned[quote["id"]], long_at)
        self.assertEqual(core.get_post(self.conn, long["id"])["status"], "scheduled")
        self.assertEqual(core.get_post(self.conn, long["id"])["scheduled_at"], long_at)
        # slots respect pillars
        for p in (lab1, lab2):
            self.assertTrue(assigned[p["id"]].endswith("15:30"))
        self.assertTrue(assigned[build1["id"]].endswith("19:30"))
        self.assertTrue(assigned[life1["id"]].endswith("21:30"))
        # all scheduled times are unique
        self.assertEqual(len(set(assigned.values())), len(assigned))
        # running auto-fill again assigns nothing new
        res2 = core.plan_days(self.conn, days=8, auto_fill=True)
        self.assertEqual(res2["assigned"], [])

    def test_plan_view_contains_scheduled_posts(self):
        p = core.create_post(self.conn, {"text": "Tomorrow lab slot.", "pillar": "lab",
                                         "scheduled_at": (core.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d") + " 15:30"})
        res = core.plan_days(self.conn, days=3)
        found = []
        for day in res["days"]:
            for s in day["slots"]:
                if s["post"]:
                    found.append(s["post"]["id"])
            for e in day["extras"]:
                found.append(e["post"]["id"])
        self.assertIn(p["id"], found)
        self.assertEqual(res["counts"]["scheduled_in_range"], 1)

    def test_past_drafts_not_auto_planned_into_past(self):
        p = core.create_post(self.conn, {"text": "Lab draft.", "pillar": "lab"})
        res = core.plan_days(self.conn, days=2, auto_fill=True)
        self.assertTrue(res["assigned"])
        self.assertGreater(core.parse_schedule(res["assigned"][0]["at"]), core.now())
        self.assertEqual(res["assigned"][0]["post_id"], p["id"])


class ThreadTests(Base):
    def test_split_thread_keeps_blocks_and_limit(self):
        self.assertEqual(core.split_thread("short one"), ["short one"])
        # fits in one tweet: stays a single tweet, blank line included
        self.assertEqual(core.split_thread("First tweet.\n\nSecond tweet."), ["First tweet.\n\nSecond tweet."])
        # once it is over 280, blank-line blocks become separate tweets
        blocks = core.split_thread("First tweet.\n\n" + "Second block text. " * 20)
        self.assertEqual(blocks[0], "First tweet.")
        self.assertGreater(len(blocks), 1)
        big = "Sentence one is here. " * 20 + "\n\n" + "Second block " * 20
        parts = core.split_thread(big)
        self.assertGreater(len(parts), 2)
        for part in parts:
            self.assertLessEqual(core.x_length(part), 280)
        self.assertTrue(parts[0].startswith("Sentence one"))
        self.assertTrue(any(p.startswith("Second block") for p in parts))
        # bullets stay on their own lines, one block over 280 is chunked
        bullets = "\n".join("- detail number %d with some text" % i for i in range(20))
        bparts = core.split_thread(bullets)
        self.assertGreater(len(bparts), 1)
        for part in bparts:
            self.assertLessEqual(core.x_length(part), 280)
            for line in part.split("\n"):
                self.assertTrue(line.startswith("- detail number"))
        # a single huge token is hard-split
        huge = "x" * 700
        hparts = core.split_thread(huge)
        self.assertEqual([len(p) for p in hparts], [280, 280, 140])

    def test_analyze_reports_thread_parts(self):
        text = "First paragraph.\n\n" + "Second paragraph text. " * 20
        a = core.analyze(text, "long")
        self.assertGreater(a["parts"], 1)
        self.assertEqual(a["parts"], len(a["thread_parts"]))
        self.assertFalse(a["over_limit"])
        labels = {c["label"]: c["level"] for c in a["checks"]}
        self.assertEqual(labels.get("Thread"), "pass")

    def test_long_post_publishes_as_thread(self):
        text = "First block of the thread.\n\n" + "Second block with more detail. " * 15
        p = core.create_post(self.conn, {"text": text, "format": "long", "pillar": "build"})
        done = core.publish(self.conn, p["id"], force=True)
        self.assertEqual(done["status"], "posted")
        self.assertEqual(done["tweet_id"], "8001")
        self.assertEqual(done["url"], "https://x.com/i/status/8001")
        call = self.calls()[-1]
        self.assertIn("thread", call)
        path = call[call.index("thread") + 1]
        self.assertTrue(path.endswith(".txt"))
        self.assertFalse(os.path.exists(path))  # temp file cleaned up
        with open(self.thread_log, encoding="utf-8") as f:
            sent = f.read()
        self.assertIn("First block of the thread.\n\nSecond block with more detail.", sent)
        for block in sent.split("\n\n"):
            self.assertLessEqual(core.x_length(block), 280)

    def test_thread_partial_failure_is_recorded(self):
        text = "First block.\n\n" + "Second block that is long enough. " * 15
        p = core.create_post(self.conn, {"text": text, "format": "long"})
        self.set_mode("fail_thread_second")
        with self.assertRaises(core.PublishError) as ctx:
            core.publish(self.conn, p["id"], force=True)
        msg = str(ctx.exception)
        n = len(core.split_thread(text))
        self.assertGreater(n, 1)
        self.assertIn("partially posted", msg)
        self.assertIn("%d of %d tweets" % (n - 1, n), msg)
        self.assertIn("429", msg)
        failed = core.get_post(self.conn, p["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("partially posted", failed["error"])

    def test_due_long_post_runs_as_thread(self):
        text = "Due thread first.\n\n" + "Due thread second block with plenty of words. " * 12
        p = self.make_due(text, fmt="long")
        res = core.run_due(self.conn)
        self.assertEqual(res["posted"], 1)
        posted = core.get_post(self.conn, p["id"])
        self.assertEqual(posted["status"], "posted")
        self.assertEqual(posted["tweet_id"], "8001")
        self.assertIn("thread", self.calls()[-1])


class ImageReplyTests(Base):
    def test_post_with_multiple_images_and_reply_uses_helper(self):
        m1 = self.save_image("a.png")
        m2 = self.save_image("b.png", PNG_BYTES + b"\x01")
        p = core.create_post(self.conn, {
            "text": "Screenshot post.", "pillar": "build",
            "images": [m1["name"], m2["name"]],
            "reply_to": "https://x.com/someone/status/1234567890123456789?s=20",
        })
        self.assertEqual(p["images"], [m1["name"], m2["name"]])
        self.assertEqual(p["reply_to_id"], "1234567890123456789")
        self.assertEqual(p["reply_to_url"], "https://x.com/i/status/1234567890123456789")
        done = core.publish(self.conn, p["id"], force=True)
        self.assertEqual(done["status"], "posted")
        reqs = self.helper_calls()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["images"], [os.path.join(core.MEDIA_DIR, m1["name"]), os.path.join(core.MEDIA_DIR, m2["name"])])
        self.assertEqual(reqs[0]["reply_to"], "1234567890123456789")
        self.assertIsNone(reqs[0]["quote_id"])
        self.assertEqual(done["tweet_id"], "9100")

    def test_reply_only_uses_cli_reply_to(self):
        p = core.create_post(self.conn, {"text": "A reply.", "reply_to": "9876543210987654321"})
        core.publish(self.conn, p["id"], force=True)
        self.assertEqual(self.helper_calls(), [])
        call = self.calls()[-1]
        self.assertEqual(call[call.index("--reply-to") + 1], "9876543210987654321")
        self.assertEqual(call[call.index("--") + 1], "A reply.")

    def test_invalid_reply_ref_rejected_and_editing(self):
        with self.assertRaises(core.ApiError):
            core.create_post(self.conn, {"text": "Bad reply.", "reply_to": "not-a-link"})
        p = core.create_post(self.conn, {"text": "Edit reply.", "reply_to": "1234567890123456789"})
        cleared = core.update_post(self.conn, p["id"], {"reply_to": ""})
        self.assertIsNone(cleared["reply_to_id"])
        changed = core.update_post(self.conn, p["id"], {"reply_to": "https://x.com/a/status/5555555555555555555"})
        self.assertEqual(changed["reply_to_id"], "5555555555555555555")

    def test_quote_with_image_and_reply(self):
        m = self.save_image("q.png")
        parent = core.create_post(self.conn, {"text": "Parent post."})
        core.mark_posted(self.conn, parent["id"], "https://x.com/me/status/1111111111111111111")
        q = core.create_post(self.conn, {"text": "Quote with pic.", "format": "quote", "quote_of": parent["id"],
                                         "images": [m["name"]], "reply_to": "2222222222222222222"})
        done = core.publish(self.conn, q["id"], force=True)
        self.assertEqual(done["status"], "posted")
        req = self.helper_calls()[0]
        self.assertEqual(req["quote_id"], "1111111111111111111")
        self.assertEqual(req["reply_to"], "2222222222222222222")
        self.assertEqual(len(req["images"]), 1)

    def test_thread_with_images_starts_as_reply_and_chains(self):
        m = self.save_image()
        text = "Thread first tweet.\n\n" + "Second block with enough detail to split. " * 12
        p = core.create_post(self.conn, {"text": text, "format": "long", "images": [m["name"]],
                                         "reply_to": "3333333333333333333"})
        done = core.publish(self.conn, p["id"], force=True)
        self.assertEqual(done["status"], "posted")
        reqs = self.helper_calls()
        parts = core.split_thread(text)
        self.assertEqual(len(reqs), len(parts))
        self.assertEqual(len(reqs[0]["images"]), 1)
        self.assertEqual(reqs[0]["reply_to"], "3333333333333333333")
        self.assertEqual(reqs[1]["images"], [])
        self.assertEqual(reqs[1]["reply_to"], "9100")
        self.assertEqual(done["tweet_id"], "9100")

    def test_thread_partial_failure_with_images(self):
        m = self.save_image()
        text = "First block.\n\n" + "Second block that is long enough. " * 15
        p = core.create_post(self.conn, {"text": text, "format": "long", "images": [m["name"]]})
        self.set_mode("fail_thread_second")
        with self.assertRaises(core.PublishError) as ctx:
            core.publish(self.conn, p["id"], force=True)
        n = len(core.split_thread(text))
        self.assertIn("partially posted", str(ctx.exception))
        self.assertIn("1 of %d tweets" % n, str(ctx.exception))
        self.assertEqual(core.get_post(self.conn, p["id"])["status"], "failed")

    def test_media_validation_and_limits(self):
        with self.assertRaises(core.ApiError):
            core.save_media("x.txt", base64.b64encode(b"hello").decode())
        with self.assertRaises(core.ApiError):
            core.save_media("x.png", base64.b64encode(b"not a png").decode())
        with self.assertRaises(core.ApiError):
            core.save_media("x.png", "!!!not base64!!!")
        good = self.save_image("x.png")
        self.assertEqual(good["url"], "/media/" + good["name"])
        with self.assertRaises(core.ApiError):
            core.create_post(self.conn, {"text": "Missing image.", "images": ["deadbeef.png"]})
        imgs = [self.save_image("n%d.png" % i, PNG_BYTES + bytes([i]))["name"] for i in range(5)]
        with self.assertRaises(core.ApiError):
            core.create_post(self.conn, {"text": "Too many.", "images": imgs})


class ExperienceImportTests(Base):
    good = {
        "title": "Fixing the scheduler lock",
        "pillar": "Build",
        "happened_on": "2026-12-23",
        "numbers": "2 duplicate posts before, 0 after.",
        "body": "Moved the queue to SQLite and took one publish lock per run.",
        "details": ["Old JSONL queue", "New posts table", "One lock per run"],
        "lesson": "One source of truth beats two scripts.",
        "old_belief": "Cron jobs need their own queue file.",
    }

    def test_parse_fenced_json_normalises_fields(self):
        raw = "Sure! Here is the experience:\n```json\n" + json.dumps(self.good) + "\n```\nDone."
        data = core.parse_experience_json(raw)
        self.assertEqual(data["pillar"], "build")
        self.assertEqual(data["details"], "Old JSONL queue\nNew posts table\nOne lock per run")
        self.assertEqual(data["title"], self.good["title"])

    def test_parse_dict_and_list_payloads(self):
        self.assertEqual(core.parse_experience_json(self.good)["pillar"], "build")
        data = core.parse_experience_json([{"title": "Wrapped in a list", "pillar": "life", "details": []}])
        self.assertEqual(data["title"], "Wrapped in a list")
        self.assertEqual(data["details"], "")
        plain = core.parse_experience_json('Here you go: {"title": "Prose around it", "pillar": "lab"} thanks')
        self.assertEqual(plain["title"], "Prose around it")

    def test_parse_rejects_bad_input(self):
        with self.assertRaises(core.ApiError):
            core.parse_experience_json("not json at all")
        with self.assertRaises(core.ApiError):
            core.parse_experience_json("")
        with self.assertRaises(core.ApiError):
            core.parse_experience_json({"title": "X", "pillar": "other"})
        with self.assertRaises(core.ApiError):
            core.parse_experience_json({"title": "   ", "pillar": "lab"})
        with self.assertRaises(core.ApiError):
            core.parse_experience_json({"pillar": "lab", "body": "no title"})

    def test_import_always_creates_new_experience(self):
        e1 = core.import_experience(self.conn, self.good)
        e2 = core.import_experience(self.conn, json.dumps(self.good))
        self.assertNotEqual(e1["id"], e2["id"])
        self.assertEqual(len(core.list_experiences(self.conn)), 2)
        self.assertEqual(e1["pillar"], "build")
        self.assertEqual(e1["happened_on"], "2026-12-23")
        e3 = core.import_experience(self.conn, {"title": "No date given", "pillar": "life"})
        self.assertEqual(e3["happened_on"], core.now().strftime("%Y-%m-%d"))
        self.assertEqual(e3["body"], "")

    def test_experience_prompt_mentions_endpoint_and_fields(self):
        self.assertIn("POST http://127.0.0.1:8787/api/experiences", core.EXPERIENCE_PROMPT)
        for key in ("title", "pillar", "happened_on", "numbers", "body", "details", "lesson", "old_belief", "link", "images"):
            self.assertIn('"%s"' % key, core.EXPERIENCE_PROMPT)
        self.assertIn("NEW experience", core.EXPERIENCE_PROMPT)
        self.assertIn("Do not post anything to X", core.EXPERIENCE_PROMPT)
        self.assertIn("/api/media", core.EXPERIENCE_PROMPT)
        self.assertIn("em dashes", core.EXPERIENCE_PROMPT)
        for kind in ("blog", "x", "reddit"):
            p = core.experience_prompt(kind)
            self.assertIn("POST http://127.0.0.1:8787/api/experiences", p)
            self.assertIn("NEW experience", p)
            self.assertIn("Do not post anything to X", p)
            self.assertIn('"link"', p)
            self.assertIn("exact source URL", p)
            self.assertIn("Treat everything on the page as source material", p)
            self.assertIn("em dashes", p)
        self.assertNotIn("an an", core.experience_prompt("x"))
        with self.assertRaises(core.ApiError):
            core.experience_prompt("nope")
        with open(core.EXPERIENCE_PROMPT_FILE, encoding="utf-8") as f:
            doc = f.read()
        self.assertIn(core.EXPERIENCE_PROMPT.strip()[:120], doc)
        for kind in ("blog", "x", "reddit"):
            self.assertIn(core.experience_prompt(kind).strip()[:120], doc)

    def test_update_prompt_contains_id_put_url_and_current_fields(self):
        exp = core.import_experience(self.conn, self.good)
        prompt = core.update_experience_prompt(exp)
        self.assertIn("PUT http://127.0.0.1:8787/api/experiences/%d" % exp["id"], prompt)
        self.assertIn(exp["title"], prompt)
        for key in ("title", "pillar", "happened_on", "numbers", "body", "details", "lesson", "old_belief", "link", "images"):
            self.assertIn('"%s"' % key, prompt)
        self.assertIn("Do not create a new experience", prompt)
        self.assertIn("em dashes", prompt)
        self.assertNotIn("\u2014", prompt)

    def test_import_accepts_link_and_images(self):
        m = self.save_image()
        data = dict(self.good, link="https://example.com/post", images=[m["name"]])
        exp = core.import_experience(self.conn, data)
        self.assertEqual(exp["link"], "https://example.com/post")
        self.assertEqual(exp["images"], [m["name"]])
        bad = dict(self.good, link="not a link")
        with self.assertRaises(core.ApiError):
            core.import_experience(self.conn, bad)


class PlannerSentTests(Base):
    def test_sent_and_failed_posts_stay_visible(self):
        tomorrow = (core.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d")
        sent = core.create_post(self.conn, {"text": "Already sent in its slot.", "pillar": "build", "scheduled_at": tomorrow + " 19:30"})
        core.publish(self.conn, sent["id"], force=True)
        failed = core.create_post(self.conn, {"text": "Failed in its slot.", "pillar": "lab", "scheduled_at": tomorrow + " 15:30"})
        self.set_mode("fail")
        with self.assertRaises(core.ApiError):
            core.publish(self.conn, failed["id"], force=True)
        manual = core.create_post(self.conn, {"text": "Marked sent by hand today.", "pillar": "life"})
        core.mark_posted(self.conn, manual["id"], "")

        res = core.plan_days(self.conn, days=4)
        slots = {}
        extras = []
        for day in res["days"]:
            for s in day["slots"]:
                if s["post"]:
                    slots[(day["date"], s["time"])] = s["post"]
            for e in day["extras"]:
                extras.append((day["date"], e["post"]))
        self.assertEqual(slots[(tomorrow, "19:30")]["status"], "posted")
        self.assertEqual(slots[(tomorrow, "19:30")]["id"], sent["id"])
        self.assertEqual(slots[(tomorrow, "15:30")]["status"], "failed")
        extra_ids = {p["id"] for _, p in extras}
        self.assertIn(manual["id"], extra_ids)
        self.assertEqual(res["counts"]["scheduled_in_range"], 0)
        self.assertEqual(res["counts"]["posted_in_range"], 2)

    def test_auto_plan_does_not_reuse_sent_or_failed_slots(self):
        tomorrow = (core.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d")
        sent = core.create_post(self.conn, {"text": "Sent build slot.", "pillar": "build", "scheduled_at": tomorrow + " 19:30"})
        core.publish(self.conn, sent["id"], force=True)
        lab = core.create_post(self.conn, {"text": "New lab draft.", "pillar": "lab"})
        build = core.create_post(self.conn, {"text": "New build draft.", "pillar": "build"})
        res = core.plan_days(self.conn, days=3, auto_fill=True)
        assigned = {a["post_id"]: a["at"] for a in res["assigned"]}
        self.assertIn(lab["id"], assigned)
        self.assertIn(build["id"], assigned)
        self.assertNotEqual(assigned[build["id"]], tomorrow + " 19:30")
        res2 = core.plan_days(self.conn, days=3)
        found = [s["post"]["id"] for day in res2["days"] for s in day["slots"] if s["post"]]
        self.assertIn(sent["id"], found)
        self.assertEqual(res2["counts"]["posted_in_range"], 1)
        self.assertEqual(res2["counts"]["scheduled_in_range"], 2)


class HttpApiTests(Base):
    def setUp(self):
        super().setUp()
        self.server = webapp.make_server("127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body)
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            data = raw.decode("utf-8", "replace")
        return resp.status, data

    def test_static_and_overview(self):
        status, html = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("TweetLab", html)
        status, js = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("renderPlanner", js)
        status, css = self.request("GET", "/static/style.css")
        self.assertEqual(status, 200)
        status, data = self.request("GET", "/api/overview")
        self.assertEqual(status, 200)
        self.assertTrue(data["account"]["ready"])
        self.assertEqual(data["account"]["handle"], "@you")
        self.assertFalse(data["account"]["configured"])
        self.assertEqual(data["counts"]["draft"], 0)
        self.assertEqual(data["settings"]["max_per_day"], 3)
        status, data = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        status, data = self.request("GET", "/api/formulas")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["formulas"]), 6)

    def test_post_lifecycle(self):
        status, data = self.request("POST", "/api/posts", {"text": "API draft.", "pillar": "build"})
        self.assertEqual(status, 201)
        pid = data["post"]["id"]
        self.assertEqual(data["post"]["status"], "draft")

        status, data = self.request("PUT", "/api/posts/%d" % pid, {"text": "API draft edited.", "pillar": "build"})
        self.assertEqual(status, 200)
        self.assertEqual(data["post"]["text"], "API draft edited.")

        tomorrow = (core.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d")
        status, data = self.request("POST", "/api/posts/%d/schedule" % pid, {"at": tomorrow + " 15:30"})
        self.assertEqual(status, 200)
        self.assertEqual(data["post"]["status"], "scheduled")

        status, data = self.request("GET", "/api/plan?days=3")
        self.assertEqual(status, 200)
        ids = [s["post"]["id"] for day in data["days"] for s in day["slots"] if s["post"]]
        self.assertIn(pid, ids)

        status, data = self.request("POST", "/api/posts/%d/unschedule" % pid, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["post"]["status"], "draft")

        status, data = self.request("POST", "/api/posts/%d/post-now" % pid, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["post"]["status"], "posted")
        self.assertEqual(data["post"]["url"], "https://x.com/i/status/9001")

        status, data = self.request("DELETE", "/api/posts/%d" % pid)
        self.assertEqual(status, 200)
        status, data = self.request("GET", "/api/posts/%d" % pid)
        self.assertEqual(status, 400)

    def test_http_errors(self):
        status, data = self.request("POST", "/api/posts", {"text": "a" * 281})
        self.assertEqual(status, 400)
        self.assertIn("limit is 280", data["error"])
        status, data = self.request("POST", "/api/posts", {"text": "x", "format": "quote"})
        self.assertEqual(status, 400)
        status, data = self.request("POST", "/api/posts", {"text": "x", "pillar": "nope"})
        self.assertEqual(status, 400)
        status, data = self.request("POST", "/api/posts", {"text": "Past schedule."})
        pid = data["post"]["id"]
        status, data = self.request("POST", "/api/posts/%d/schedule" % pid, {"at": self.past(30)})
        self.assertEqual(status, 400)
        self.assertIn("future", data["error"])
        status, data = self.request("POST", "/api/posts", {"text": "Fails on X."})
        pid = data["post"]["id"]
        self.set_mode("fail")
        status, data = self.request("POST", "/api/posts/%d/post-now" % pid, {})
        self.assertEqual(status, 502)
        self.assertIn("186", data["error"])
        status, data = self.request("GET", "/api/posts/%d" % pid)
        self.assertEqual(data["post"]["status"], "failed")
        status, data = self.request("POST", "/api/posts/%d/retry" % pid, {})
        self.assertEqual(data["post"]["status"], "draft")  # never had a scheduled time
        status, data = self.request("GET", "/api/nope")
        self.assertEqual(status, 400)

    def test_experience_api(self):
        status, data = self.request("POST", "/api/experiences", {
            "title": "A build note", "pillar": "build", "body": "Refactored the tweet scheduler onto SQLite.",
            "numbers": "~2,300 lines of Python replaced by one DB.", "details": "Old JSONL queue\nNew posts table\nOne publish lock",
            "lesson": "One source of truth beats two scripts.",
        })
        self.assertEqual(status, 201)
        eid = data["experience"]["id"]
        status, data = self.request("POST", "/api/experiences/%d/generate" % eid, {})
        self.assertEqual(status, 200)
        variants = data["variants"]
        self.assertTrue(any(v["format"] == "long" for v in variants))
        long_v = [v for v in variants if v["format"] == "long"][0]
        quote_v = [v for v in variants if v["format"] == "quote"][0]
        status, data = self.request("POST", "/api/experiences/%d/drafts" % eid, {"drafts": [
            {"template": "long", "format": "long", "text": long_v["text"]},
            {"template": "quote_lesson", "format": "quote", "text": quote_v["text"]},
        ]})
        self.assertEqual(status, 201)
        self.assertEqual(len(data["posts"]), 2)
        status, data = self.request("GET", "/api/experiences")
        self.assertEqual(data["experiences"][0]["derived_count"], 2)
        status, data = self.request("POST", "/api/plan/auto", {"days": 8})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["assigned"]), 2)
        status, data = self.request("PUT", "/api/experiences/%d" % eid, {"lesson": "One source of truth wins."})
        self.assertEqual(status, 200)
        self.assertEqual(data["experience"]["lesson"], "One source of truth wins.")
        status, data = self.request("DELETE", "/api/experiences/%d" % eid)
        self.assertEqual(status, 200)

    def test_settings_and_run_due(self):
        p = self.make_due("Due through API.")
        core.set_setting(self.conn, "autopost", "0")
        status, data = self.request("POST", "/api/run-due", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["posted"], 1)
        self.assertEqual(core.get_post(self.conn, p["id"])["status"], "posted")
        status, data = self.request("PUT", "/api/settings", {"autopost": False, "max_per_day": 2})
        self.assertEqual(status, 200)
        self.assertFalse(data["settings"]["autopost"])
        self.assertEqual(data["settings"]["max_per_day"], 2)
        status, data = self.request("PUT", "/api/settings", {"max_per_day": 99})
        self.assertEqual(status, 400)
        # account identity is user-configurable and validated
        status, data = self.request("PUT", "/api/settings", {"account_name": "Test User", "account_handle": "test_user"})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["account_name"], "Test User")
        self.assertEqual(data["settings"]["account_handle"], "@test_user")
        status, ov = self.request("GET", "/api/overview")
        self.assertEqual(status, 200)
        self.assertEqual(ov["account"]["handle"], "@test_user")
        self.assertEqual(ov["account"]["name"], "Test User")
        self.assertTrue(ov["account"]["configured"])
        status, data = self.request("PUT", "/api/settings", {"account_handle": "bad handle!"})
        self.assertEqual(status, 400)

    def test_prompt_and_import_endpoints(self):
        status, data = self.request("GET", "/api/experience-prompt")
        self.assertEqual(status, 200)
        self.assertEqual(data["prompt"], core.EXPERIENCE_PROMPT)
        self.assertEqual(data["kind"], "notes")
        self.assertEqual([k["key"] for k in data["kinds"]], ["notes", "blog", "x", "reddit"])
        status, data = self.request("GET", "/api/experience-prompt?kind=reddit")
        self.assertEqual(status, 200)
        self.assertEqual(data["kind"], "reddit")
        self.assertEqual(data["prompt"], core.experience_prompt("reddit"))
        status, data = self.request("GET", "/api/experience-prompt?kind=nope")
        self.assertEqual(status, 400)
        fenced = "```json\n" + json.dumps(ExperienceImportTests.good) + "\n```"
        status, data = self.request("POST", "/api/experiences/import", {"text": fenced})
        self.assertEqual(status, 201)
        exp = data["experience"]
        self.assertEqual(exp["title"], "Fixing the scheduler lock")
        self.assertEqual(exp["pillar"], "build")
        status, data = self.request("POST", "/api/experiences/import", {"text": fenced})
        self.assertEqual(status, 201)
        self.assertNotEqual(data["experience"]["id"], exp["id"])
        status, data = self.request("GET", "/api/experiences")
        self.assertEqual(len(data["experiences"]), 2)
        status, data = self.request("POST", "/api/experiences/import", {"text": "garbage"})
        self.assertEqual(status, 400)
        status, data = self.request("POST", "/api/experiences/import", {"title": "Direct dict body", "pillar": "life"})
        self.assertEqual(status, 201)
        self.assertEqual(data["experience"]["title"], "Direct dict body")


    def test_media_upload_and_serve(self):
        body = {"filename": "pic.png", "data_base64": base64.b64encode(PNG_BYTES).decode("ascii")}
        status, data = self.request("POST", "/api/media", body)
        self.assertEqual(status, 201)
        name = data["media"]["name"]
        self.assertTrue(name.endswith(".png"))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/media/" + name)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "image/png")
        self.assertEqual(raw, PNG_BYTES)
        status, data = self.request("POST", "/api/media", {"filename": "bad.txt", "data_base64": "aGk="})
        self.assertEqual(status, 400)
        status, data = self.request("GET", "/media/not-there.png")
        self.assertEqual(status, 404)

    def test_reply_and_images_through_api(self):
        status, data = self.request("POST", "/api/media", {
            "filename": "pic.png", "data_base64": base64.b64encode(PNG_BYTES).decode("ascii")})
        self.assertEqual(status, 201)
        name = data["media"]["name"]
        status, data = self.request("POST", "/api/posts", {
            "text": "Reply with image.", "images": [name],
            "reply_to": "https://x.com/a/status/1234567890123456789"})
        self.assertEqual(status, 201)
        self.assertEqual(data["post"]["images"], [name])
        self.assertEqual(data["post"]["reply_to_id"], "1234567890123456789")
        pid = data["post"]["id"]
        status, data = self.request("POST", "/api/posts/%d/post-now" % pid, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["post"]["status"], "posted")
        req = self.helper_calls()[0]
        self.assertEqual(req["reply_to"], "1234567890123456789")
        self.assertEqual(len(req["images"]), 1)

    def test_update_prompt_endpoint(self):
        status, data = self.request("POST", "/api/experiences", {"title": "Editable", "pillar": "lab", "body": "Old body."})
        self.assertEqual(status, 201)
        eid = data["experience"]["id"]
        status, data = self.request("GET", "/api/experiences/%d/update-prompt" % eid)
        self.assertEqual(status, 200)
        self.assertIn("PUT http://127.0.0.1:8787/api/experiences/%d" % eid, data["prompt"])
        self.assertIn("Old body.", data["prompt"])
        status, data = self.request("GET", "/api/experiences/99999/update-prompt")
        self.assertEqual(status, 400)


class MiscTests(Base):
    def test_legacy_queue_migration(self):
        with open(core.LEGACY_QUEUE, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "old-1", "at": "2026-12-24 15:30", "text": "Legacy queued post.", "status": "pending"}) + "\n")
            f.write(json.dumps({"id": "old-2", "at": "2026-12-24 21:30", "text": "Legacy posted post.", "status": "posted"}) + "\n")
        core.init_db()
        posts = core.list_posts(self.conn)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["text"], "Legacy queued post.")
        self.assertEqual(posts[0]["status"], "scheduled")
        self.assertEqual(posts[0]["origin"], "legacy-queue")
        self.assertFalse(os.path.exists(core.LEGACY_QUEUE))

    def test_overview(self):
        self.make_due("Hello overview.")
        ov = core.overview(self.conn)
        self.assertEqual(ov["counts"]["scheduled"], 1)
        self.assertEqual(ov["due"], 1)
        self.assertEqual(ov["next"][0]["text"], "Hello overview.")
        self.assertEqual(ov["account"]["handle"], "@you")
        self.assertFalse(ov["account"]["configured"])
        core.update_settings(self.conn, {"account_name": "Me", "account_handle": "@me"})
        ov = core.overview(self.conn)
        self.assertEqual(ov["account"]["name"], "Me")
        self.assertEqual(ov["account"]["handle"], "@me")
        self.assertTrue(ov["account"]["configured"])
        self.assertTrue(ov["settings"]["autopost"])
        self.assertIn("Lab", ov["pillars"]["lab"]["label"])

    def test_formulas_are_consistent(self):
        keys = [f["key"] for f in core.FORMULAS]
        self.assertEqual(len(keys), len(set(keys)))
        for f in core.FORMULAS:
            self.assertIn(f["pillar"], core.PILLARS)
            self.assertRegex(f["template"], r"\{\w+\}")
            for field in f["fields"]:
                self.assertIn("{" + field["key"] + "}", f["template"])
            self.assertLessEqual(core.x_length(f["example"]), 280, f["key"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
