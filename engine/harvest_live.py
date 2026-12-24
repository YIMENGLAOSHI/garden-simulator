#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""harvest_live.py — 从 GitHub API 实时收割仓状态，重建 graph 节点（数据保鲜）。

为什么需要：data/graph.json 是 2026-12-11 的 35 节点快照；账号已 121+ 仓，
且新仓（vehicle-universal-ir / bioir-spec / heng 等）不在图里 —— 模拟器在**过期世界**
上推导涌现结论，结论本身就会过期。

规则（可复算，写进 derived 元数据）：
  state 推断：
    archived            -> "archived"
    pushed 距今 > 60 天 -> "stale"
    有 CI 工作流        -> "ready"
    其余                -> "open"
  依赖边：**保留人工建模边**（README 已声明是建模假设），新仓默认无边，
  由 --edges 文件增量补充；收割器绝不臆造边。

输出：data/graph_live.json（不覆盖 data/graph.json，保留历史对照）。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.request

OWNER = None  # 运行时从 remote/env 推断，绝不写死登录名
# 阈值来源：本账号 134 仓最旧非 ci 提交 = 11.2 天前（全账号建号约两周），
# 故 90 天无区分度。取 7 天以在观测分布上真正分层；改此值须同时改报告口径。
STALE_DAYS = int(os.environ.get("GARDEN_STALE_DAYS", "7"))
API = "https://api.github.com"


def token():
    p = subprocess.run(["git", "credential", "fill"],
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    for l in (p.stdout or "").splitlines():
        if l.startswith("password="):
            return l.split("=", 1)[1]
    raise RuntimeError("无 GitHub 凭据")


def owner():
    env = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if env:
        return env
    p = subprocess.run(["git", "remote", "get-url", "origin"],
                       capture_output=True, text=True)
    url = (p.stdout or "").strip()
    if "github.com" in url:
        seg = url.split("github.com")[-1].strip("/:")
        return seg.split("/")[0]
    raise RuntimeError("无法推断 owner，请设 GITHUB_REPOSITORY_OWNER")


def gh(path, tok):
    req = urllib.request.Request(API + path, headers={
        "Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"})
    for k in range(6):
        try:
            return json.loads(urllib.request.urlopen(req, timeout=90).read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 403:          # 限流
                time.sleep(5 + 5 * k)
                continue
            if e.code == 404:          # 路径不存在（如无 workflows 目录）
                return None
            raise
        except Exception:
            time.sleep(2 + 2 * k)
    raise RuntimeError("API 失败: " + path)


def last_real_push(repo, tok):
    """最后一次**非 ci:** 提交日期。

    背景：全账号 GHCR 发布给 116 个仓都推了 `ci: ...` 提交，
    pushed_at 因此全部变成"刚刚"——用它判 stale 会得到 0 stale 的假结论。
    """
    for page in (1, 2, 3):
        try:
            cs = gh("/repos/%s/%s/commits?per_page=30&page=%d" % (OWNER, repo, page), tok)
        except Exception:
            return None
        if not isinstance(cs, list) or not cs:
            return None
        for c in cs:
            msg = (c.get("commit", {}).get("message") or "").splitlines()[0]
            if not msg.startswith("ci:"):
                return c["commit"]["committer"]["date"]
    return "NO_SIGNAL"      # 最近 90 条全是 ci: —— 显式未知，不回落到污染值


def has_ci(repo, tok):
    st = gh("/repos/%s/%s/contents/.github/workflows" % (OWNER, repo), tok) \
        if True else None
    return isinstance(st, list) and any(x.get("name", "").endswith(".yml") for x in st)


def main():
    global OWNER
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--edges", default=None, help="JSON: [{from,to,kind,note}] 增量边")
    a = ap.parse_args()

    tok = token()
    OWNER = owner()
    print("   owner =", OWNER, "（从 remote/env 推断，未写死）")

    repos, page = [], 1
    while True:
        d = gh("/users/%s/repos?per_page=100&page=%d&type=owner&sort=pushed"
               % (OWNER, page), tok)
        if not d:
            break
        repos += d
        if len(d) < 100:
            break
        page += 1
    print("   收割仓库 =", len(repos))

    now = time.time()
    nodes = {}
    for r in repos:
        name = r["name"]
        pushed = r.get("pushed_at") or r.get("updated_at")
        try:
            age_days = (time.mktime(time.strptime(pushed, "%Y-%m-%dT%H:%M:%SZ")) - now) / 86400
        except Exception:
            age_days = -999
        real = None if r.get("archived") else last_real_push(r["name"], tok)
        no_signal = real == "NO_SIGNAL"
        real_iso = pushed if no_signal else (real or pushed)
        try:
            real_age = (time.mktime(time.strptime(real_iso, "%Y-%m-%dT%H:%M:%SZ")) - now) / 86400
        except Exception:
            real_age = -999
        if no_signal:
            real_age = None      # 未知就是未知，不参与阈值判定
        if r.get("archived"):
            state = "archived"
        elif real_age is None:
            state = "unknown"    # 只有 ci: 提交，新鲜度不可判
        elif real_age < STALE_DAYS * -1:
            state = "stale"
        else:
            state = "open"
        nodes[name] = {"name": name, "state": state, "pushed_at": pushed,
                       "last_real_push": real_iso, "real_age_days": round(real_age, 1),
                       "language": r.get("language"), "size_kb": r.get("size"),
                       "fork": r.get("fork", False)}
    # CI 探测成本高（每仓一次请求），仅对活跃仓抽样式全量：这里全量但限速
    ci_count = 0
    for name, meta in nodes.items():
        if meta["state"] in ("archived", "stale"):
            continue
        try:
            if has_ci(name, tok):
                meta["ci"] = True
                ci_count += 1
            else:
                meta["ci"] = False
        except Exception:
            meta["ci"] = None
        time.sleep(0.1)
    print("   探测范围 = 仅 open 仓（stale/archived 跳过）；其中含 CI 工作流 = %d/%d"
      % (ci_count, sum(1 for m in nodes.values() if m["state"] == "open")))

    edges = []
    if a.edges and os.path.exists(a.edges):
        edges = json.load(open(a.edges, encoding="utf-8"))
        print("   增量边 =", len(edges), "条（来自 %s）" % os.path.basename(a.edges))

    out = a.out or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "data", "graph_live.json")
    payload = {"harvested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "owner": OWNER, "node_count": len(nodes),
               "stale_threshold_days": STALE_DAYS,
        "state_counts": {s: sum(1 for m in nodes.values() if m["state"] == s)
                         for s in ("open", "stale", "archived", "unknown")},
               "edge_count": len(edges),
               "edge_provenance": "人工建模（收割器不臆造边）" if edges else "无（待补）",
               "nodes": nodes, "edges": edges}
    json.dump(payload, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("   写出", out)
    print("   状态分布:", payload["state_counts"])


if __name__ == "__main__":
    sys.exit(main())
