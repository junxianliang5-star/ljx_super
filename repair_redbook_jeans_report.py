import argparse
import json
import os
from pathlib import Path

from collect_redbook_jeans_report import (
    RedbookRunner,
    note_from_search,
    normalize_comment,
    normalize_note,
    now_ts,
    save_outputs,
    validate,
)


def build_success_rows(state, top_n, comment_limit):
    notes = []
    comments = []
    raw_notes = []
    for base in state["search_items"]:
        if len(notes) >= top_n:
            break
        note_id = base["note_id"]
        detail = state.get("details", {}).get(note_id)
        if not detail:
            continue
        comment_list = state.get("comments", {}).get(note_id, [])[:comment_limit]
        norm = normalize_note(base, detail, comment_list)
        notes.append(norm)
        raw_notes.append({"search": base.get("raw_search", base), "detail": detail, "comments": comment_list})
        for comment in comment_list:
            comments.append(normalize_comment(norm, comment))
    return notes, comments, raw_notes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume-dir", required=True)
    parser.add_argument("--keyword", default="牛仔裤")
    parser.add_argument("--sort", default="comment")
    parser.add_argument("--time", default="week")
    parser.add_argument("--top-n", type=int, default=80)
    parser.add_argument("--comment-limit", type=int, default=50)
    parser.add_argument("--interval", type=float, default=12)
    parser.add_argument("--start-page", type=int, default=6)
    parser.add_argument("--max-pages", type=int, default=20)
    args = parser.parse_args()

    cookie = os.environ.get("REDBOOK_COOKIE_STRING", "").strip()
    if not cookie or "a1=" not in cookie or "web_session=" not in cookie:
        raise SystemExit("REDBOOK_COOKIE_STRING is required and must include a1 and web_session")

    resume_dir = Path(args.resume_dir)
    checkpoint_path = resume_dir / "checkpoint.json"
    state = json.loads(checkpoint_path.read_text(encoding="utf-8"))

    stamp = now_ts()
    out_dir = Path.cwd() / f"redbook_牛仔裤_comment_week_{stamp}_top{args.top_n}"
    out_dir.mkdir(exist_ok=True)
    runner = RedbookRunner(cookie, args.interval, out_dir / "run.log")
    prefix = f"redbook_牛仔裤_comment_week_{stamp}_top{args.top_n}"

    seen = {item["note_id"] for item in state.get("search_items", []) if item.get("note_id")}
    notes, comments, raw_notes = build_success_rows(state, args.top_n, args.comment_limit)
    runner.log(f"从 checkpoint 恢复成功笔记 {len(notes)}/{args.top_n}，开始补抓候补")

    page = args.start_page
    while len(notes) < args.top_n and page <= args.max_pages:
        data = runner.run(["search", args.keyword, "--sort", args.sort, "--time", args.time, "--page", str(page)], f"repair search page {page}")
        candidates = [
            note_from_search(item)
            for item in data.get("items", [])
            if item.get("model_type") == "note" and item.get("id") and item.get("webUrl") and item.get("id") not in seen
        ]
        runner.log(f"候补页 {page} 获取新笔记 {len(candidates)}")
        for base in candidates:
            if len(notes) >= args.top_n:
                break
            seen.add(base["note_id"])
            try:
                detail = runner.run(["read", base["url"]], f"repair read {base['note_id']}")
                comment_list = runner.run(["comments", base["url"]], f"repair comments {base['note_id']}")[: args.comment_limit]
                norm = normalize_note(base, detail, comment_list)
                notes.append(norm)
                raw_notes.append({"search": base["raw_search"], "detail": detail, "comments": comment_list})
                for comment in comment_list:
                    comments.append(normalize_comment(norm, comment))
                runner.log(f"补入笔记 {len(notes)}/{args.top_n}: {base['note_id']}，一级评论 {len(comment_list)}")
            except Exception as exc:
                runner.log(f"候补失败 {base['note_id']}: {exc}")
        if not data.get("has_more"):
            break
        page += 1

    raw = {
        "params": vars(args),
        "source_checkpoint": str(checkpoint_path),
        "raw_notes": raw_notes,
        "previous_errors": state.get("errors", []),
    }
    raw_path, normalized_path, xlsx_path, html_path = save_outputs(out_dir, prefix, raw, notes, comments)
    errors = validate(notes, comments, args.comment_limit, xlsx_path, html_path, args.top_n)
    if errors:
        (out_dir / "validation_errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
        runner.log("校验失败：" + "；".join(errors))
        raise SystemExit(2)

    runner.log("校验通过")
    runner.log(f"RAW: {raw_path}")
    runner.log(f"NORMALIZED: {normalized_path}")
    runner.log(f"EXCEL: {xlsx_path}")
    runner.log(f"HTML: {html_path}")


if __name__ == "__main__":
    main()
