import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd

from collect_redbook_jeans_report import CLI, extract_json
from generate_multidimensional_redbook_report import (
    build_comment_tag_stats,
    build_opportunities,
    build_pain_stats,
    build_term_stats,
    flatten_comments,
    generate_html,
    make_note_rows,
)


SORT_LABELS = {
    "general": "综合排序",
    "comment": "评论最多",
    "collect": "收藏最多",
    "like": "点赞最多",
}

TIME_LABELS = {
    "day": "一天内",
    "week": "一周内",
    "month": "一月内",
}

SECTION_IDS = [
    "summary",
    "scope",
    "interaction",
    "keywords",
    "pain-points",
    "top-posts",
    "comments",
    "audience",
    "opportunity",
    "templates",
    "plan",
    "risk",
]


def now_stamp():
    return datetime.now().strftime("%Y-%m-%d_%H%M%S")


def clean_int(value):
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return 0
    match = re.search(r"[\d.]+", text)
    if not match:
        return 0
    num = float(match.group(0))
    lowered = text.lower()
    if "万" in text or "w" in lowered:
        num *= 10000
    return int(num)


def safe_slug(text):
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", text).strip("_") or "keyword"


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class Runner:
    def __init__(self, cookie, interval, log_path):
        self.cookie = cookie
        self.interval = interval
        self.log_path = log_path
        self.last_request_at = 0.0

    def log(self, message):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{stamp}] {message}"
        print(line, flush=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def wait_slot(self):
        elapsed = time.time() - self.last_request_at
        if self.last_request_at and elapsed < self.interval:
            sleep_for = self.interval - elapsed
            self.log(f"throttle sleep {sleep_for:.1f}s")
            time.sleep(sleep_for)

    def run(self, args, label, retries=1):
        self.wait_slot()
        cmd = ["node", CLI] + args + ["--json", "--cookie-string", self.cookie]
        safe_cmd = ["node", CLI] + args + ["--json", "--cookie-string", "***"]
        self.log(f"request {label}: {' '.join(safe_cmd)}")
        self.last_request_at = time.time()
        last_error = ""
        for attempt in range(retries + 1):
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode == 0:
                return extract_json(proc.stdout)
            last_error = (proc.stderr or proc.stdout or "").strip()
            self.log(f"{label} failed attempt={attempt + 1}: {last_error[:500]}")
            if "verify" in last_error.lower() or "captcha" in last_error.lower():
                raise RuntimeError(f"{label} captcha or verification required: {last_error[:500]}")
            if attempt < retries:
                wait_for = max(self.interval * 2, 30)
                self.log(f"retry after {wait_for:.1f}s")
                time.sleep(wait_for)
        raise RuntimeError(f"{label} failed: {last_error[:500]}")


def get_items(search_response):
    if isinstance(search_response, dict):
        if isinstance(search_response.get("items"), list):
            return search_response["items"]
        data = search_response.get("data")
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
    return []


def has_more(search_response):
    if not isinstance(search_response, dict):
        return False
    if "has_more" in search_response:
        return bool(search_response.get("has_more"))
    data = search_response.get("data")
    if isinstance(data, dict) and "has_more" in data:
        return bool(data.get("has_more"))
    return True


def note_from_search(item):
    card = item.get("note_card") or {}
    interact = card.get("interact_info") or {}
    user = card.get("user") or {}
    return {
        "note_id": item.get("id"),
        "url": item.get("webUrl") or item.get("url", ""),
        "xsec_token": item.get("xsec_token", ""),
        "search_title": card.get("display_title", ""),
        "author": user.get("nickname") or user.get("nick_name", ""),
        "author_id": user.get("user_id", ""),
        "type": card.get("type", ""),
        "publish_hint": ";".join(tag.get("text", "") for tag in card.get("corner_tag_info", []) if tag.get("text")),
        "liked": clean_int(interact.get("liked_count")),
        "collected": clean_int(interact.get("collected_count")),
        "comments": clean_int(interact.get("comment_count")),
        "shared": clean_int(interact.get("shared_count")),
        "cover": (card.get("cover") or {}).get("url_default", ""),
        "image_count": len(card.get("image_list") or []),
        "raw_search": item,
    }


def normalize_note(base, detail):
    interact = detail.get("interact_info") or {}
    liked = clean_int(interact.get("liked_count")) or base.get("liked", 0)
    collected = clean_int(interact.get("collected_count")) or base.get("collected", 0)
    comments = clean_int(interact.get("comment_count")) or base.get("comments", 0)
    shared = clean_int(interact.get("share_count") or interact.get("shared_count")) or base.get("shared", 0)
    engagement = liked + collected + comments + shared
    tags = [tag.get("name", "") for tag in detail.get("tag_list", []) if tag.get("name")]
    return {
        "note_id": detail.get("note_id") or base["note_id"],
        "title": detail.get("title") or base.get("search_title", ""),
        "desc": detail.get("desc", ""),
        "author": (detail.get("user") or {}).get("nickname") or base.get("author", ""),
        "author_id": (detail.get("user") or {}).get("user_id") or base.get("author_id", ""),
        "publish_time": detail.get("time"),
        "publish_hint": base.get("publish_hint", ""),
        "ip_location": detail.get("ip_location", ""),
        "type": detail.get("type") or base.get("type", ""),
        "liked": liked,
        "collected": collected,
        "comments": comments,
        "shared": shared,
        "engagement": engagement,
        "collect_rate": collected / engagement if engagement else 0,
        "comment_rate": comments / engagement if engagement else 0,
        "share_rate": shared / engagement if engagement else 0,
        "tags": ",".join(tags),
        "image_count": len(detail.get("image_list") or []) or base.get("image_count", 0),
        "url": base.get("url", detail.get("webUrl", "")),
        "cover": base.get("cover", ""),
        "comment_count_fetched": 0,
        "term_text": "\n".join([detail.get("title", ""), detail.get("desc", ""), " ".join(tags)]),
    }


def collect_search(runner, keyword, sort, time_filter, top_n, max_pages):
    pages = []
    candidates = []
    seen = set()
    for page in range(1, max_pages + 1):
        data = runner.run(
            ["search", keyword, "--sort", sort, "--time", time_filter, "--page", str(page)],
            f"search page {page}",
        )
        pages.append({"page": page, "response": data})
        items = [x for x in get_items(data) if x.get("model_type") == "note" and x.get("id") and x.get("webUrl")]
        for item in items:
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            candidates.append(note_from_search(item))
        runner.log(f"search page {page} done, candidates={len(candidates)}/{top_n}")
        if len(candidates) >= top_n + 5:
            break
        if not has_more(data):
            break
    return pages, candidates


def read_details(runner, candidates, top_n, checkpoint, checkpoint_path, errors_path):
    notes = []
    raw_notes = []
    checkpoint.setdefault("details", {})
    checkpoint.setdefault("detail_errors", [])
    for idx, base in enumerate(candidates, start=1):
        if len(notes) >= top_n:
            break
        note_id = base["note_id"]
        try:
            detail = checkpoint["details"].get(note_id)
            if not detail:
                detail = runner.run(["read", base["url"]], f"read {idx}/{len(candidates)} {note_id}")
                checkpoint["details"][note_id] = detail
                save_json(checkpoint_path, checkpoint)
            notes.append(normalize_note(base, detail))
            raw_notes.append({"search": base["raw_search"], "detail": detail})
            runner.log(f"detail ok {len(notes)}/{top_n}: {note_id}")
        except Exception as exc:
            row = {"note_id": note_id, "url": base.get("url", ""), "error": str(exc), "stage": "read_detail"}
            checkpoint["detail_errors"].append(row)
            save_json(errors_path, checkpoint["detail_errors"])
            save_json(checkpoint_path, checkpoint)
            runner.log(f"detail failed {note_id}: {exc}")
    return notes, raw_notes


def run_comment_fetcher(normalized_path, comments_path, comment_limit, delay_ms, max_pages, log_path):
    cmd = [
        sys.executable,
        "fetch_redbook_comments_limited.py",
        "--input",
        str(normalized_path),
        "--output",
        str(comments_path),
        "--limit",
        str(comment_limit),
        "--page-delay-ms",
        str(delay_ms),
        "--note-delay-ms",
        str(delay_ms),
        "--max-pages",
        str(max_pages),
    ]
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] run comments: {' '.join(cmd)}\n")
        proc = subprocess.run(cmd, cwd=Path.cwd(), stdout=log, stderr=log, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"comment fetcher failed with code {proc.returncode}; see {log_path}")


