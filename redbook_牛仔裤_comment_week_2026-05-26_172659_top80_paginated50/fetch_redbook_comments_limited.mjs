import fs from "node:fs";
import { URL } from "node:url";
import { XhsClient } from "file:///C:/Users/Administrator/AppData/Roaming/npm/node_modules/@lucasygu/redbook/dist/lib/client.js";
import { parseCookieString } from "file:///C:/Users/Administrator/AppData/Roaming/npm/node_modules/@lucasygu/redbook/dist/lib/cookies.js";

function arg(name, fallback = "") {
  const i = process.argv.indexOf(name);
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : fallback;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function parseNoteUrl(rawUrl) {
  const url = new URL(rawUrl);
  const match = url.pathname.match(/\/explore\/([^/]+)/);
  if (!match) throw new Error(`Cannot parse note id from ${rawUrl}`);
  return {
    noteId: match[1],
    xsecToken: url.searchParams.get("xsec_token") || "",
  };
}

const inputPath = arg("--input");
const outputPath = arg("--output");
const limit = Number(arg("--limit", "50"));
const pageDelayMs = Number(arg("--page-delay-ms", "8000"));
const noteDelayMs = Number(arg("--note-delay-ms", "20000"));
const maxPages = Number(arg("--max-pages", "8"));
const cookie = process.env.REDBOOK_COOKIE_STRING || "";

if (!inputPath || !outputPath) {
  console.error("Usage: node fetch_redbook_comments_limited.mjs --input normalized.json --output comments.json --limit 50");
  process.exit(2);
}
if (!cookie.includes("a1=") || !cookie.includes("web_session=")) {
  console.error("REDBOOK_COOKIE_STRING must include a1 and web_session");
  process.exit(2);
}

const normalized = JSON.parse(fs.readFileSync(inputPath, "utf-8"));
const notes = normalized.notes || [];
const cookies = parseCookieString(cookie);
const client = new XhsClient(cookies);
let state = {};
if (fs.existsSync(outputPath)) {
  state = JSON.parse(fs.readFileSync(outputPath, "utf-8"));
}
state.params = { limit, pageDelayMs, noteDelayMs, maxPages, inputPath };
state.notes = state.notes || {};
state.errors = state.errors || [];

function save() {
  fs.writeFileSync(outputPath, JSON.stringify(state, null, 2), "utf-8");
}

for (let i = 0; i < notes.length; i++) {
  const note = notes[i];
  const noteId = note.note_id;
  if (state.notes[noteId]?.complete && state.notes[noteId]?.comments?.length >= Math.min(limit, Number(note.comments || limit))) {
    console.log(`[${new Date().toISOString()}] skip ${i + 1}/${notes.length} ${noteId} existing=${state.notes[noteId].comments.length}`);
    continue;
  }

  const { xsecToken } = parseNoteUrl(note.url);
  let cursor = "";
  let hasMore = true;
  let page = 0;
  const comments = [];
  console.log(`[${new Date().toISOString()}] start ${i + 1}/${notes.length} ${noteId} target=${limit}`);

  try {
    while (hasMore && comments.length < limit && page < maxPages) {
      page += 1;
      const res = await client.getComments(noteId, cursor, xsecToken);
      const batch = Array.isArray(res.comments) ? res.comments : [];
      comments.push(...batch);
      cursor = res.cursor || "";
      hasMore = Boolean(res.has_more);
      console.log(`[${new Date().toISOString()}] page ${page} ${noteId} batch=${batch.length} total=${comments.length} hasMore=${hasMore}`);
      state.notes[noteId] = {
        note_id: noteId,
        title: note.title,
        url: note.url,
        comments: comments.slice(0, limit),
        fetched_total_before_slice: comments.length,
        pages: page,
        has_more_after_stop: hasMore && comments.length >= limit,
        complete: true,
        updated_at: new Date().toISOString(),
      };
      save();
      if (hasMore && comments.length < limit && page < maxPages) {
        await sleep(pageDelayMs);
      }
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    console.error(`[${new Date().toISOString()}] error ${noteId}: ${message}`);
    state.errors.push({ note_id: noteId, url: note.url, error: message, at: new Date().toISOString() });
    state.notes[noteId] = {
      note_id: noteId,
      title: note.title,
      url: note.url,
      comments: comments.slice(0, limit),
      fetched_total_before_slice: comments.length,
      pages: page,
      has_more_after_stop: hasMore,
      complete: false,
      updated_at: new Date().toISOString(),
    };
    save();
  }

  if (i < notes.length - 1) {
    await sleep(noteDelayMs);
  }
}

save();
console.log(`[${new Date().toISOString()}] done`);
