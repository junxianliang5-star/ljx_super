import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

import pandas as pd


BASE_DIR = Path(r"C:\Users\Administrator\Documents\xhs\redbook_牛仔裤_comment_week_2026-05-26_161749_top80")
NORMALIZED_IN = BASE_DIR / "redbook_牛仔裤_comment_week_2026-05-26_161749_top80_normalized.json"
PAGINATED_COMMENTS = BASE_DIR / "comments_limited50_paginated.json"


DIM_TERMS = {
    "面料": ["轻薄", "薄", "透气", "冰丝", "天丝", "不闷", "清凉", "垂感", "软", "硬", "弹力", "四面弹", "水洗", "掉色", "缩水", "起球", "质感", "布料", "面料"],
    "版型": ["直筒", "微喇", "阔腿", "喇叭", "窄版", "烟管", "高腰", "低腰", "拖地", "九分", "宽松", "修身", "紧身", "长裤", "短裤", "裤长"],
    "身材": ["梨形", "苹果型", "小个子", "矮个子", "微胖", "胯宽", "遮胯", "腿粗", "大腿", "肚子", "显肚子", "屁股", "臀", "腰粗", "显瘦", "显高", "腿型"],
    "场景": ["夏天", "夏季", "夏日", "通勤", "上班", "早八", "上学", "旅行", "出街", "日常", "约会", "健身", "春夏"],
    "风格": ["复古", "美式", "韩系", "法式", "辣妹", "休闲", "清爽", "松弛感", "简约", "御姐", "百搭", "ootd"],
    "价格": ["平价", "便宜", "贵", "百元", "性价比", "pdd", "PDD", "拼多多", "拼夕夕", "无广", "无广告", "淘宝", "zara", "优衣库", "李维斯", "Levis", "店铺", "链接"],
}

COMMENT_TAGS = {
    "购买意向": ["链接", "求链接", "蹲", "想要", "怎么买", "哪里买", "店铺", "下单", "买了", "入手", "同款", "货号", "地址"],
    "品牌提及": ["zara", "优衣库", "李维斯", "levi", "levis", "gap", "ur", "mango", "only", "淘宝", "pdd", "拼多多"],
    "价格敏感": ["贵", "便宜", "平价", "多少钱", "价格", "百元", "性价比", "不值", "划算"],
    "身材痛点": ["梨形", "苹果", "胯宽", "遮胯", "腿粗", "肚子", "显肚子", "屁股", "臀", "小个子", "腰粗", "大腿", "显胖", "三角区"],
    "尺码阻力": ["尺码", "码数", "卡码", "身高", "体重", "腰围", "臀围", "裤长", "长了", "短了", "偏大", "偏小", "不合身"],
    "面料工艺": ["薄", "厚", "硬", "软", "弹", "掉色", "缩水", "起球", "质量", "面料", "布料", "做工", "版型"],
    "搭配场景": ["搭", "上衣", "衬衫", "t恤", "外套", "鞋", "通勤", "上班", "夏天", "日常", "ootd"],
    "情绪正向": ["好看", "绝", "喜欢", "显瘦", "高级", "百搭", "种草", "舒服", "爱了", "不错"],
    "情绪负向": ["丑", "难看", "踩雷", "不行", "显胖", "尴尬", "退了", "失望", "不好", "起球"],
}


def clean_int(value):
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).replace(",", "").strip()
    if not text:
        return 0
    m = re.search(r"[\d.]+", text)
    if not m:
        return 0
    num = float(m.group(0))
    if "万" in text:
        num *= 10000
    return int(num)


def pct(v):
    return f"{v:.1%}"


def fmt(n):
    return f"{int(n):,}" if isinstance(n, (int, float)) and not isinstance(n, bool) else str(n)


def tags_for_comment(text):
    low = text.lower()
    labels = []
    terms = []
    for group, words in COMMENT_TAGS.items():
        hit = [w for w in words if w.lower() in low]
        if hit:
            labels.append(group)
            terms.extend([f"{group}:{w}" for w in hit])
    return labels, terms


def contains_terms(text, terms):
    low = (text or "").lower()
    return [t for t in terms if t.lower() in low]


def bar(value, max_value, label=None):
    width = 0 if max_value <= 0 else min(100, round(value / max_value * 100, 1))
    return f"<div class='bar-cell'><b>{escape(label if label is not None else fmt(value))}</b><span><i style='width:{width}%'></i></span></div>"