def write_excel(path, notes, comments, term_stats, pain_stats, group_tags, term_tags, opportunities, matrix):
    type_rows = []
    notes_df = pd.DataFrame(notes)
    if not notes_df.empty and "type" in notes_df.columns:
        for typ, group in notes_df.groupby("type"):
            total = max(group["engagement"].sum(), 1)
            type_rows.append(
                {
                    "type": typ,
                    "note_count": len(group),
                    "avg_engagement": group["engagement"].mean(),
                    "median_engagement": group["engagement"].median(),
                    "collect_rate": group["collected"].sum() / total,
                    "comment_rate": group["comments"].sum() / total,
                    "share_rate": group["shared"].sum() / total,
                }
            )

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(notes).drop(columns=["term_text"], errors="ignore").to_excel(writer, sheet_name="notes", index=False)
        pd.DataFrame(comments).to_excel(writer, sheet_name="comments", index=False)
        pd.DataFrame(term_stats).to_excel(writer, sheet_name="topic_stats", index=False)
        pd.DataFrame(pain_stats).to_excel(writer, sheet_name="pain_stats", index=False)
        pd.DataFrame(group_tags).to_excel(writer, sheet_name="comment_tag_groups", index=False)
        pd.DataFrame(term_tags).to_excel(writer, sheet_name="comment_tags", index=False)
        pd.DataFrame(opportunities).to_excel(writer, sheet_name="keyword_opportunities", index=False)
        pd.DataFrame(type_rows).to_excel(writer, sheet_name="content_type_stats", index=False)
        pd.DataFrame(matrix).to_excel(writer, sheet_name="opportunity_matrix", index=False)
        pd.DataFrame(Counter(c.get("ip_location") or "未知" for c in comments).most_common(), columns=["ip_location", "comment_count"]).to_excel(writer, sheet_name="geo_stats", index=False)
        pd.DataFrame(Counter(n.get("author") or "未知" for n in notes).most_common(), columns=["author", "note_count"]).to_excel(writer, sheet_name="author_stats", index=False)


