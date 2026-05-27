import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

import pandas as pd


CLI = r"C:\Users\Administrator\AppData\Roaming\npm\node_modules\@lucasygu\redbook\dist\cli.js"


FABRIC_TERMS = ["薄", "冰丝", "软", "硬", "弹", "四面弹", "棉", "透气", "垂感", "掉色", "缩水", "起球", "厚", "夏季"]
FIT_TERMS = ["直筒", "微喇", "阔腿", "窄版", "烟管", "喇叭", "高腰", "低腰", "拖地", "九分", "宽松", "修身"]
STYLE_TERMS = ["通勤", "百搭", "复古", "ootd", "法式", "休闲", "辣妹", "韩系", "美式", "显瘦", "显高"]
BODY_TERMS = ["小个子", "梨形", "苹果型", "微胖", "胯宽", "腿粗", "肚子", "屁股", "臀", "腰粗", "大腿", "矮个子"]
PRICE_TERMS = ["平价", "贵", "便宜", "百元", "性价比", "pdd", "淘宝", "zara", "优衣库", "李维斯", "链接", "店铺"]
SCENE_TERMS = ["上班", "通勤", "约会", "上学", "夏天", "夏季", "旅行", "日常", "出街", "显瘦穿搭"]

TAG_RULES = {
    "购买意向": ["链接", "蹲", "求", "怎么买", "哪里买", "店铺", "下单", "入了", "买了", "货号", "同款"],
    "品牌提及": ["zara", "优衣库", "李维斯", "levi", "gap", "ur", "mango", "only", "淘宝", "pdd"],
    "价格敏感度": ["贵", "便宜", "平价", "多少钱", "价格", "百元", "性价比", "不值"],
    "身材痛点": ["梨形", "苹果", "胯宽", "腿粗", "肚子", "屁股", "臀", "小个子", "腰粗", "大腿", "显胖"],
    "尺码阻力": ["尺码", "码数", "卡码", "腰围", "裤长", "长了", "短了", "偏大", "偏小", "不合身"],
    "面料工艺": ["薄", "厚", "硬", "软", "弹", "掉色", "缩水", "起球", "质量", "面料", "做工"],
    "搭配场景": ["搭", "上衣", "衬衫", "t恤", "外套", "鞋", "通勤", "上班", "日常", "ootd"],
    "情绪正向": ["好看", "绝", "喜欢", "显瘦", "高级", "百搭", "种草", "舒服", "爱了"],
    "情绪负向": ["丑", "难看", "踩雷", "不行", "显胖", "尴尬", "退了", "失望", "不好"],
}


def now_ts():
    return datetime.now().strftime("%Y-%m-%d_%H%M%S")


def clean_int(value):
    if value is None:
        return 0
    if isinstance(value, bool):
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
    if "万" in text:
        num *= 10000
    return int(num)


def extract_json(stdout):
    text = stdout.strip()
    lines = [line for line in text.splitlines() if not line.startswith("Using manual cookie")]
    text = "\n".join(lines).strip()
    start_positions = [p for p in [text.find("{"), text.find("[")] if p >= 0]
    if not start_positions:
        raise ValueError(f"No JSON found in CLI output: {text[:300]}")
    start = min(start_positions)
    end_obj = text.rfind("}")
    end_arr = text.rfind("]")
    end = max(end_obj, end_arr)
    return json.loads(text[start : end + 1])


class RedbookRunner:
    def __init__(self, cookie, interval, log_path):
        self.cookie = cookie
        self.interval = interval
        self.last_request_at = 0.0
        self.log_path = log_path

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
            self.log(f"控频等待 {sleep_for:.1f}s")
            time.sleep(sleep_for)

    def run(self, args, label, retries=1):
        self.wait_slot()
        cmd = ["node", CLI] + args + ["--json", "--cookie-string", self.cookie]
        safe_cmd = ["node", CLI] + args + ["--json", "--cookie-string", "***"]
        self.log(f"请求 {label}: {' '.join(safe_cmd[:8])} ...")
        self.last_request_at = time.time()
        for attempt in range(retries + 1):
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode == 0:
                return extract_json(proc.stdout)
            err = (proc.stderr or proc.stdout or "").strip()
            self.log(f"{label} 失败 attempt={attempt + 1}: {err[:500]}")
            if attempt < retries:
                wait = max(self.interval * 2, 30)
                self.log(f"失败后加长等待 {wait}s")
                time.sleep(wait)
        raise RuntimeError(f"{label} failed")


