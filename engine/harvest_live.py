#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""harvest_live.py — 从 GitHub API 实时收割仓状态，重建 graph 节点（数据保鲜）。

为什么需要：data/graph.json 是 2026-12-11 的 35 节点快照；账号已 121+ 仓，
且新仓（vehicle-universal-ir / bioir-spec / heng 等）不在图里 —— 模拟器在**过期世界**
上推导涌现结论，结论本身就会过期。

规则（可复算，写进 payload 元数据）：
  state 由 `classify_state()` 判定（纯函数，见该函数注释），只有四种取值：
    archived                          -> "archived"
    最后一次**非 ci:** 提交距今 > STALE_DAYS -> "stale"
    最近 90 条全是 ci: / 日期不可解析      -> "unknown"（不参与阈值判定，也不回落到污染值）
    其余                               -> "open"
  STALE_DAYS 默认 7 天，可用环境变量 GARDEN_STALE_DAYS 覆盖（阈值写进 payload，
  换阈值即换结论，所以必须随快照记录，不能只留在代码里）。
  CI 与否记在节点的 `ci` 布尔字段，**不占 state**（曾有 "ready" 一说，实际不产出，已删）。
  新鲜度来源记在 `freshness_source`：commits / no_signal / fallback_pushed_at /
  unparseable / archived —— API 失败时回落到被污染的 pushed_at，必须留痕可审计。
  依赖边：**保留人工建模边**（README 已声明是建模假设），新仓默认无边，
  由 --edges 文件增量补充；收割器绝不臆造边。