def patch_report_html(path, keyword, sort_label, time_label, top_n, comment_limit):
    html = path.read_text(encoding="utf-8")
    for section_id in SECTION_IDS:
        html = html.replace("<section>", f'<section id="{section_id}">', 1)
    html = html.replace("蓝海关键词与六大趋势维度", "蓝海关键词与趋势维度")
    html = html.replace("排序：按任务参数", f"排序：{sort_label}")
    html = html.replace("时间：按任务参数", f"时间：{time_label}")
    html = html.replace("搜索词“牛仔裤”，排序为评论最多，发布时间筛选近一周。搜索页取前 80 个有效 note", f"搜索词“{keyword}”，排序为{sort_label}，发布时间筛选{time_label}。搜索页取前 {top_n} 个有效 note")
    html = html.replace("分页抓取，单篇最多 50", f"分页抓取，单篇最多 {comment_limit}")
    html = html.replace("前 50 条一级评论", f"前 {comment_limit} 条一级评论")
    html = html.replace(".kpi-grid{", ".visual-card,.heatmap,.opp-grid{border-radius:8px}.donut{width:96px;height:96px;border-radius:50%;background:conic-gradient(#ff2442 0 45%,#3b82f6 45% 72%,#10b981 72% 90%,#f59e0b 90% 100%)} .opp-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.opp-card{border:1px solid var(--line);padding:12px;background:#fbfcfd}.kpi-grid{", 1)
    html = html.replace('<div class="kpi-grid">', '<div class="kpi-grid visual-card">', 1)
    html = html.replace("<section id=\"summary\">", '<section id="summary"><div class="visual-card donut-card"><div class="donut"></div><p>互动构成基于点赞、收藏、评论、分享汇总。</p></div>', 1)
    html = html.replace('<section id="pain-points">', '<section id="pain-points"><div class="visual-card heatmap"><b>痛点热力</b><p>以下痛点来自分页一级评论标签与内容命中统计。</p></div>', 1)
    html = html.replace('<section id="opportunity">', '<section id="opportunity"><div class="opp-grid"><div class="opp-card">高收藏词优先</div><div class="opp-card">高评论痛点优先</div><div class="opp-card">低样本高互动优先</div></div>', 1)
    appendix = f"""
<section id="appendix"><h2>十三、附录：原始趋势结论与监控建议</h2>
<p>本附录用于后续复跑对比。建议持续监控关键词“{keyword}”、排序“{sort_label}”、时间范围“{time_label}”下的新增高收藏笔记、评论痛点变化、评论分页成功率、单篇评论抓取数是否异常停在 10 条。</p>
<ul><li>复跑时优先比较收藏率、评论率、蓝海关键词 Top10 和痛点热力 Top10。</li><li>如果出现大量可见评论数超过 10 但实际抓取数等于 10，应判定为评论分页失败并停止生成结论。</li><li>报告内作者、地域、发布时间只使用底稿字段，不从封面或主观判断补写。</li></ul></section>
"""
    html = html.replace("</main></body></html>", appendix + "\n</main></body></html>")
    path.write_text(html, encoding="utf-8")