def table(headers, rows):
    head = "".join(f"<th>{escape(str(h))}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<div class='table-wrap'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def make_note_rows(notes):
    rows = []
    for n in notes:
        e = clean_int(n.get("engagement"))
        liked = clean_int(n.get("liked"))
        collected = clean_int(n.get("collected"))
        comments = clean_int(n.get("comments"))
        shared = clean_int(n.get("shared"))
        rows.append({
            **n,
            "liked": liked,
            "collected": collected,
            "comments": comments,
            "shared": shared,
            "engagement": e,
            "collect_rate": collected / e if e else 0,
            "comment_rate": comments / e if e else 0,
            "share_rate": shared / e if e else 0,
        })
    return rows


def flatten_comments(notes, paginated):
    by_note = {n["note_id"]: n for n in notes}
    rows = []
    for note_id, payload in paginated["notes"].items():
        note = by_note.get(note_id, {})
        for c in payload.get("comments", [])[:50]:
            text = c.get("content", "") or ""
            labels, term_labels = tags_for_comment(text)
            user = c.get("user_info") or {}
            rows.append({
                "note_id": note_id,
                "note_title": note.get("title", payload.get("title", "")),
                "comment_id": c.get("id", ""),
                "content": text,
                "like_count": clean_int(c.get("like_count")),
                "create_time": c.get("create_time"),
                "ip_location": c.get("ip_location", ""),
                "user_nickname": user.get("nickname", ""),
                "labels": ",".join(labels),
                "term_labels": ",".join(term_labels),
                "sub_comment_count": clean_int(c.get("sub_comment_count")),
            })
    return rows


def build_term_stats(notes):
    rows = []
    for dim, terms in DIM_TERMS.items():
        buckets = defaultdict(lambda: {"count": 0, "engagement": 0, "collected": 0, "comments": 0, "examples": []})
        for n in notes:
            text = "\n".join([str(n.get("title", "")), str(n.get("desc", "")), str(n.get("tags", ""))])
            for term in contains_terms(text, terms):
                b = buckets[term]
                b["count"] += 1
                b["engagement"] += n["engagement"]
                b["collected"] += n["collected"]
                b["comments"] += n["comments"]
                if len(b["examples"]) < 3:
                    b["examples"].append(n["title"])
        for term, b in buckets.items():
            avg = b["engagement"] / b["count"] if b["count"] else 0
            collect_rate = b["collected"] / b["engagement"] if b["engagement"] else 0
            comment_rate = b["comments"] / b["engagement"] if b["engagement"] else 0
            competition = "低" if b["count"] <= 3 else ("中" if b["count"] <= 8 else "高")
            potential = avg * (0.55 + collect_rate * 1.8 + comment_rate * 1.2) / math.sqrt(max(b["count"], 1))
            rows.append({
                "dimension": dim,
                "keyword": term,
                "count": b["count"],
                "avg_engagement": round(avg, 1),
                "total_engagement": b["engagement"],
                "collect_rate": round(collect_rate, 4),
                "comment_rate": round(comment_rate, 4),
                "competition": competition,
                "potential_score": round(potential, 1),
                "examples": " | ".join(b["examples"]),
            })
    return sorted(rows, key=lambda r: r["potential_score"], reverse=True)


def build_comment_tag_stats(comments):
    group_counter = Counter()
    term_counter = Counter()
    likes = Counter()
    examples = defaultdict(list)
    for c in comments:
        for label in filter(None, c.get("labels", "").split(",")):
            group_counter[label] += 1
        for term in filter(None, c.get("term_labels", "").split(",")):
            term_counter[term] += 1
            likes[term] += c["like_count"]
            if len(examples[term]) < 3:
                examples[term].append(c["content"])
    total = max(len(comments), 1)
    group_rows = [{"tag": k, "mentions": v, "mention_rate": v / total} for k, v in group_counter.most_common()]
    term_rows = []
    for term, count in term_counter.most_common():
        group, label = term.split(":", 1)
        term_rows.append({
            "group": group,
            "tag": label,
            "mentions": count,
            "mention_rate": count / total,
            "comment_likes": likes[term],
            "examples": " | ".join(examples[term]),
        })
    return group_rows, term_rows


def build_pain_stats(notes, comments):
    note_eng = {n["note_id"]: n["engagement"] for n in notes}
    pain_terms = DIM_TERMS["身材"] + ["尺码", "腰围", "裤长", "卡码", "勒", "掉色", "缩水", "起球", "显胖", "三角区", "质量", "退"]
    counter = Counter()
    eng = Counter()
    examples = defaultdict(list)
    for c in comments:
        for t in contains_terms(c["content"], pain_terms):
            counter[t] += 1
            eng[t] += note_eng.get(c["note_id"], 0)
            if len(examples[t]) < 3:
                examples[t].append(c["content"])
    total = max(len(comments), 1)
    return [{
        "pain": t,
        "mentions": count,
        "mention_rate": count / total,
        "engagement_weight": eng[t],
        "representative_comments": " | ".join(examples[t]),
        "strategy": strategy_for_pain(t),
    } for t, count in counter.most_common()]


def strategy_for_pain(term):
    if term in ["梨形", "胯宽", "遮胯", "腿粗", "大腿", "显胖", "显瘦"]:
        return "用正侧面对比、腰臀腿围和适合/避雷人群降低试错成本"
    if term in ["肚子", "显肚子", "腰粗", "勒", "三角区"]:
        return "重点说明腰头结构、裆部余量、坐下不勒和上衣遮挡方案"
    if term in ["尺码", "腰围", "裤长", "卡码"]:
        return "置顶身高体重尺码表，补充裤长/腰围实测和改裤脚建议"
    if term in ["掉色", "缩水", "起球", "质量"]:
        return "补充洗后追踪、面料克重、掉色测试和售后承诺"
    return "在正文和置顶评论提前回答，减少评论区反复咨询"


def build_opportunities(term_stats, pain_stats, tag_terms):
    rows = []
    for r in term_stats[:50]:
        if r["count"] <= 8 or r["collect_rate"] >= 0.25 or r["comment_rate"] >= 0.03:
            rows.append({
                "opportunity": r["keyword"],
                "dimension": r["dimension"],
                "sample_count": r["count"],
                "avg_engagement": r["avg_engagement"],
                "collect_rate": r["collect_rate"],
                "comment_rate": r["comment_rate"],
                "priority": "A" if r["potential_score"] >= 5000 and r["competition"] != "高" else ("B" if r["potential_score"] >= 1500 else "C"),
                "reason": f"{r['dimension']}词，样本{r['count']}篇，平均互动{fmt(r['avg_engagement'])}，收藏率{pct(r['collect_rate'])}",
            })
    fixed = [
        ("PDD/平价无广", "低价可信种草", "高", "中", "必须讲清无广、材质、洗后变化和缺点"),
        ("梨形/遮胯", "身材解决方案", "高", "高", "用真实身材数据和正侧面对比建立信任"),
        ("夏季轻薄透气", "季节场景", "高", "中", "证明不贴腿、不透、不软塌"),
        ("网购不踩雷", "决策工具", "中", "高", "适合图文清单和置顶 FAQ"),
        ("微喇/直筒/阔腿对比", "版型教育", "中", "高", "分腿型讲清楚适合与避雷"),
    ]
    matrix = [{"opportunity": a, "positioning": b, "traffic": c, "conversion": d, "key_action": e} for a, b, c, d, e in fixed]
    return rows[:30], matrix


def generate_html(out_path, notes, comments, term_stats, pain_stats, group_tags, term_tags, opportunities, matrix, keyword="牛仔裤"):
    total_eng = sum(n["engagement"] for n in notes)
    total_liked = sum(n["liked"] for n in notes)
    total_collected = sum(n["collected"] for n in notes)
    total_comment_count = sum(n["comments"] for n in notes)
    total_shared = sum(n["shared"] for n in notes)
    avg_eng = total_eng / len(notes)
    top10_share = sum(n["engagement"] for n in sorted(notes, key=lambda n: n["engagement"], reverse=True)[:10]) / max(total_eng, 1)
    type_rows = []
    max_type_avg = 1
    for typ, group in defaultdict(list, {}).items():
        pass
    type_groups = defaultdict(list)
    for n in notes:
        type_groups[n.get("type") or "unknown"].append(n)
    type_avgs = {k: sum(x["engagement"] for x in v) / len(v) for k, v in type_groups.items()}
    max_type_avg = max(type_avgs.values()) if type_avgs else 1
    for typ, group in sorted(type_groups.items(), key=lambda kv: type_avgs[kv[0]], reverse=True):
        vals = sorted([x["engagement"] for x in group])
        median = vals[len(vals) // 2] if vals else 0
        e = sum(x["engagement"] for x in group)
        type_rows.append([
            escape(typ),
            fmt(len(group)),
            bar(type_avgs[typ], max_type_avg),
            fmt(median),
            pct(sum(x["collected"] for x in group) / max(e, 1)),
            pct(sum(x["comments"] for x in group) / max(e, 1)),
            pct(sum(x["shared"] for x in group) / max(e, 1)),
        ])

    top_notes = sorted(notes, key=lambda n: n["engagement"], reverse=True)[:15]
    max_note_eng = max(n["engagement"] for n in top_notes) if top_notes else 1
    top_note_rows = [[
        str(i + 1),
        f"{escape(n['title'])}<br><small>{escape(n.get('author',''))}</small>",
        escape(n.get("type", "")),
        fmt(n["liked"]),
        fmt(n["collected"]),
        fmt(n["comments"]),
        fmt(n["shared"]),
        bar(n["engagement"], max_note_eng),
        fmt(n.get("comment_count_fetched", 0)),
    ] for i, n in enumerate(top_notes)]

    dim_blocks = []
    for dim in DIM_TERMS:
        rows = [r for r in term_stats if r["dimension"] == dim][:8]
        max_avg = max([r["avg_engagement"] for r in rows] or [1])
        dim_blocks.append(f"<div><h3>{escape(dim)}维度</h3>" + table(
            ["关键词", "频次", "平均互动", "收藏率", "评论率", "竞争", "潜力"],
            [[escape(r["keyword"]), fmt(r["count"]), bar(r["avg_engagement"], max_avg), pct(r["collect_rate"]), pct(r["comment_rate"]), r["competition"], fmt(r["potential_score"])] for r in rows],
        ) + "</div>")

    blue_rows = [[
        escape(r["keyword"]), escape(r["dimension"]), fmt(r["count"]), fmt(r["avg_engagement"]), pct(r["collect_rate"]), pct(r["comment_rate"]), r["competition"], bar(r["potential_score"], max([x["potential_score"] for x in term_stats[:10]] or [1])),
    ] for r in term_stats[:10]]

    pain_rows = [[
        str(i + 1), escape(r["pain"]), bar(r["mentions"], max([p["mentions"] for p in pain_stats[:10]] or [1])), pct(r["mention_rate"]), fmt(r["engagement_weight"]), escape(r["representative_comments"][:160]), escape(r["strategy"]),
    ] for i, r in enumerate(pain_stats[:10])]

    group_rows = [[escape(r["tag"]), fmt(r["mentions"]), pct(r["mention_rate"])] for r in group_tags[:12]]
    term_rows = [[escape(r["group"]), escape(r["tag"]), bar(r["mentions"], max([x["mentions"] for x in term_tags[:20]] or [1])), pct(r["mention_rate"]), fmt(r["comment_likes"]), escape(r["examples"][:180])] for r in term_tags[:20]]

    top_comments = sorted(comments, key=lambda c: c["like_count"], reverse=True)[:15]
    max_comment_like = max([c["like_count"] for c in top_comments] or [1])
    comment_rows = [[
        str(i + 1), escape(c["note_title"][:50]), escape(c["content"][:220]), bar(c["like_count"], max_comment_like), escape(c.get("labels", "")),
    ] for i, c in enumerate(top_comments)]

    ip_counts = Counter(c["ip_location"] or "未知" for c in comments)
    max_ip = max(ip_counts.values()) if ip_counts else 1
    ip_rows = [[escape(k), bar(v, max_ip)] for k, v in ip_counts.most_common(12)]
    author_counts = Counter(n.get("author") or "未知" for n in notes)
    author_rows = [[escape(k), fmt(v)] for k, v in author_counts.most_common(12)]
    image_counts = Counter(n.get("image_count", 0) for n in notes)
    image_rows = [[fmt(k), fmt(v)] for k, v in sorted(image_counts.items())]
    publish_counts = Counter(n.get("publish_hint") or "未知" for n in notes)
    publish_rows = [[escape(k), fmt(v)] for k, v in publish_counts.most_common(12)]

    opportunity_rows = [[
        escape(r["priority"]), escape(r["dimension"]), escape(r["opportunity"]), fmt(r["sample_count"]), fmt(r["avg_engagement"]), pct(r["collect_rate"]), pct(r["comment_rate"]), escape(r["reason"]),
    ] for r in opportunities[:20]]
    matrix_rows = [[escape(r["opportunity"]), escape(r["positioning"]), r["traffic"], r["conversion"], escape(r["key_action"])] for r in matrix]

    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>小红书{escape(keyword)}多维度综合分析报告</title>
<style>
:root{{--red:#ff2442;--ink:#1f2933;--muted:#697386;--paper:#fff;--bg:#f6f7f9;--line:#e6e8ee;--soft:#fff1f3;}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",Arial,sans-serif;line-height:1.58}} main{{max-width:1240px;margin:0 auto;padding:24px}}
.hero{{background:linear-gradient(135deg,#fff 0%,#fff5f6 100%);border-bottom:5px solid var(--red);padding:34px 32px;margin:0 0 24px;border-radius:0 0 8px 8px}}
.hero h1{{margin:8px 0 10px;font-size:36px;letter-spacing:0}} .meta span{{display:inline-block;margin:0 12px 8px 0;color:var(--muted);font-size:13px}}
section{{background:var(--paper);border:1px solid var(--line);border-radius:8px;padding:24px;margin:0 0 24px;box-shadow:0 10px 28px rgba(31,41,51,.04)}}
h2{{font-size:22px;margin:0 0 16px}} h3{{font-size:16px;margin:18px 0 10px}} .lead{{font-size:15px;color:#3b4654}}
.kpi-grid{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:18px 0}} .kpi{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px}} .kpi p{{margin:0;color:var(--muted);font-size:12px}} .kpi strong{{display:block;font-size:26px;color:var(--red);line-height:1.2}} .kpi small{{color:var(--muted)}}
.grid-2{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} .grid-3{{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}}
.note{{background:#fbfcfd;border:1px solid var(--line);border-radius:8px;padding:14px}} .warning{{background:#fff7e6;border:1px solid #ffd591;border-radius:8px;padding:12px 14px;color:#7a4b00}}
.table-wrap{{overflow:auto;margin:10px 0 18px}} table{{width:100%;border-collapse:collapse;background:#fff}} th,td{{border-bottom:1px solid var(--line);padding:9px 10px;text-align:left;vertical-align:top;font-size:13px}} th{{background:var(--soft);color:#9f1026;white-space:nowrap}} small{{color:var(--muted)}}
.bar-cell{{min-width:96px}} .bar-cell b{{display:block;position:relative;z-index:1}} .bar-cell span{{display:block;height:7px;background:#f0f2f5;border-radius:99px;overflow:hidden;margin-top:4px}} .bar-cell i{{display:block;height:100%;background:linear-gradient(90deg,#ff8a9a,var(--red))}}
.formula{{display:flex;gap:10px;align-items:flex-start;background:#fbfcfd;border:1px solid var(--line);border-radius:8px;padding:12px;margin:8px 0}} .formula b{{background:var(--red);color:#fff;border-radius:999px;width:24px;height:24px;text-align:center;line-height:24px;flex:0 0 24px}}
@media(max-width:960px){{.kpi-grid,.grid-2,.grid-3{{grid-template-columns:1fr}} main{{padding:14px}} .hero h1{{font-size:28px}}}}
</style></head><body><main>
<div class="hero"><div class="meta"><span>关键词：{escape(keyword)}</span><span>排序：按任务参数</span><span>时间：按任务参数</span><span>深度样本：{len(notes)} 篇 + {fmt(len(comments))} 条一级评论</span><span>生成：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</span></div><h1>小红书{escape(keyword)}多维度综合分析报告</h1><p>本报告基于当前任务采集笔记，并对每篇按分页抓取一级评论。分析重点覆盖趋势关键词、版型/面料/身材痛点、爆文结构、评论区转化阻力与可执行内容计划。</p></div>

<section><h2>一、结论总览</h2><div class="kpi-grid"><div class="kpi"><p>笔记样本</p><strong>{len(notes)}</strong><small>近一周评论排序</small></div><div class="kpi"><p>一级评论</p><strong>{fmt(len(comments))}</strong><small>分页抓取，单篇最多 50</small></div><div class="kpi"><p>总互动</p><strong>{fmt(total_eng)}</strong><small>赞藏评转合计</small></div><div class="kpi"><p>平均互动</p><strong>{fmt(round(avg_eng))}</strong><small>单篇均值</small></div><div class="kpi"><p>Top10 集中度</p><strong>{pct(top10_share)}</strong><small>爆款集中程度</small></div></div>
<ul><li><b>评论排序样本更偏“求推荐/求链接/身材答疑”。</b>高评论内容通常由明确痛点驱动，比如不显肚子、品牌争议、平价替代、版型适配。</li><li><b>夏季牛仔裤不是只拼薄。</b>评论区会同时追问不贴腿、不显肚子、是否卡码、洗后是否变形，内容必须把舒适和修饰一起证明。</li><li><b>前 50 条一级评论足够暴露转化阻力。</b>链接、尺码、腰臀围、裤长、价格和面料质量，是置顶评论与详情页必须预答的问题。</li><li><b>蓝海方向集中在低竞争高决策词。</b>如小个子/苹果型/不显肚子/轻薄透气/平价无广，适合做测评合集和人群分层内容。</li></ul></section>

<section><h2>二、数据口径与样本差异</h2><div class="grid-2"><div class="note"><b>笔记样本</b><br>搜索词“牛仔裤”，排序为评论最多，发布时间筛选近一周。搜索页取前 80 个有效 note，并保留标题、正文、标签、作者、类型、图片数和互动指标。</div><div class="note"><b>评论样本</b><br>对每篇笔记分页抓取一级评论，每篇最多保留前 50 条。评论数为接口可见一级评论，不等于页面展示的评论总数，后者可能包含二级回复或不可见评论。</div></div><p class="warning">本报告不使用视觉识别推断封面元素；封面/视觉结论只从标题、正文、标签、笔记类型、图片数量和互动结构间接判断。</p></section>

<section><h2>三、内容形态与互动结构</h2>{table(["类型","篇数","平均互动","中位互动","收藏率","评论率","转发率"], type_rows)}
<div class="kpi-grid"><div class="kpi"><p>点赞</p><strong>{fmt(total_liked)}</strong><small>声量主来源</small></div><div class="kpi"><p>收藏</p><strong>{fmt(total_collected)}</strong><small>决策价值</small></div><div class="kpi"><p>评论</p><strong>{fmt(total_comment_count)}</strong><small>咨询/争议</small></div><div class="kpi"><p>分享</p><strong>{fmt(total_shared)}</strong><small>扩散信号</small></div><div class="kpi"><p>收藏占比</p><strong>{pct(total_collected/max(total_eng,1))}</strong><small>整体结构</small></div></div></section>

<section><h2>四、蓝海关键词与六大趋势维度</h2><h3>综合蓝海词 Top10</h3>{table(["关键词","维度","频次","平均互动","收藏率","评论率","竞争","蓝海潜力"], blue_rows)}<div class="grid-2">{''.join(dim_blocks)}</div></section>

<section><h2>五、痛点热力与选品策略</h2>{table(["排名","痛点","提及次数","提及率","互动权重","代表表达","选品策略"], pain_rows)}<p class="warning">策略判断：不要只写“显瘦”。更高转化的表达是“什么身材 + 哪种版型 + 具体缺陷 + 替代方案”，并用身高体重/腰臀腿围给尺码依据。</p></section>

<section><h2>六、爆文与高价值内容拆解</h2><h3>Top15 高互动笔记</h3>{table(["排名","标题/作者","类型","点赞","收藏","评论","分享","互动","抓取评论"], top_note_rows)}
<div class="grid-3"><div class="note"><b>高收藏内容共同点</b><br>合集、测评、身材解决方案、尺码信息充分，标题承诺明确，适合收藏后购买。</div><div class="note"><b>高评论内容共同点</b><br>提问式标题、争议品牌、真实试穿和明显身材痛点，会引发“求链接/适合我吗/尺码怎么选”。</div><div class="note"><b>高转发内容共同点</b><br>反差、吐槽、避雷、夸张试穿效果更容易被转发，但商业转化需要控制负面声量。</div></div></section>

<section><h2>七、评论区转化洞察</h2><h3>评论标签组</h3>{table(["标签组","提及数","提及率"], group_rows)}<h3>原始评论标签 Top20</h3>{table(["组","标签","次数","提及率","评论获赞","代表评论"], term_rows)}<h3>高赞评论样本</h3>{table(["排名","对应笔记","评论内容","赞","标签"], comment_rows)}</section>

<section><h2>八、人群、地域与发布线索</h2><div class="grid-2"><div><h3>评论地域 Top12</h3>{table(["地区","评论数"], ip_rows)}</div><div><h3>作者集中度</h3>{table(["作者","篇数"], author_rows)}</div><div><h3>图片数量分布</h3>{table(["图片数","篇数"], image_rows)}</div><div><h3>可解析发布时间分布</h3>{table(["发布时间提示","篇数"], publish_rows)}</div></div></section>

<section><h2>九、机会优先级矩阵</h2>{table(["机会方向","定位","流量潜力","转化潜力","执行关键"], matrix_rows)}<h3>数据机会词 Top20</h3>{table(["优先级","维度","机会词","样本数","平均互动","收藏率","评论率","原因"], opportunity_rows)}</section>

<section><h2>十、可复用标题公式与内容模板</h2><div class="formula"><b>1</b><span>价格信任 + 人群 + 神裤/避雷 + 数量 + 无广：例如“平价无广牛仔裤 8 条，梨形/小个子分开讲”。</span></div><div class="formula"><b>2</b><span>身材数据 + 痛点 + 版型解决方案：例如“155/108 苹果型，夏天不显肚子的薄牛仔裤怎么选”。</span></div><div class="formula"><b>3</b><span>季节场景 + 面料卖点 + 动态测试：例如“夏季轻薄牛仔裤，坐下/走路/洗后实测”。</span></div><div class="formula"><b>4</b><span>品牌/店铺 + 真实试穿 + 适合/避雷人群：例如“Zara/李维斯这条到底适合谁”。</span></div><div class="formula"><b>5</b><span>提问钩子 + 评论区共创：例如“快交出来你们不显肚子的夏天牛仔裤”。</span></div><h3>三条主线内容模板</h3><ul><li><b>梨形/胯宽避雷测评：</b>展示正侧面，逐条标注裤长、腰围、臀围、胯部余量，结尾给适合和避雷人群。</li><li><b>夏季轻薄舒适实测：</b>用坐下、走路、拉伸、阳光透视、洗后变化证明薄但不贴腿。</li><li><b>平价无广信任型合集：</b>先说筛选标准，再讲优缺点和价格，置顶补链接/尺码/洗护反馈。</li></ul></section>

<section><h2>十一、30 天执行计划</h2>{table(["周期","目标","内容任务","关键指标"], [["第 1 周","建立信任","平价无广实测、梨形遮胯红黑榜、网购不踩雷清单","收藏率、链接评论、尺码咨询数"],["第 2 周","季节转化","夏季轻薄透气、不显肚子、通勤/早八场景试穿","评论率、私信/链接需求"],["第 3 周","版型教育","微喇/直筒/阔腿对比，O 型腿、小腿粗、小个子分人群讲解","收藏率、转发率、关注转化"],["第 4 周","转化闭环","买家反馈复盘、洗后起球/掉色追踪、尺码答疑合集","负面评论率、复购咨询、客服问题减少"]])}</section>

<section><h2>十二、运营风险与检查清单</h2><ul><li><b>数据风险：</b>页面评论总数可能包含二级回复，报告使用接口返回的一级评论作为分析口径。</li><li><b>采集风险：</b>连续搜索/评论翻页可能触发验证码；后续建议分页限速、断点续跑，出现验证码立即暂停。</li><li><b>内容风险：</b>平价/PDD/无广容易带来信任质疑，必须同时披露缺点、洗后反馈和身材条件。</li><li><b>商品风险：</b>轻薄面料若遮肉、掉色、缩水不过关，评论区会快速放大负面体验。</li><li><b>执行检查：</b>每篇内容发布前确认标题人群、身材数据、尺码表、面料测试、避雷人群、置顶 FAQ 六项齐全。</li></ul></section>

</main></body></html>"""
    out_path.write_text(html, encoding="utf-8")


def main():
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_dir = Path.cwd() / f"redbook_牛仔裤_comment_week_{stamp}_top80_paginated50"
    out_dir.mkdir(exist_ok=True)
    base = json.loads(NORMALIZED_IN.read_text(encoding="utf-8"))
    paginated = json.loads(PAGINATED_COMMENTS.read_text(encoding="utf-8"))
    notes = make_note_rows(base["notes"])
    raw_comments = flatten_comments(notes, paginated)
    comment_counts = {nid: len(payload.get("comments", [])) for nid, payload in paginated["notes"].items()}
    for n in notes:
        n["comment_count_fetched"] = comment_counts.get(n["note_id"], 0)

    term_stats = build_term_stats(notes)
    group_tags, term_tags = build_comment_tag_stats(raw_comments)
    pain_stats = build_pain_stats(notes, raw_comments)
    opportunities, matrix = build_opportunities(term_stats, pain_stats, term_tags)

    prefix = f"redbook_牛仔裤_comment_week_{stamp}_top80_paginated50"
    raw_path = out_dir / f"{prefix}_raw.json"
    normalized_path = out_dir / f"{prefix}_normalized.json"
    xlsx_path = out_dir / f"{prefix}_analysis.xlsx"
    html_path = out_dir / f"redbook_jeans_combined_multidimensional_report_{stamp}.html"

    raw = {"source_normalized": str(NORMALIZED_IN), "source_paginated_comments": str(PAGINATED_COMMENTS), "paginated_comments": paginated}
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    normalized_path.write_text(json.dumps({"notes": notes, "comments": raw_comments}, ensure_ascii=False, indent=2), encoding="utf-8")

    type_rows = []
    for typ, grp in pd.DataFrame(notes).groupby("type"):
        type_rows.append({
            "type": typ,
            "note_count": len(grp),
            "avg_engagement": grp["engagement"].mean(),
            "median_engagement": grp["engagement"].median(),
            "collect_rate": grp["collected"].sum() / max(grp["engagement"].sum(), 1),
            "comment_rate": grp["comments"].sum() / max(grp["engagement"].sum(), 1),
            "share_rate": grp["shared"].sum() / max(grp["engagement"].sum(), 1),
        })

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        pd.DataFrame(notes).drop(columns=["term_text"], errors="ignore").to_excel(writer, sheet_name="notes", index=False)
        pd.DataFrame(raw_comments).to_excel(writer, sheet_name="comments", index=False)
        pd.DataFrame(term_stats).to_excel(writer, sheet_name="topic_stats", index=False)
        pd.DataFrame(pain_stats).to_excel(writer, sheet_name="pain_stats", index=False)
        pd.DataFrame(group_tags).to_excel(writer, sheet_name="comment_tag_groups", index=False)
        pd.DataFrame(term_tags).to_excel(writer, sheet_name="comment_tags", index=False)
        pd.DataFrame(opportunities).to_excel(writer, sheet_name="keyword_opportunities", index=False)
        pd.DataFrame(type_rows).to_excel(writer, sheet_name="content_type_stats", index=False)
        pd.DataFrame(matrix).to_excel(writer, sheet_name="opportunity_matrix", index=False)
        pd.DataFrame(Counter(c["ip_location"] or "未知" for c in raw_comments).most_common(), columns=["ip_location", "comment_count"]).to_excel(writer, sheet_name="geo_stats", index=False)
        pd.DataFrame(Counter(n.get("author") or "未知" for n in notes).most_common(), columns=["author", "note_count"]).to_excel(writer, sheet_name="author_stats", index=False)

    generate_html(html_path, notes, raw_comments, term_stats, pain_stats, group_tags, term_tags, opportunities, matrix)

    errors = []
    if len(notes) != 80:
        errors.append(f"notes != 80: {len(notes)}")
    if len(raw_comments) <= 491:
        errors.append(f"comments not increased enough: {len(raw_comments)}")
    if max(n["comment_count_fetched"] for n in notes) > 50:
        errors.append("comment_count_fetched > 50")
    if not any(n["comment_count_fetched"] == 50 for n in notes):
        errors.append("no note reached 50 comments")
    pd.ExcelFile(xlsx_path).sheet_names
    html = html_path.read_text(encoding="utf-8")
    for required in ["蓝海关键词", "评论区转化洞察", "30 天执行计划", "运营风险"]:
        if required not in html:
            errors.append(f"HTML missing {required}")
    if errors:
        (out_dir / "validation_errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
        raise SystemExit("; ".join(errors))

    print(f"RAW={raw_path}")
    print(f"NORMALIZED={normalized_path}")
    print(f"EXCEL={xlsx_path}")
    print(f"HTML={html_path}")
    print(f"NOTES={len(notes)} COMMENTS={len(raw_comments)} MAX_COMMENTS={max(n['comment_count_fetched'] for n in notes)}")


if __name__ == "__main__":
    main()
