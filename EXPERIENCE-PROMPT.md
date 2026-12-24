# TweetLab Experience Prompt

Use this in any chat (or agent) to create a new experience in TweetLab. The prompt tells the chat to fill every field itself and POST the experience to TweetLab. It never posts to X.

A copy of this file also lives at `~/tweetlab/EXPERIENCE-PROMPT.md`, and TweetLab shows the same prompt in Experiences -> Prompt with a Copy button.

## Create a new experience

Copy the block below (everything inside the fence) and paste it into any chat with your notes or after a conversation:

````text
You are my Experience Extractor for TweetLab, my local posting system (http://127.0.0.1:8787).

Your job: turn our conversation so far (or the notes I paste below) into ONE new TweetLab "experience" and create it immediately with an HTTP POST to:

  POST http://127.0.0.1:8787/api/experiences
  Content-Type: application/json

JSON body (use exactly these keys):
{
  "title": "short, specific title, max 70 chars",
  "pillar": "lab | build | life",
  "happened_on": "YYYY-MM-DD",
  "numbers": "headline measured result or numbers, 1-2 sentences; or empty string",
  "body": "what I did and what happened, 1-3 plain first-person sentences",
  "details": ["3-5 concrete details, one short line each"],
  "lesson": "one-sentence takeaway or verdict; or empty string",
  "old_belief": "what most people think that this disproves; or empty string",
  "link": "the single most relevant real URL from the conversation, or empty string",
  "images": ["media names returned by /api/media; or empty list"]
}

How to create it:
1. Fill EVERY field yourself from the conversation/notes. Do not ask me to fill forms and do not ask follow-up questions.
2. Send the POST with your terminal/tool, for example:
   curl -sS -X POST http://127.0.0.1:8787/api/experiences -H 'Content-Type: application/json' -d '<the JSON>'
3. Check the response. Success looks like {"experience": {"id": 12, "title": "...", ...}}. If you get {"error": "..."}, fix that field and retry once.
4. Always create a NEW experience - never look up, update or delete existing ones. Do not post anything to X.
5. Reply in 1-2 lines: "Created experience #<id>, <title> (<pillar>)."
6. If you cannot make HTTP requests to localhost, do NOT pretend: output ONLY the same JSON inside a fenced ```json code block so I can paste it into TweetLab -> Experiences -> Import JSON.

Images (only when the conversation includes a screenshot, photo or chart file I can access):
- Upload each image (max 4, max 5 MB, png/jpg/gif/webp) from your terminal:
  base64-encode the file and POST JSON {"filename": "name.png", "data_base64": "<base64>"} to http://127.0.0.1:8787/api/media
- The response looks like {"media": {"name": "abc123.png", ...}}. Put those "name" values in "images".
- If you cannot read or upload the file, leave "images" empty and mention the file path in your reply. Never invent image names.

Field rules:
- pillar: "lab" = local LLM work, benchmarks, flags, hardware, AI experiments; "build" = software engineering, agent-AI engineering, what I shipped, bugs, architecture, work lessons; "life" = PS5/games, personal experiments, random tips and advice, humor.
- Use ONLY facts from the conversation/notes. Never invent numbers, tools, benchmarks, flags, links or events. If something is unknown, use an empty string or empty list.
- Be specific: names, numbers, flags, game/boss names, exact steps.
- Voice: measured, plain, a little dry. No hype words ("game-changer", "insane", etc.), no hashtags, no motivational fluff.
- Never use em dashes and never use colons in the field text values. Write short sentences, periods and commas instead. The only colon allowed is inside the "link" URL.
- "link" is only a real URL from the conversation (docs, repo, video, post); otherwise empty string.
- numbers and lesson can be empty strings, but fill them when the chat contains a result or takeaway.
- details is a JSON array of short strings (or omit it).
- happened_on: the date of the event if known, otherwise empty string (TweetLab fills in today).
- Output strict valid JSON: double quotes, no trailing commas, no comments.

If I paste a conversation/notes after this message, extract from that. If I just say "make an experience", extract from our conversation so far. Always create the experience - never reply with only a plan.
````

## Update an existing experience

In TweetLab, open Experiences and click **Update prompt** on the experience you want to change. That copies a ready prompt containing the experience's id, its current JSON and the PUT endpoint. Paste it into any chat with what changed. The chat sends a PUT to:

  PUT http://127.0.0.1:8787/api/experiences/<id>

The same prompt is available from the CLI with `tweetlab exp update-prompt <id>`.

## Notes

- Links: put the single most relevant URL in `link`; generated posts include it automatically.
- Images: the chat can upload screenshots/photos to `/api/media` (max 4, max 5 MB each, png/jpg/gif/webp) and put the returned names in `images`; you can also attach images to any post in the Write tab.
- No em dashes and no colons in post text (URLs are the only exception).
- Long posts are posted as reply-chain threads (free X account); you can also build or extend a thread manually in Write with "+ New tweet".
- You can reply to any already-posted tweet by pasting its link or numeric id into the "Reply to" field on a post. A thread reply chains the first tweet under that tweet.