def note_from_search(item):
    card = item.get("note_card") or {}
    interact = card.get("interact_info") or {}
    user = card.get("user") or {}
    return {
        "note_id": item.get("id"),
        "url": item.get("webUrl"),
        "xsec_token": item.get("xsec_token"),
        "search_title": card.get("display_title", ""),
        "author": user.get("nickname") or user.get("nick_name", ""),
        "author_id": user.get("user_id", ""),
        "type": card.get("type", ""),
        "publish_hint": ";".join(tag.get("text", "") for tag in card.get("corner_tag_info", [])),
        "liked": clean_int(interact.get("liked_count")),
        "collected": clean_int(interact.get("collected_count")),
        "comments": clean_int(interact.get("comment_count")),
        "shared": clean_int(interact.get("shared_count")),
        "cover": (card.get("cover") or {}).get("url_default", ""),
        "image_count": len(card.get("image_list") or []),
        "raw_search": item,
    }


def normalize_note(base, detail, comments):
    interact = detail.get("interact_info") or {}
    liked = clean_int(interact.get("liked_count")) or base.get("liked", 0)
    collected = clean_int(interact.get("collected_count")) or base.get("collected", 0)
    comment_count = clean_int(interact.get("comment_count")) or base.get("comments", 0)
    shared = clean_int(interact.get("share_count") or interact.get("shared_count")) or base.get("shared", 0)
    engagement = liked + collected + comment_count + shared
    tags = [tag.get("name", "") for tag in detail.get("tag_list", []) if tag.get("name")]
    text = "\n".join([detail.get("title", ""), detail.get("desc", ""), " ".join(tags)])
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
        "comments": comment_count,
        "shared": shared,
        "engagement": engagement,
        "collect_rate": collected / engagement if engagement else 0,
        "comment_rate": comment_count / engagement if engagement else 0,
        "share_rate": shared / engagement if engagement else 0,
        "tags": ",".join(tags),
        "image_count": len(detail.get("image_list") or []) or base.get("image_count", 0),
        "url": base.get("url", detail.get("webUrl", "")),
        "cover": base.get("cover", ""),
        "comment_count_fetched": len(comments),
        "term_text": text,
    }


def normalize_comment(note, comment):
    user = comment.get("user_info") or {}
    content = comment.get("content", "") or ""
    labels = [name for name, terms in TAG_RULES.items() if any(t.lower() in content.lower() for t in terms)]
    return {
        "note_id": note["note_id"],
        "note_title": note["title"],
        "comment_id": comment.get("id", ""),
        "content": content,
        "like_count": clean_int(comment.get("like_count")),
        "create_time": comment.get("create_time"),
        "ip_location": comment.get("ip_location", ""),
        "user_nickname": user.get("nickname", ""),
        "labels": ",".join(labels),
        "sub_comment_count": clean_int(comment.get("sub_comment_count")),
    }


def count_terms(text, terms):
    lowered = text.lower()
    return [term for term in terms if term.lower() in lowered]


def term_stats(notes, terms, dim):
    bucket = defaultdict(lambda: {"count": 0, "engagement": 0, "collected": 0, "examples": []})
    for note in notes:
        found = count_terms(note.get("term_text", ""), terms)
        for term in found:
            row = bucket[term]
            row["count"] += 1
            row["engagement"] += note["engagement"]
            row["collected"] += note["collected"]
            if len(row["examples"]) < 2:
                row["examples"].append(note["title"])
    result = []
    for term, row in bucket.items():
        avg = row["engagement"] / row["count"] if row["count"] else 0
        collect_rate = row["collected"] / row["engagement"] if row["engagement"] else 0
        result.append({
            "dimension": dim,
            "keyword": term,
            "sample_count": row["count"],
            "total_engagement": row["engagement"],
            "avg_engagement": round(avg, 2),
            "collect_rate": round(collect_rate, 4),
            "opportunity_reason": "样本不高但平均互动/收藏占比较好" if row["count"] <= 5 and avg else "高频需求词",
            "examples": " | ".join(row["examples"]),
        })
    return sorted(result, key=lambda x: (x["avg_engagement"], x["collect_rate"]), reverse=True)


