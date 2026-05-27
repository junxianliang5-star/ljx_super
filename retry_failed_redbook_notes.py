import argparse
import json
import os
from pathlib import Path

from collect_redbook_jeans_report import (
    RedbookRunner,
    normalize_comment,
    normalize_note,
    now_ts,
    save_outputs,
    validate,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume-dir", required=True)
    parser.add_argument("--top-n", type=int, default=80)
    parser.add_argument("--comment-limit", type=int, default=50)
    parser.add_argument("--interval", type=float, default=30)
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

    details = state.setdefault("details", {})
    comment_map = state.setdefault("comments", {})
    missing = [item for item in state["search_items"][: args.top_n] if item["note_id"] not in details]
    runner.log(f"准备重试原始失败笔记 {len(missing)} 篇")

    for base in missing:
        note_id = base["note_id"]
        try:
            details[note_id] = runner.run(["read", base["url"]], f"retry read {note_id}", retries=0)
            comment_map[note_id] = runner.run(["comments", base["url"]], f"retry comments {note_id}", retries=0)[: args.comment_limit]
            runner.log(f"重试成功 {note_id}，一级评论 {len(comment_map[note_id])}")
        except Exception as exc:
            runner.log(f"重试失败 {note_id}: {exc}")

    notes = []
    comments = []
    raw_notes = []
    for base in state["search_items"][: args.top_n]:
        detail = details.get(base["note_id"])
        if not detail:
            continue
        comment_list = comment_map.get(base["note_id"], [])[: args.comment_limit]
        norm = normalize_note(base, detail, comment_list)
        notes.append(norm)
        raw_notes.append({"search": base.get("raw_search", base), "detail": detail, "comments": comment_list})
        for comment in comment_list:
            comments.append(normalize_comment(norm, comment))

    raw = {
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
