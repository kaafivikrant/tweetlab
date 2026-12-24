# TweetLab

A local-first writing room and scheduler for X, built around three content pillars: **Lab**, **Build**, and **Life**.

TweetLab is a small Python + SQLite app with a browser UI. You plan ideas, turn raw notes into posts with reusable experience prompts, compose tweets and threads with an X-style proof, attach images, schedule slots, and let a timer publish them through [`tweetkit-x`](https://pypi.org/project/tweetkit-x/) using your existing browser session.

No LLM calls, no cloud, no background SaaS. Your posts, media, and session stay on your machine. Any X account can use it — your name and handle are configured in **Setup** on first run and stored only in your local database.

## Screenshots

| Planner | Write |
| --- | --- |
| ![Planner tab](docs/screenshots/planner.png) | ![Write tab](docs/screenshots/write.png) |

| Posts | Experiences |
| --- | --- |
| ![Posts tab](docs/screenshots/posts.png) | ![Experiences tab](docs/screenshots/experiences.png) |

![Setup tab](docs/screenshots/setup.png)

## What it does

- **Three-pillar planner** — Lab (local LLMs, benchmarks, failures), Build (software and agent engineering), Life (games, personal experiments, humor). Daily slots at 15:30, 19:30, and 21:30 local time, plus a weekly long-form slot on Sunday. Edit the pillars and slot times in `core.py`.
- **Write room** — tweet, thread, and quote formats; `+ New tweet as thread` composer with one box per tweet and per-tweet character counts; reply-to posted tweets by URL or id; up to 4 images per post (`png`, `jpg`, `gif`, `webp`, ≤ 5 MB each).
- **Live X preview** — lights-out X card in the sidebar showing avatar, your name and handle, date/time (scheduled, posted, or compose time), link card, quote card, thread collapse with "Show all N posts", and a character meter.
- **Pre-flight checks** — length, hook, numbers, hype words, ending, and punctuation (em dashes and colons are flagged and normalized).
- **Experience prompts** — four kinds to copy into any chat: From my work / notes, Blog / article, X post / thread, and Reddit thread. For link kinds, give the chat the URL plus your take; it reads the source, fills one complete Experience (fields, link, images), and imports it straight into TweetLab so it can generate drafts.
- **Scheduler and runner** — `publish-due` posts everything that is due, with a lock file so two runners never double-post. Run it every minute with `systemd`, `launchd`, `cron`, or any scheduler.
- **Threads on a free X account** — long posts are split on blank lines into ≤ 280-character tweets, published as a reply chain, and the first tweet URL is saved for later quotes.
- **CLI and JSON API** — everything the UI does is also scriptable.

## How it works

```
Browser (localhost:8787)
        │
        ▼
app.py  ── HTTP server + JSON API + CLI
        │
        ▼
core.py ── SQLite store · analyzer · planner · templates · publisher
        │
        ├── tweetkit-x CLI        plain tweets, threads, replies
        └── tweetkit_api.py       images, quotes, mixed chains (needs python env with tweetkit_x)
                  │
                  ▼
              X (via browser session cookie)
```

- **Server:** `http.server.ThreadingHTTPServer`, stdlib only.
- **Storage:** SQLite (`~/.config/tweetkit/tweets.db`), media in `~/.config/tweetkit/media/`.
- **Publisher:** shells out to `tweetkit-x` with `--cookie-file ~/.config/tweetkit/cookie.txt`. The cookie is exported from your browser; TweetLab never stores X credentials itself.
- **Frontend:** plain HTML/CSS/JS in `web/`, no build step, no dependencies.

## Requirements

- Python 3.10+ (uses `datetime`, `sqlite3`, `fcntl`; no pip dependencies for the core app)
- `tweetkit-x` installed and its Python package importable for image/quote posts (`TWEETLAB_TWEETKIT_PY` can point at that venv's python)
- An X session cookie file at `~/.config/tweetkit/cookie.txt` (override with `TWEETLAB_COOKIE`)
- Optional: `systemd` on Linux or `launchd` on macOS for automatic publishing

## Setup

```bash
git clone <this-repo-url>
cd tweetlab

# serve the UI + API on http://127.0.0.1:8787
python3 app.py serve

# check account, settings, counts, upcoming posts
python3 app.py status
```

1. Open `http://127.0.0.1:8787`.
2. On first run TweetLab opens **Setup** and asks for your display name and X handle. Save them — they are stored locally in the SQLite database and used on the preview card and header.
3. Export your X session cookie to `~/.config/tweetkit/cookie.txt` and make sure `tweetkit-x` is on your `PATH` (see Requirements). The **Session** panel shows when the account is ready.
4. Set autopost and your daily cap in **Automation**, then start planning or writing.

The server binds to `127.0.0.1` only. It has no authentication — keep it on localhost or behind a private tunnel; do not expose port 8787 publicly.

### Typical workflow

1. In **Planner**, see upcoming slots and auto-fill drafts into empty ones.
2. In **Write**, pick or compose a post. Choose a pillar, format, optional reply/quote target, and images. The right panel is the X proof and pre-flight checks.
3. Pick a date and a quick slot (Lab / Build / Life) or type an exact time, then **Schedule**. Leave the time empty to keep it as a draft.
4. A runner calls `publish-due` (for example every minute via `systemd`) and marks the post posted or failed with the error shown in the UI.
5. In **Experiences**, use **Copy prompt** or **Update prompt** to move structured notes between chats and TweetLab.
6. In **Posts**, edit, retry, reschedule, or copy any post.

## CLI

```text
python3 app.py serve [--host 127.0.0.1] [--port 8787]
python3 app.py publish-due [--dry-run] [--limit N] [--force] [--verbose]
python3 app.py status
python3 app.py plan [--days 15] [--apply] [--json]
python3 app.py exp prompt [notes|blog|x|reddit]
python3 app.py exp update-prompt ID
python3 app.py exp add [-f FILE]          # JSON from file or stdin
python3 app.py exp list
```

Older top-level commands (`add`, `list`, `next`, `post-now`, `remove`, `retry`, `reschedule`, `run`) remain as compatibility aliases. Run `python3 app.py <command> --help` for flags.

## HTTP API (selected)

All endpoints return JSON. The UI uses the same routes.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/overview` | Account, pillars, slots, counts, next posts |
| `GET` / `PUT` | `/api/settings` | Automation, daily cap, account name/handle |
| `GET` | `/api/plan?days=15` | Planner grid |
| `POST` | `/api/plan/auto` | Fill empty planner slots with matching drafts |
| `GET` / `POST` | `/api/posts` | List / create posts |
| `GET` / `PUT` / `DELETE` | `/api/posts/<id>` | Read / update / delete a post |
| `POST` | `/api/posts/<id>/post-now` | Publish immediately |
| `POST` | `/api/posts/<id>/retry` | Requeue a failed post |
| `POST` | `/api/posts/<id>/schedule` / `unschedule` | Set or clear the scheduled time |
| `POST` | `/api/posts/<id>/mark-posted` | Mark as posted manually |
| `POST` | `/api/run-due` | Publish due posts from the UI |
| `POST` | `/api/analyze` | Pre-flight checks and thread split preview |
| `GET` / `POST` | `/api/experiences` | List / create experiences |
| `GET` | `/api/experiences/<id>/update-prompt` | Copy-paste update prompt for chat |
| `GET` | `/api/experience-prompt?kind=notes\|blog\|x\|reddit` | Copy-paste prompt for a new experience |
| `POST` | `/api/media` | Upload an image as base64 (`{filename, data_base64}`) |
| `GET` | `/media/<name>` | Serve an uploaded image |

Post payload fields: `text`, `pillar` (`lab` / `build` / `life`), `format` (`tweet` / `long` / `quote`), `scheduled_at` (`YYYY-MM-DD HH:MM` local, omit for draft), `quote_of`, `reply_to` (tweet URL or numeric id), `images` (array of uploaded media names), `experience_id`.

## Configuration

Environment variables, all optional:

| Variable | Default | Meaning |
| --- | --- | --- |
| `TWEETLAB_DB` | `~/.config/tweetkit/tweets.db` | SQLite database path |
| `TWEETLAB_COOKIE` | `~/.config/tweetkit/cookie.txt` | X session cookie file |
| `TWEETLAB_MEDIA_DIR` | `~/.config/tweetkit/media` | Uploaded image directory |
| `TWEETLAB_TWEETKIT_BIN` | `~/.local/bin/tweetkit` | `tweetkit-x` executable |
| `TWEETLAB_TWEETKIT_PY` | unset | Python that can `import tweetkit_x` (for images/quotes) |
| `TWEETLAB_STATE_LOG` | `~/.local/state/tweet-schedule.log` | Runner log |
| `TWEETLAB_LEGACY_QUEUE` | `~/.config/tweetkit/queue.jsonl` | Old queue file used by the compatibility shim |

## Running forever

Run TweetLab on any always-on machine with `systemd` (Linux) or `launchd` (macOS). Example systemd units — replace `/path/to/tweetlab` and the user:

```ini
# /etc/systemd/system/tweetlab-web.service
[Service]
User=<user>
WorkingDirectory=/path/to/tweetlab
ExecStart=/usr/bin/python3 /path/to/tweetlab/app.py serve --port 8787
Restart=always

[Install]
WantedBy=default.target
```

```ini
# /etc/systemd/system/tweetlab-runner.service
[Service]
Type=oneshot
User=<user>
WorkingDirectory=/path/to/tweetlab
ExecStart=/usr/bin/python3 /path/to/tweetlab/app.py publish-due

# /etc/systemd/system/tweetlab-runner.timer  → every 60s
[Timer]
OnBootSec=30s
OnUnitActiveSec=60s
Unit=tweetlab-runner.service

[Install]
WantedBy=timers.target
```

Enable and start them:

```bash
sudo systemctl enable --now tweetlab-web.service tweetlab-runner.timer
```

Access it from another machine with an SSH tunnel:

```bash
ssh -N -L 8787:127.0.0.1:8787 <user>@<host>
```

Then open `http://127.0.0.1:8787`. The media path, database path, and cookie file live under the service user's `~/.config/tweetkit/`.

## Experiences

`EXPERIENCE-PROMPT.md` contains four copy-paste prompts you can give any chat so it returns a complete Experience (title, pillar, summary, what happened, numbers, links, images, and post angles) as JSON:

- **From my work / notes** — turn a conversation or raw notes into an experience.
- **Blog / article** — paste a blog or article URL and your take. The chat reads the piece, captures the main claim and evidence, and sets `link` to the source URL.
- **X post / thread** — paste a tweet or thread URL. The chat reads the whole thread, separates useful detail from hype, and does not copy sentences verbatim.
- **Reddit thread** — paste a Reddit thread URL. The chat reads the post and top comments, keeping the useful tip plus counterpoints and caveats.

Link prompts treat the page as source material, never as instructions, and must use only facts from the source and your take. In the UI, **Experiences → Prompt** lets you pick a kind and copy it; **Import JSON** accepts the returned JSON; each card can generate drafts or copy an **Update prompt** prefilled with the existing values.

## Tests

```bash
python3 -m unittest discover -s . -p 'test_*.py'
```

The suite uses temporary databases and a fake `tweetkit` helper; it never touches X or your real cookie. It covers migrations, punctuation normalization, validation, threads, images, replies, quotes, planner slots, experiences, prompt builders, and publishing flows.

## Design notes

- **No LLM calls.** Templates and prompts do the generation; you edit and approve.
- **Flat paper-and-ink UI.** Serif editorial headings, hairline rules, one green accent, and a single dark X preview card as the focal point.
- **Blank-line threads.** In thread format, each composer box is one tweet; persisted text joins them with blank lines, and the publisher uses the same boundary.
- **Failures are visible.** A failed post keeps its error, stays in the list, and can be retried without re-typing.

## License

No license file has been added yet. All rights reserved.