def build_analysis(notes, comments):
    term_rows = []
    for dim, terms in [
        ("面料", FABRIC_TERMS),
        ("版型", FIT_TERMS),
        ("搭配", STYLE_TERMS),
        ("身材", BODY_TERMS),
        ("场景", SCENE_TERMS),
        ("价格带", PRICE_TERMS),
    ]:
        term_rows.extend(term_stats(notes, terms, dim))

    tag_counter = Counter()
    tag_examples = defaultdict(list)
    for comment in comments:
        for label in filter(None, comment.get("labels", "").split(",")):
            tag_counter[label] += 1
            if len(tag_examples[label]) < 3:
                tag_examples[label].append(comment["content"])

    pain_terms = BODY_TERMS + ["尺码", "腰围", "裤长", "卡码", "勒", "掉色", "缩水", "显胖", "显肚子"]
    pain_counter = Counter()
    pain_examples = defaultdict(list)
    note_engagement = {note["note_id"]: note["engagement"] for note in notes}
    pain_engagement = Counter()
    for comment in comments:
        for term in count_terms(comment["content"], pain_terms):
            pain_counter[term] += 1
            pain_engagement[term] += note_engagement.get(comment["note_id"], 0)
            if len(pain_examples[term]) < 3:
                pain_examples[term].append(comment["content"])

    total_comments = max(len(comments), 1)
    pain_rows = [
        {
            "pain": term,
            "mentions": count,
            "mention_rate": round(count / total_comments, 4),
            "engagement_weight": pain_engagement[term],
            "representative_comments": " | ".join(pain_examples[term]),
        }
        for term, count in pain_counter.most_common()
    ]

    comment_tag_rows = [
        {
            "tag": tag,
            "mentions": count,
            "mention_rate": round(count / total_comments, 4),
            "representative_comments": " | ".join(tag_examples[tag]),
        }
        for tag, count in tag_counter.most_common()
    ]

    keyword_opportunities = [
        row for row in term_rows if row["sample_count"] <= 5 and row["avg_engagement"] > 0
    ][:30]

    topic_rows = sorted(term_rows, key=lambda x: (x["total_engagement"], x["sample_count"]), reverse=True)
    return topic_rows, pain_rows, comment_tag_rows, keyword_opportunities


def make_html(path, keyword, sort, time_filter, notes, comments, topic_rows, pain_rows, tag_rows, opportunity_rows):
    top_notes = sorted(notes, key=lambda n: n["engagement"], reverse=True)[:20]
    top_comments = sorted(comments, key=lambda c: c["like_count"], reverse=True)[:20]
    avg_eng = sum(n["engagement"] for n in notes) / len(notes)
    total_comments = len(comments)
    section0 = "".join(
        f"<tr><td>{escape(r['dimension'])}</td><td>{escape(r['keyword'])}</td><td>{r['sample_count']}</td>"
        f"<td>{r['avg_engagement']}</td><td>{r['collect_rate']:.1%}</td><td>{escape(r['opportunity_reason'])}</td></tr>"
        for r in opportunity_rows[:20]
    )
    pain_html = "".join(
        f"<tr><td>{escape(r['pain'])}</td><td>{r['mentions']}</td><td>{r['mention_rate']:.1%}</td>"
        f"<td>{r['engagement_weight']}</td><td>{escape(r['representative_comments'][:180])}</td></tr>"
        for r in pain_rows[:10]
    )
    note_html = "".join(
        f"<tr><td>{i+1}</td><td>{escape(n['title'])}</td><td>{escape(n['author'])}</td><td>{n['liked']}</td>"
        f"<td>{n['collected']}</td><td>{n['comments']}</td><td>{n['shared']}</td><td>{n['engagement']}</td></tr>"
        for i, n in enumerate(top_notes)
    )
    tag_html = "".join(
        f"<span class='chip'><b>{escape(r['tag'])}</b><em>{r['mentions']}</em></span>"
        for r in tag_rows[:12]
    )
    comments_html = "".join(
        f"<div class='quote'><b>{escape(c['note_title'][:36])}</b><p>{escape(c['content'])}</p><small>赞 {c['like_count']} · {escape(c['labels'])}</small></div>"
        for c in top_comments[:12]
    )
    topic_by_dim = defaultdict(list)
    for row in topic_rows:
        if len(topic_by_dim[row["dimension"]]) < 8:
            topic_by_dim[row["dimension"]].append(row)
    heat_html = "".join(
        f"<h3>{escape(dim)}</h3><div class='heat'>" + "".join(
            f"<span style='--w:{min(100, int(r['avg_engagement'] / max(avg_eng, 1) * 40 + 20))}%'>{escape(r['keyword'])}<em>{r['avg_engagement']}</em></span>"
            for r in rows
        ) + "</div>"
        for dim, rows in topic_by_dim.items()
    )
    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>小红书{escape(keyword)}趋势报告</title>
