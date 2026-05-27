import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qs


EDITH_HOST = "https://edith.xiaohongshu.com"
HOME_URL = "https://www.xiaohongshu.com"
SIGNING_MODULE = "file:///C:/Users/Administrator/AppData/Roaming/npm/node_modules/@lucasygu/redbook/dist/lib/signing.js"


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_cookie_string(cookie_string):
    cookies = {}
    for part in cookie_string.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        cookies[key.strip()] = value.strip()
    return cookies


def cookies_to_header(cookies):
    return "; ".join(f"{key}={value}" for key, value in cookies.items())


def parse_note_url(raw_url):
    parsed = urlparse(raw_url)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2 or parts[0] != "explore":
        raise ValueError(f"Cannot parse note id from URL: {raw_url}")
    query = parse_qs(parsed.query)
    return parts[1], (query.get("xsec_token") or [""])[0]


def js_build_get_uri(uri, params):
    if not params:
        return uri
    parts = []
    for key, value in params.items():
        if isinstance(value, list):
            str_value = ",".join(str(v) for v in value)
        else:
            str_value = str(value)
        encoded = str_value.replace("=", "%3D")
        parts.append(f"{key}={encoded}")
    return f"{uri}?{'&'.join(parts)}"


def sign_main_api(uri, params, cookies):
    code = f"""
import {{ signMainApi, USER_AGENT }} from "{SIGNING_MODULE}";
import fs from "node:fs";
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const headers = signMainApi("GET", input.uri, input.cookies, input.params);
console.log(JSON.stringify({{ headers, userAgent: USER_AGENT }}));
"""
    payload = json.dumps({"uri": uri, "params": params, "cookies": cookies}, ensure_ascii=False)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", code],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"signing failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    return json.loads(proc.stdout)


