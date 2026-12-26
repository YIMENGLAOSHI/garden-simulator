#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""triage_dormant.py — 休眠仓的处置分层（只读本地已落盘信号，不再联网）。

为什么需要这个文件：上一轮把铺量识别修好后，我顺手写下"账号约一半是休眠脚手架"。
这句话**过度声称了**，本脚本就是为了把它按回事实：休眠（>7 天无真实活动）是真的，
"脚手架（空壳、无内容、可随手删）"不是。

处置只有三种，且判据全部可复核（阈值写成常量，随 CSV 一起留痕）：

  KEEP_LABELLED  保留 + 在台账标注定位。**这是默认值**，也是本轮 58 仓的实际结果。
  REVIEW         需要人工看一眼：窗口内一条真实提交都没有，或体积近空。
  MERGE_CANDIDATE 有结构同构双且内容单薄时，才提议合并（本轮 0 个命中）。

明确**不做**的事：
  · 不批量改 README。上一轮刚证明"账号级铺量提交"会污染活动信号；
    再推 58 个 `chore: 加状态头` 等于亲手制造下一个假信号。标注只写进本台账（一次提交）。
  · 不归档任何仓。归档对外可见且会停 CI，属于难撤销操作，必须逐条人工确认。
  · 不用"边数多"当保留理由。仓内 analysis_live.md 自己写着：共引用图在双向导航下
    92.5% 互通，**该数字不能用来论证依赖强度**。这里只把它当作"删了会让索引链接变死链"
    的下限信号。
"""
from __future__ import annotations
import csv
import io
import json
import os
import sys

DATA = os.environ.get("GARDEN_DATA") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
OUT = os.path.join(os.path.dirname(DATA), "ledger", "dormant_triage.csv")

AUTOMATION_PREFIXES = ("ci:",)
REVIEW_MAX_REAL_COMMITS = 0     # 窗口内一条真实提交都没有 → 值得看一眼
REVIEW_MAX_SIZE_KB = 12         # 体积近空 → 值得看一眼
MERGE_MIN_TWINS = 2             # 结构同构双数达此值才提合并
EMPTY_EDGE_CEILING = 2          # 边数不超过此值才算"孤立"（合并提议的前置条件）


def triage(row, sweeps):
    """按声明阈值给一个仓定处置。纯函数，可单测。"""
    real = [c for c in (row["commits"] or [])
            if not c[1].startswith(AUTOMATION_PREFIXES) and c[1] not in sweeps]
    n = row["name"]
    sig = {"repo": n,
           "age_days": row["age_days"],
           "real_commits_in_window": len(real),
           "last_real": real[0][0] if real else "NONE",
           "size_kb": row["size_kb"],
           "language": row["language"] or "",
           "in_edges": row["in_edges"],
           "out_edges": row["out_edges"],
           "struct_twins": row["struct_twins"]}
    if sig["real_commits_in_window"] <= REVIEW_MAX_REAL_COMMITS or sig["size_kb"] <= REVIEW_MAX_SIZE_KB:
        sig["disposition"] = "REVIEW"
        sig["rationale"] = ("窗口内无真实提交" if sig["real_commits_in_window"] <= REVIEW_MAX_REAL_COMMITS
                            else "体积近空(≤%dKB)" % REVIEW_MAX_SIZE_KB)
        if n.endswith(".github.io"):
            # 个人主页仓的结构就是一页 README，小是设计使然而非内容空洞。
            # 不写这句的话，下一轮人会把它当"待清理"直接归档掉。
            sig["rationale"] += "｜注意：主页仓本应只有一个 README，小≠可删"
    elif sig["struct_twins"] >= MERGE_MIN_TWINS and \
            sig["in_edges"] + sig["out_edges"] <= EMPTY_EDGE_CEILING:
        sig["disposition"] = "MERGE_CANDIDATE"
        sig["rationale"] = "有 %d 个结构同构双且几乎无边" % sig["struct_twins"]
    else:
        sig["disposition"] = "KEEP_LABELLED"
        sig["rationale"] = ("有 %d 条窗口内真实提交；删/归档会让 %d 条入链变死链"
                            % (sig["real_commits_in_window"], sig["in_edges"]))
    return sig


def load_inputs():
    snap = json.load(io.open(os.path.join(DATA, "graph_live.json"), encoding="utf-8"))
    cache = json.load(io.open(os.path.join(DATA, "commits_live.json"), encoding="utf-8"))
    epath = os.path.join(DATA, "edges_live.json")
    edges = json.load(io.open(epath, encoding="utf-8")) if os.path.exists(epath) else []
    ppath = os.path.join(DATA, "struct_pairs.json")
    pairs = json.load(io.open(ppath, encoding="utf-8")) if os.path.exists(ppath) else []
    return snap, cache, edges, pairs


def build():
    snap, cache, edges, pairs = load_inputs()
    sweeps = set(cache.get("sweeps") or [])
    indeg, outdeg, twins = {}, {}, {}
    for e in edges:
        outdeg[e.get("from")] = outdeg.get(e.get("from"), 0) + 1
        indeg[e.get("to")] = indeg.get(e.get("to"), 0) + 1
    plist = pairs if isinstance(pairs, list) else (pairs.get("pairs") or [])
    for p in plist:
        a, b = (p[0], p[1]) if not isinstance(p, dict) else (p.get("a"), p.get("b"))
        twins[a] = twins.get(a, 0) + 1
        twins[b] = twins.get(b, 0) + 1
    rows = []
    for name, m in snap["nodes"].items():
        if m["state"] != "stale":
            continue
        rows.append(triage({
            "name": name,
            "age_days": (None if m.get("real_age_days") is None
                         else round(-float(m["real_age_days"]), 1)),
            "commits": (cache.get("commits") or {}).get(name),
            "size_kb": m.get("size_kb") or 0,
            "language": m.get("language"),
            "in_edges": indeg.get(name, 0),
            "out_edges": outdeg.get(name, 0),
            "struct_twins": twins.get(name, 0),
        }, sweeps))
    rows.sort(key=lambda r: (-(r["age_days"] or 0), r["repo"]))
    return rows, snap, len(edges)


def main():
    rows, snap, n_edges = build()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    cols = ["repo", "age_days", "real_commits_in_window", "last_real", "size_kb",
            "language", "in_edges", "out_edges", "struct_twins", "disposition", "rationale"]
    with io.open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r[k] for k in cols})
    counts = {}
    for r in rows:
        counts[r["disposition"]] = counts.get(r["disposition"], 0) + 1
    print("   休眠仓 =", len(rows), "（快照阈值 %s 天，边 %d 条）" % (snap["stale_threshold_days"], n_edges))
    print("   处置分布 =", counts)
    print("   阈值 =", {"REVIEW_max_real_commits": REVIEW_MAX_REAL_COMMITS,
                       "REVIEW_max_size_kb": REVIEW_MAX_SIZE_KB,
                       "MERGE_min_twins": MERGE_MIN_TWINS,
                       "empty_edge_ceiling": EMPTY_EDGE_CEILING})
    for r in rows:
        if r["disposition"] != "KEEP_LABELLED":
            print("      %-9s %-26s %s" % (r["disposition"], r["repo"], r["rationale"]))
    print("   写出", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