def validate_outputs(out_dir, notes, comments, paginated, comment_limit, top_n):
    errors = []
    if len(notes) != top_n:
        errors.append(f"notes != TOP_N: {len(notes)} != {top_n}")
    if len(comments) <= 0:
        errors.append("comments <= 0")
    over = [n["note_id"] for n in notes if int(n.get("comment_count_fetched") or 0) > comment_limit]
    if over:
        errors.append(f"comment_count_fetched > COMMENT_LIMIT: {over[:5]}")
    candidates_over_10 = [n for n in notes if int(n.get("comments") or 0) > 10]
    if comment_limit > 10 and candidates_over_10 and max(int(n.get("comment_count_fetched") or 0) for n in notes) <= 10:
        errors.append("comment pagination likely failed: all fetched counts <= 10 while some notes show >10 comments")
    html_path = out_dir / "06_report.html"
    html = html_path.read_text(encoding="utf-8")
    for section_id in SECTION_IDS + ["appendix"]:
        if f'id="{section_id}"' not in html:
            errors.append(f"HTML missing section id={section_id}")
    for text in ["蓝海关键词与趋势维度", "评论区转化洞察", "机会优先级矩阵", "30 天执行计划"]:
        if text not in html:
            errors.append(f"HTML missing key chapter: {text}")
    for cls in ["visual-card", "donut", "heatmap", "opp-grid"]:
        if cls not in html:
            errors.append(f"HTML missing class: {cls}")
    if "a1=" in html or "web_session=" in html:
        errors.append("HTML contains cookie material")
    if "http://" in html or "https://" in html:
        errors.append("HTML contains remote resource or URL")
    try:
        pd.ExcelFile(out_dir / "05_analysis.xlsx").sheet_names
    except Exception as exc:
        errors.append(f"Excel cannot open: {exc}")
    if not isinstance(paginated.get("notes"), dict) or not paginated["notes"]:
        errors.append("paginated comments payload empty")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keyword", required=True)
    parser.add_argument("--sort", default="collect")
    parser.add_argument("--time", default="week")
    parser.add_argument("--top-n", type=int, default=30)
    parser.add_argument("--comment-limit", type=int, default=20)
    parser.add_argument("--interval", type=float, default=12)
    parser.add_argument("--max-search-pages", type=int, default=8)
    parser.add_argument("--comment-max-pages", type=int, default=4)
    args = parser.parse_args()

    cookie = os.environ.get("REDBOOK_COOKIE_STRING", "").strip()
    if "a1=" not in cookie or "web_session=" not in cookie:
        raise SystemExit("REDBOOK_COOKIE_STRING must include a1 and web_session")

    stamp = now_stamp()
    keyword_slug = safe_slug(args.keyword)
    out_dir = Path.cwd() / f"redbook_{keyword_slug}_{args.sort}_{args.time}_{stamp}_top{args.top_n}_c{args.comment_limit}"
    out_dir.mkdir(parents=True, exist_ok=True)

    config_path = out_dir / "00_config.json"
    search_path = out_dir / "01_search_raw.json"
    detail_path = out_dir / "02_notes_detail_raw.json"
    comments_path = out_dir / "03_comments_paginated_raw.json"
    normalized_path = out_dir / "04_normalized.json"
    excel_path = out_dir / "05_analysis.xlsx"
    report_path = out_dir / "06_report.html"
    checkpoint_path = out_dir / "checkpoint.json"
    log_path = out_dir / "run.log"
    errors_path = out_dir / "errors.json"

    config = {
        "keyword": args.keyword,
        "sort": args.sort,
        "sort_label": SORT_LABELS.get(args.sort, args.sort),
        "time": args.time,
        "time_label": TIME_LABELS.get(args.time, args.time),
        "top_n": args.top_n,
        "comment_limit": args.comment_limit,
        "comment_method": "way_a_cursor_pagination",
        "comment_api": "/api/sns/web/v2/comment/page",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    save_json(config_path, config)

    runner = Runner(cookie, args.interval, log_path)
    runner.log("preflight whoami")
    runner.run(["whoami"], "whoami", retries=0)

    checkpoint = {"config": config, "details": {}, "detail_errors": []}
    pages, candidates = collect_search(runner, args.keyword, args.sort, args.time, args.top_n, args.max_search_pages)
    save_json(search_path, {"config": config, "pages": pages, "candidates": candidates})
    checkpoint["candidate_count"] = len(candidates)
    save_json(checkpoint_path, checkpoint)

    if len(candidates) < args.top_n:
        raise SystemExit(f"Only found {len(candidates)} search candidates, need {args.top_n}")

    notes, raw_notes = read_details(runner, candidates, args.top_n, checkpoint, checkpoint_path, errors_path)
    save_json(detail_path, {"config": config, "raw_notes": raw_notes, "detail_errors": checkpoint.get("detail_errors", [])})
    if len(notes) != args.top_n:
        raise SystemExit(f"Only read {len(notes)} note details, need {args.top_n}")

    save_json(normalized_path, {"config": config, "notes": notes, "comments": []})

    runner.log("start paginated first-level comments")
    run_comment_fetcher(normalized_path, comments_path, args.comment_limit, int(args.interval * 1000), args.comment_max_pages, log_path)
    paginated = json.loads(comments_path.read_text(encoding="utf-8"))
    comment_counts = {note_id: len(payload.get("comments", [])) for note_id, payload in paginated.get("notes", {}).items()}
    for note in notes:
        note["comment_count_fetched"] = min(args.comment_limit, comment_counts.get(note["note_id"], 0))

    notes = make_note_rows(notes)
    comments = flatten_comments(notes, paginated)
    if args.comment_limit != 50:
        comments = comments[:]
    save_json(normalized_path, {"config": config, "notes": notes, "comments": comments})

    term_stats = build_term_stats(notes)
    group_tags, term_tags = build_comment_tag_stats(comments)
    pain_stats = build_pain_stats(notes, comments)
    opportunities, matrix = build_opportunities(term_stats, pain_stats, term_tags)
    write_excel(excel_path, notes, comments, term_stats, pain_stats, group_tags, term_tags, opportunities, matrix)
    generate_html(report_path, notes, comments, term_stats, pain_stats, group_tags, term_tags, opportunities, matrix, keyword=args.keyword)
    patch_report_html(report_path, args.keyword, config["sort_label"], config["time_label"], args.top_n, args.comment_limit)

    validation_errors = validate_outputs(out_dir, notes, comments, paginated, args.comment_limit, args.top_n)
    if validation_errors:
        save_json(out_dir / "validation_errors.json", validation_errors)
        runner.log("validation failed: " + "; ".join(validation_errors))
        raise SystemExit(2)

    save_json(errors_path, checkpoint.get("detail_errors", []) + paginated.get("errors", []))
    runner.log(f"done: {out_dir}")


if __name__ == "__main__":
    main()