输出：data/graph_live.json（不覆盖 data/graph.json，保留历史对照）。
"""
from __future__ import annotations

import argparse
import base64
import collections
import json
import math
import os
import subprocess
import sys
import time
import urllib.request

OWNER = None  # 运行时从 remote/env 推断，绝不写死登录名
# 阈值来源：本账号 134 仓最旧非 ci 提交 = 11.2 天前（全账号建号约两周），
# 故 90 天无区分度。取 7 天以在观测分布上真正分层；改此值须同时改报告口径。
STALE_DAYS = int(os.environ.get("GARDEN_STALE_DAYS", "7"))
# 每仓拉取的提交页数（1 页 = 30 条）。影响"能否识别铺量"与"是否超时"，
# 属于结论口径的一部分，因此写进 payload 而不是只留在代码里。
COMMIT_PAGES = int(os.environ.get("GARDEN_COMMIT_PAGES", "1"))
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


def fetch_commits(repo, tok, pages=3):
    """返回 [(date, 首行消息)]（新→旧）；API 完全失败返回 None（与"空仓"区分）。"""
    out = []
    for page in range(1, pages + 1):
        try:
            cs = gh("/repos/%s/%s/commits?per_page=30&page=%d" % (OWNER, repo, page), tok)
        except Exception:
            return out or None
        if not isinstance(cs, list) or not cs:
            break
        for c in cs:
            out.append((c["commit"]["committer"]["date"],
                        (c.get("commit", {}).get("message") or "").splitlines()[0]))
    return out or []


def sweep_messages(commits_by_repo, min_share=0.25, min_repos=8):
    """找出**账号级铺量提交**：同一条消息出现在足够多的仓里。

    为什么不能只按前缀黑名单：实测本账号的假新鲜度有两个来源，第二个是前缀法漏掉的——
      1) `ci: GHCR 容器快照（全账号发布计划）` 等 116 仓批量 CI 提交；
      2) `docs(readme): 补统一状态头（账号入口与状态）`、
         `docs(license): 补 CC BY 4.0 许可证` ——同样是全账号机械铺量，
         但前缀是 `docs(...)`，任何前缀清单都会漏。
    所以判据换成数据驱动：一条消息覆盖了 ≥ min(min_repos, min_share×仓数) 个仓，
    它就是自动化行为，不代表该仓有真实活动。阈值与命中清单写进 payload，可复核。
    """
    n = max(1, len(commits_by_repo))
    where = collections.defaultdict(set)
    for repo, cs in commits_by_repo.items():
        for _date, msg in (cs or []):
            where[msg].add(repo)
    cut = max(int(min_repos), int(math.ceil(min_share * n)))
    sweeps = {m for m, rs in where.items() if len(rs) >= cut}
    return sweeps, cut, {m: len(rs) for m, rs in where.items() if len(rs) >= 2}


AUTOMATION_PREFIXES = ("ci:",)      # 便宜的先过滤；剩下的交给铺量检测


def pick_real_push(commits, sweeps):
    """取最后一次**非自动化**提交：跳过 ci: 前缀与铺量消息。

    返回 (date 或 "NO_SIGNAL" 或 None, 被跳过的条数)。
    """
    if commits is None:
        return None, 0
    skipped = 0
    for date, msg in commits:
        if msg.startswith(AUTOMATION_PREFIXES) or msg in sweeps:
            skipped += 1
            continue
        return date, skipped
    return "NO_SIGNAL", skipped


def last_real_push(repo, tok):
    """兼容旧调用点：单仓视角的最后一次非 ci: 提交（不做铺量识别）。

    保留是为了不破坏既有引用；**主流程已改用 fetch_commits + pick_real_push**，
    因为这个单仓视角正是"0 stale"假信号的来源之一。
    """
    cs = fetch_commits(repo, tok)
    if cs is None:
        return None
    for date, msg in cs:
        if not msg.startswith(AUTOMATION_PREFIXES):
            return date
    return "NO_SIGNAL"      # 最近 90 条全是 ci: —— 显式未知，不回落到污染值


def has_ci(repo, tok):
    st = gh("/repos/%s/%s/contents/.github/workflows" % (OWNER, repo), tok)
    return isinstance(st, list) and any(x.get("name", "").endswith(".yml") for x in st)


def _age_days(iso, now):
    try:
        return (time.mktime(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")) - now) / 86400.0
    except Exception:
        return None


def classify_state(archived, last_real, pushed, now, stale_days=STALE_DAYS):
    """把一个仓判成 open/stale/archived/unknown —— 纯函数，不联网，可单测。

    `last_real` 三态必须区分开，否则会静默产出假结论：
      * 日期串          → 正常口径（最后一次非 ci: 提交）
      * "NO_SIGNAL"     → 最近 90 条全是 ci: → **未知**，绝不回落到被污染的 pushed_at
      * None（API 失败）→ 只能回落到 pushed_at，但必须标记 source，让快照可审计

    历史 bug（本函数就是为了修它）：NO_SIGNAL 分支把 real_age 设成 None 后，
    下游无条件 `round(real_age, 1)` → 整个收割 TypeError 崩溃。
    """
    if archived:
        return {"state": "archived", "real_age": _age_days(pushed, now),
                "real_iso": pushed, "source": "archived"}
    if last_real == "NO_SIGNAL":
        return {"state": "unknown", "real_age": None,
                "real_iso": pushed, "source": "no_signal"}
    iso = last_real or pushed
    src = "commits" if last_real else "fallback_pushed_at"
    age = _age_days(iso, now)
    if age is None:
        return {"state": "unknown", "real_age": None, "real_iso": pushed,
                "source": "unparseable"}
    return {"state": "stale" if age < -float(stale_days) else "open",
            "real_age": age, "real_iso": iso, "source": src}


def build_nodes(repos, commits_by_repo, sweeps, now):
    """联网与离线两条路径共用同一判定，避免"对照跑的是另一套代码"。"""
    nodes = {}
    for r in repos:
        name = r["name"]
        pushed = r.get("pushed_at") or r.get("updated_at")
        archived = bool(r.get("archived"))
        cs = None if archived else commits_by_repo.get(name)
        real, skipped = (None, 0) if archived else pick_real_push(cs, sweeps)
        cls = classify_state(archived, real, pushed, now)
        nodes[name] = {"name": name, "state": cls["state"], "pushed_at": pushed,
                       "last_real_push": cls["real_iso"],
                       "automation_commits_skipped": skipped,
                       "real_age_days": (None if cls["real_age"] is None
                                         else round(cls["real_age"], 1)),
                       "freshness_source": cls["source"],
                       "language": r.get("language"), "size_kb": r.get("size"),
                       "fork": r.get("fork", False)}
    return nodes


def main_offline(a):
    """从提交缓存重算：同一天、同一份数据，只换判据 —— 这才是有效对照。

    直接对比两次联网结果不行：两次抓取之间账号本身又在动，
    分不清差异来自"铺量识别"还是"这两天真有人提交"。
    """
    with open(a.from_cache, encoding="utf-8") as fh:
        cache = json.load(fh)
    repos = cache["repos"]
    commits_by_repo = cache["commits"]
    now = time.mktime(time.strptime(cache["harvested_at"], "%Y-%m-%dT%H:%M:%SZ"))
    if a.no_sweep:
        sweeps, cut, hit_stats = set(), 0, {}
        print("   口径 = **对照**：仅按 %s 前缀过滤（不做铺量识别）" % (AUTOMATION_PREFIXES,))
    else:
        sweeps, cut, hit_stats = sweep_messages(
            commits_by_repo, min_share=a.sweep_min_share, min_repos=a.sweep_min_repos)
        print("   口径 = 铺量识别，阈值 %d 仓，命中 %d 条" % (cut, len(sweeps)))
    nodes = build_nodes(repos, commits_by_repo, sweeps, now)
    for n, ci in (cache.get("ci") or {}).items():
        if n in nodes:
            nodes[n]["ci"] = ci
    counts = {s: sum(1 for m in nodes.values() if m["state"] == s)
              for s in ("open", "stale", "archived", "unknown")}
    print("   状态分布 =", counts, "｜ 节点 =", len(nodes))
    print("   （缓存时刻 %s，未联网；CI 沿用缓存值）" % cache["harvested_at"])
    if a.out:
        payload = {"harvested_at": cache["harvested_at"], "recomputed_from_cache": True,
                   "sweep_mode": ("prefix-only" if a.no_sweep else "sweep-aware"),
                   "sweep_threshold_repos": cut, "sweep_message_count": len(sweeps),
                   "stale_threshold_days": STALE_DAYS, "node_count": len(nodes),
                   "state_counts": counts,
                   "nodes": nodes, "edges": [], "edge_count": 0,
                   "edge_provenance": "离线重算不产出边（边需 --edges 显式提供）"}
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        print("   写出", a.out)
    return 0


def main():
    global OWNER
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--edges", default=None, help="JSON: [{from,to,kind,note}] 增量边")
    ap.add_argument("--from-cache", default=None,
                    help="离线重算：读 commits_live.json，不联网（用于判据 A/B 对照）")
    ap.add_argument("--no-sweep", action="store_true",
                    help="关掉铺量识别（只按 ci: 前缀过滤）——对照口径，勿用于结论")
    ap.add_argument("--sweep-min-repos", type=int, default=8)
    ap.add_argument("--sweep-min-share", type=float, default=0.25)
    a = ap.parse_args()

    if a.from_cache:
        return main_offline(a)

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
    # 第一遍：先把提交历史全部拉下来（铺量识别必须看到**跨仓分布**，
    # 单仓视角永远识别不出"这是账号级机械提交而不是本仓活动"）
    commits_by_repo = {}
    for r in repos:
        if r.get("archived"):
            continue
        # 1 页 = 最近 30 条，够用且能让整轮收割落在单次命令内（2 页时 122×2 次请求
        # 实测超出时间上限）。铺量提交都发生在近两天，30 条足以覆盖；
        # 极端情形（某仓最近 30 条全是自动化）会得到 NO_SIGNAL → unknown，
        # 方向是保守的：宁可标未知，也不把被污染的 pushed_at 当成活动。
        commits_by_repo[r["name"]] = fetch_commits(r["name"], tok, pages=COMMIT_PAGES)
        time.sleep(0.05)
    sweeps, cut, hit_stats = sweep_messages(commits_by_repo)
    print("   铺量消息 =", len(sweeps), "条（阈值 %d 仓），示例: %s"
          % (cut, " / ".join(sorted(sweeps, key=lambda m: -hit_stats[m])[:3])[:150]))
    nodes = build_nodes(repos, commits_by_repo, sweeps, now)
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

    # 原始提交落盘：有了它，"要不要算铺量"这类判据变更可以**离线重算做 A/B 对照**，
    # 不必重新联网，也不会把"判据改动"和"这两天真有提交"混在一起。
    data_dir = (os.path.dirname(os.path.abspath(a.out)) if a.out
                else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "data"))
    cache = os.path.join(data_dir, "commits_live.json")
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump({"harvested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "sweep_threshold_repos": cut,
                   "sweeps": sorted(sweeps),
                   "repos": [{"name": r["name"], "archived": bool(r.get("archived")),
                              "pushed_at": r.get("pushed_at"), "language": r.get("language"),
                              "size": r.get("size"), "fork": bool(r.get("fork"))}
                             for r in repos],
                   "ci": {n: m.get("ci") for n, m in nodes.items()},
                   "commits": commits_by_repo}, fh, ensure_ascii=False)
    print("   提交缓存 =", os.path.basename(cache), "（可 --from-cache 离线重算）")

    edges = []
    if a.edges and os.path.exists(a.edges):
        with open(a.edges, encoding="utf-8") as fh:
            edges = json.load(fh)
        print("   增量边 =", len(edges), "条（来自 %s）" % os.path.basename(a.edges))

    out = a.out or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "data", "graph_live.json")
    payload = {"harvested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "owner": OWNER, "node_count": len(nodes),
               "stale_threshold_days": STALE_DAYS,
               "commit_pages_per_repo": COMMIT_PAGES,
               "sweep_detection": {
                   "threshold_repos": cut,
                   "sweep_message_count": len(sweeps),
                   "excluded_messages": [{"message": m, "repos": hit_stats[m]}
                                         for m in sorted(sweeps,
                                                         key=lambda x: -hit_stats[x])][:12],
                   "why": "pushed_at 被账号级批量提交刷新；仅按 ci: 前缀过滤仍漏 "
                          "docs(readme)/docs(license) 一类的铺量提交",
               },
        "state_counts": {s: sum(1 for m in nodes.values() if m["state"] == s)
                         for s in ("open", "stale", "archived", "unknown")},
               "edge_count": len(edges),
               "edge_provenance": "人工建模（收割器不臆造边）" if edges else "无（待补）",
               "nodes": nodes, "edges": edges}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("   写出", out)
    print("   状态分布:", payload["state_counts"])


if __name__ == "__main__":
    sys.exit(main())