def api_get(uri, params, cookies, timeout=30):
    signed = sign_main_api(uri, params, cookies)
    full_uri = js_build_get_uri(uri, params)
    headers = {
        "user-agent": signed["userAgent"],
        "content-type": "application/json",
        "cookie": cookies_to_header(cookies),
        "origin": HOME_URL,
        "referer": f"{HOME_URL}/",
        **signed["headers"],
    }
    req = urllib.request.Request(f"{EDITH_HOST}{full_uri}", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            text = res.read().decode("utf-8")
            return parse_xhs_response(text, res.headers)
    except urllib.error.HTTPError as exc:
        if exc.code in (461, 471):
            verify_type = exc.headers.get("verifytype", "unknown")
            verify_uuid = exc.headers.get("verifyuuid", "unknown")
            raise RuntimeError(f"Captcha required: type={verify_type}, uuid={verify_uuid}")
        text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {text[:500]}")


def parse_xhs_response(text, headers=None):
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Non-JSON response: {text[:200]}") from exc
    if data.get("success"):
        return data.get("data", data.get("success"))
    code = data.get("code")
    if code == 300012:
        raise RuntimeError("IP blocked by XHS")
    if code == 300015:
        raise RuntimeError("Signature verification failed")
    if code == -100:
        raise RuntimeError("Session expired; please re-login")
    raise RuntimeError(f"API error: {json.dumps(data, ensure_ascii=False)[:500]}")


def get_comments(note_id, cursor, xsec_token, cookies):
    return api_get(
        "/api/sns/web/v2/comment/page",
        {
            "note_id": note_id,
            "cursor": cursor,
            "image_formats": "jpg,webp,avif",
            "xsec_token": xsec_token,
        },
        cookies,
    )


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Fetch XHS first-level comments with cursor pagination and conservative throttling.")
    parser.add_argument("--input", required=True, help="Normalized JSON containing notes with note_id/url/title.")
    parser.add_argument("--output", required=True, help="Output checkpoint JSON.")
    parser.add_argument("--limit", type=int, default=50, help="Max first-level comments to keep per note.")
    parser.add_argument("--page-delay-ms", type=int, default=8000, help="Delay between comment pages for the same note.")
    parser.add_argument("--note-delay-ms", type=int, default=20000, help="Delay between notes.")
    parser.add_argument("--max-pages", type=int, default=8, help="Max comment pages per note.")
    args = parser.parse_args()

    cookie_string = os.environ.get("REDBOOK_COOKIE_STRING", "").strip()
    cookies = parse_cookie_string(cookie_string)
    if not cookies.get("a1") or not cookies.get("web_session"):
        raise SystemExit("REDBOOK_COOKIE_STRING must include a1 and web_session")

    input_path = Path(args.input)
    output_path = Path(args.output)
    normalized = json.loads(input_path.read_text(encoding="utf-8"))
    notes = normalized.get("notes", [])

    if output_path.exists():
        state = json.loads(output_path.read_text(encoding="utf-8"))
    else:
        state = {}
    state["params"] = {
        "limit": args.limit,
        "pageDelayMs": args.page_delay_ms,
        "noteDelayMs": args.note_delay_ms,
        "maxPages": args.max_pages,
        "inputPath": str(input_path),
    }
    state.setdefault("notes", {})
    state.setdefault("errors", [])

    for idx, note in enumerate(notes, start=1):
        note_id = note.get("note_id")
        existing = state["notes"].get(note_id)
        expected_min = min(args.limit, int(note.get("comments") or args.limit))
        if existing and existing.get("complete") and len(existing.get("comments", [])) >= expected_min:
            print(f"[{utc_now()}] skip {idx}/{len(notes)} {note_id} existing={len(existing.get('comments', []))}", flush=True)
            continue

        _, xsec_token = parse_note_url(note["url"])
        cursor = ""
        has_more = True
        page = 0
        comments = []
        print(f"[{utc_now()}] start {idx}/{len(notes)} {note_id} target={args.limit}", flush=True)

        try:
            while has_more and len(comments) < args.limit and page < args.max_pages:
                page += 1
                result = get_comments(note_id, cursor, xsec_token, cookies)
                batch = result.get("comments") if isinstance(result, dict) else []
                if not isinstance(batch, list):
                    batch = []
                comments.extend(batch)
                cursor = result.get("cursor", "") if isinstance(result, dict) else ""
                has_more = bool(result.get("has_more")) if isinstance(result, dict) else False
                print(f"[{utc_now()}] page {page} {note_id} batch={len(batch)} total={len(comments)} hasMore={has_more}", flush=True)

                state["notes"][note_id] = {
                    "note_id": note_id,
                    "title": note.get("title", ""),
                    "url": note.get("url", ""),
                    "comments": comments[: args.limit],
                    "fetched_total_before_slice": len(comments),
                    "pages": page,
                    "has_more_after_stop": bool(has_more and len(comments) >= args.limit),
                    "complete": True,
                    "updated_at": utc_now(),
                }
                save_json(output_path, state)

                if has_more and len(comments) < args.limit and page < args.max_pages:
                    time.sleep(args.page_delay_ms / 1000)
        except Exception as exc:
            message = str(exc)
            print(f"[{utc_now()}] error {note_id}: {message}", file=sys.stderr, flush=True)
            state["errors"].append({"note_id": note_id, "url": note.get("url", ""), "error": message, "at": utc_now()})
            state["notes"][note_id] = {
                "note_id": note_id,
                "title": note.get("title", ""),
                "url": note.get("url", ""),
                "comments": comments[: args.limit],
                "fetched_total_before_slice": len(comments),
                "pages": page,
                "has_more_after_stop": has_more,
                "complete": False,
                "updated_at": utc_now(),
            }
            save_json(output_path, state)

        if idx < len(notes):
            time.sleep(args.note_delay_ms / 1000)

    save_json(output_path, state)
    print(f"[{utc_now()}] done", flush=True)


if __name__ == "__main__":
    main()