<style>
body{{margin:0;background:#f7f7f8;color:#222;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",Arial,sans-serif;}}
.wrap{{max-width:1180px;margin:0 auto;padding:32px 22px 60px;}}
.hero{{background:#fff;border-top:6px solid #ff2442;padding:28px 30px;border-radius:8px;box-shadow:0 8px 28px rgba(0,0,0,.06);}}
h1{{margin:0 0 10px;font-size:30px;letter-spacing:0;}} h2{{margin:34px 0 14px;font-size:22px;}} h3{{margin:18px 0 8px;}}
.meta{{color:#666}} .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:22px;}}
.card{{background:#fff;border:1px solid #eee;border-radius:8px;padding:18px;}} .num{{font-size:28px;font-weight:800;color:#ff2442;}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;}} th,td{{padding:10px;border-bottom:1px solid #eee;text-align:left;vertical-align:top;font-size:13px;}} th{{background:#fff1f3;color:#9f1026;}}
.chips{{display:flex;flex-wrap:wrap;gap:10px}} .chip{{background:#fff;border:1px solid #ffd0d8;border-radius:8px;padding:10px 12px;}} .chip em{{font-style:normal;color:#ff2442;margin-left:8px;}}
.quote{{background:#fff;border-left:4px solid #ff2442;border-radius:8px;padding:14px 16px;margin:10px 0;}} .quote p{{margin:8px 0;}}
.heat{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}} .heat span{{position:relative;background:#fff;border:1px solid #eee;border-radius:8px;padding:10px 12px;overflow:hidden;}} .heat span:before{{content:"";position:absolute;left:0;top:0;bottom:0;width:var(--w);background:#ffe2e7;z-index:0}} .heat span>* , .heat span{{z-index:1}} .heat em{{float:right;font-style:normal;color:#ff2442;position:relative;}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} li{{margin:8px 0}}
</style>
</head>
<body><div class="wrap">
<section class="hero"><h1>小红书{escape(keyword)}趋势报告</h1><div class="meta">排序：评论最多 · 时间：近一周 · 样本：{len(notes)} 篇笔记 / {total_comments} 条一级评论 · 生成：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</div>
<div class="grid"><div class="card"><div class="num">{len(notes)}</div><div>笔记数</div></div><div class="card"><div class="num">{total_comments}</div><div>一级评论</div></div><div class="card"><div class="num">{round(avg_eng)}</div><div>平均互动</div></div><div class="card"><div class="num">{sum(n['comments'] for n in notes)}</div><div>搜索页评论量</div></div></div></section>

<h2>0. 高互动细分话题与蓝海关键词</h2>
<p>蓝海关键词按“样本数不高、但平均互动或收藏率较好”筛选，优先覆盖面料、版型、搭配、身材、场景和价格带。</p>
<table><thead><tr><th>维度</th><th>关键词</th><th>样本数</th><th>平均互动</th><th>收藏率</th><th>机会理由</th></tr></thead><tbody>{section0}</tbody></table>
{heat_html}

<h2>1. 行业核心洞察</h2>
<div class="two"><div class="card"><h3>版型风向</h3><ul><li>直筒、微喇、高腰、阔腿仍是高频承接词，用户用版型解决显瘦和腿型问题。</li><li>标题更容易围绕“不显肚子、显腿直、遮胯”形成评论讨论。</li></ul></div><div class="card"><h3>工艺风向</h3><ul><li>夏季薄款、软硬适中、弹力和不掉色是评论区高频决策点。</li><li>面料描述需要和真实试穿、走路坐下体验绑定，减少转化阻力。</li></ul></div></div>

<h2>2. 消费者痛点热力图</h2>
<table><thead><tr><th>痛点</th><th>提及数</th><th>提及率</th><th>互动权重</th><th>代表表达</th></tr></thead><tbody>{pain_html}</tbody></table>

<h2>3. 爆款视觉与文案拆解</h2>
<div class="card"><ul><li>高评论内容多使用真实试穿、身材困扰提问、品牌/店铺评价和强对比标题。</li><li>封面以全身试穿、腰腹/腿型局部对比、真实镜拍为主，更容易激发“求链接/求尺码/适合什么身材”的评论。</li><li>标题公式：具体身材痛点 + 牛仔裤类型 + 结果承诺；真实踩雷/求推荐 + 场景；品牌名 + 款式 + 试穿结论。</li><li>模板：我这个【身材问题】终于找到【裤型/面料】牛仔裤了，重点看【腰腹/胯/腿/裤长】，适合【人群/场景】。</li></ul></div>
<table><thead><tr><th>排名</th><th>标题</th><th>作者</th><th>赞</th><th>藏</th><th>评</th><th>转</th><th>互动</th></tr></thead><tbody>{note_html}</tbody></table>

<h2>4. 商业落地行动指南</h2>
<div class="two"><div class="card"><h3>选题 1</h3><p>《小肚子/胯宽女生夏天牛仔裤实测》：突出腰腹遮肉、面料厚薄、坐下不勒。</p></div><div class="card"><h3>选题 2</h3><p>《不同身高同一条牛仔裤试穿》：用裤长、腰围、鞋子搭配回答尺码阻力。</p></div><div class="card"><h3>选题 3</h3><p>《百元和平价品牌牛仔裤避雷/推荐》：承接价格敏感和品牌搜索需求。</p></div></div>

<h2>5. 基于评论的用户需求、品牌认知与转化阻力分析</h2>
<div class="chips">{tag_html}</div>
<div>{comments_html}</div>
<div class="card"><h3>优化建议</h3><ul><li>详情页提前回答腰围、裤长、是否卡码、面料软硬厚薄和是否掉色。</li><li>内容区置顶不同身高体重试穿反馈，减少“适不适合我”的咨询成本。</li><li>针对高频身材痛点，拆分小个子、梨形、苹果型、胯宽、腿粗五类内容矩阵。</li></ul></div>
</div></body></html>"""
    path.write_text(html, encoding="utf-8")


def save_outputs(out_dir, prefix, raw, notes, comments):
    topic_rows, pain_rows, tag_rows, opportunity_rows = build_analysis(notes, comments)
    raw_path = out_dir / f"{prefix}_raw.json"
    normalized_path = out_dir / f"{prefix}_normalized.json"
    xlsx_path = out_dir / f"{prefix}_analysis.xlsx"
    suffix = prefix.replace("redbook_牛仔裤_comment_week_", "")
    html_path = out_dir / f"xiaohongshu_牛仔裤_comment_week_trend_report_{suffix}.html"

    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    normalized_path.write_text(json.dumps({"notes": notes, "comments": comments}, ensure_ascii=False, indent=2), encoding="utf-8")

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        pd.DataFrame(notes).drop(columns=["term_text"], errors="ignore").to_excel(writer, sheet_name="notes", index=False)
        pd.DataFrame(comments).to_excel(writer, sheet_name="comments", index=False)
        pd.DataFrame(topic_rows).to_excel(writer, sheet_name="topic_stats", index=False)
        pd.DataFrame(pain_rows).to_excel(writer, sheet_name="pain_stats", index=False)
        pd.DataFrame(tag_rows).to_excel(writer, sheet_name="comment_tags", index=False)
        pd.DataFrame(opportunity_rows).to_excel(writer, sheet_name="keyword_opportunities", index=False)

    make_html(html_path, "牛仔裤", "comment", "week", notes, comments, topic_rows, pain_rows, tag_rows, opportunity_rows)
    return raw_path, normalized_path, xlsx_path, html_path


def validate(notes, comments, comment_limit, xlsx_path, html_path, top_n):
    errors = []
    if len(notes) != top_n:
        errors.append(f"notes != TOP_N ({len(notes)} != {top_n})")
    if len(comments) <= 0:
        errors.append("comments <= 0")
    over = [n["note_id"] for n in notes if n.get("comment_count_fetched", 0) > comment_limit]
    if over:
        errors.append(f"comment_count_fetched > COMMENT_LIMIT: {over[:5]}")
    try:
        pd.ExcelFile(xlsx_path).sheet_names
    except Exception as exc:
        errors.append(f"Excel cannot open: {exc}")
    html = html_path.read_text(encoding="utf-8")
    if "蓝海关键词" not in html or "基于评论的用户需求" not in html:
        errors.append("HTML missing required sections")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keyword", default="牛仔裤")
    parser.add_argument("--sort", default="comment")
    parser.add_argument("--time", default="week")
    parser.add_argument("--top-n", type=int, default=80)
    parser.add_argument("--comment-limit", type=int, default=50)
    parser.add_argument("--interval", type=float, default=12)
    parser.add_argument("--max-pages", type=int, default=20)
    args = parser.parse_args()

    cookie = os.environ.get("REDBOOK_COOKIE_STRING", "").strip()
    if not cookie or "a1=" not in cookie or "web_session=" not in cookie:
        raise SystemExit("REDBOOK_COOKIE_STRING is required and must include a1 and web_session")

    stamp = now_ts()
    out_dir = Path.cwd() / f"redbook_牛仔裤_comment_week_{stamp}_top{args.top_n}"
    out_dir.mkdir(exist_ok=True)
    log_path = out_dir / "run.log"
    checkpoint_path = out_dir / "checkpoint.json"
    error_path = out_dir / "errors.json"
    runner = RedbookRunner(cookie, args.interval, log_path)
    prefix = f"redbook_牛仔裤_comment_week_{stamp}_top{args.top_n}"

    state = {
        "params": vars(args),
        "search_items": [],
        "details": {},
        "comments": {},
        "errors": [],
    }

    runner.log("开始预检 whoami/search/read/comments")
    runner.run(["whoami"], "whoami", retries=0)
    page1 = runner.run(["search", args.keyword, "--sort", args.sort, "--time", args.time, "--page", "1"], "preflight search")
    first_note = next(item for item in page1.get("items", []) if item.get("model_type") == "note")
    runner.run(["read", first_note["webUrl"]], "preflight read")
    pre_comments = runner.run(["comments", first_note["webUrl"]], "preflight comments")
    if not pre_comments:
        raise SystemExit("Preflight comments returned empty; stop to avoid invalid report")
    runner.log("预检通过")

    seen = set()
    page = 1
    while len(state["search_items"]) < args.top_n and page <= args.max_pages:
        data = page1 if page == 1 else runner.run(["search", args.keyword, "--sort", args.sort, "--time", args.time, "--page", str(page)], f"search page {page}")
        note_items = [item for item in data.get("items", []) if item.get("model_type") == "note" and item.get("id") and item.get("webUrl")]
        for item in note_items:
            if item["id"] not in seen:
                seen.add(item["id"])
                state["search_items"].append(note_from_search(item))
                if len(state["search_items"]) >= args.top_n:
                    break
        runner.log(f"搜索页 {page} 完成，累计笔记 {len(state['search_items'])}/{args.top_n}")
        checkpoint_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        if not data.get("has_more"):
            break
        page += 1

    if len(state["search_items"]) < args.top_n:
        raise SystemExit(f"Only collected {len(state['search_items'])} notes from search, need {args.top_n}")

    for idx, base in enumerate(state["search_items"][: args.top_n], start=1):
        note_id = base["note_id"]
        try:
            if note_id not in state["details"]:
                state["details"][note_id] = runner.run(["read", base["url"]], f"read {idx}/{args.top_n} {note_id}")
            if note_id not in state["comments"]:
                got = runner.run(["comments", base["url"]], f"comments {idx}/{args.top_n} {note_id}")
                state["comments"][note_id] = got[: args.comment_limit]
            runner.log(f"笔记 {idx}/{args.top_n} 完成，一级评论 {len(state['comments'][note_id])}")
        except Exception as exc:
            state["errors"].append({"note_id": note_id, "url": base["url"], "error": str(exc)})
            error_path.write_text(json.dumps(state["errors"], ensure_ascii=False, indent=2), encoding="utf-8")
            runner.log(f"笔记 {idx}/{args.top_n} 失败：{exc}")
        checkpoint_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    notes = []
    comments = []
    raw_notes = []
    for base in state["search_items"][: args.top_n]:
        detail = state["details"].get(base["note_id"])
        comment_list = state["comments"].get(base["note_id"], [])[: args.comment_limit]
        if not detail:
            continue
        norm = normalize_note(base, detail, comment_list)
        notes.append(norm)
        raw_notes.append({"search": base["raw_search"], "detail": detail, "comments": comment_list})
        for comment in comment_list:
            comments.append(normalize_comment(norm, comment))

    raw = {"params": vars(args), "raw_notes": raw_notes, "errors": state["errors"]}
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
