"""harvest_edges.py — 从 README 抽取**可核验的共引用边**，替代人工臆造依赖。

原则：
  * 只记录"仓 A 的 README 提到了仓 B 的完整仓名"这种可复查的事实，
    kind = "ref"，带提及次数与首个上下文片段。
  * 不推断语义（不假装是数据依赖/必需依赖）。人工建模的 required 边
    仍留在 data/graph.json，两套世界分开使用，互不冒充。
  * 输出 data/edges_live.json，供收割器 --edges 注入新节点集。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

OWNER = None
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
    return url.split("github.com")[-1].strip("/").split("/")[0]


def gh_raw(path, tok, accept="application/vnd.github.raw+json"):
    req = urllib.request.Request(API + path, headers={
        "Authorization": "Bearer " + tok, "Accept": accept})
    for k in range(6):
        try:
            return urllib.request.urlopen(req, timeout=90).read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 403:
                time.sleep(5 + 5 * k)
                continue
            if e.code == 404:
                return None
            raise
        except Exception:
            time.sleep(2 + 2 * k)
    return None


def main():
    global OWNER
    tok = token()
    OWNER = owner()
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    live = os.path.join(here, "data", "graph_live.json")
    if not os.path.exists(live):
        raise SystemExit("先跑 harvest_live.py 生成 data/graph_live.json")
    names = sorted(json.load(open(live, encoding="utf-8"))["nodes"].keys())
    print("   候选仓名 =", len(names))

    # 长名优先匹配，避免 "heng" 抢走 "evidence-schema" 之类的子串
    by_len = sorted(names, key=len, reverse=True)
    edges = {}
    scanned = 0
    for src in by_len:                       # 短名放后面，长名先占位
        body = gh_raw("/repos/%s/%s/readme" % (OWNER, src), tok)
        scanned += 1
        if not body:
            continue
        body_l = body.lower()
        claimed = []                         # [(start, end, name)] 防止短名命中长名内部
        for dst in by_len:
            if dst == src:
                continue
            pat = re.compile(r"(?<![0-9a-z_.-])" + re.escape(dst.lower()) + r"(?![0-9a-z_.-])")
            ms = list(pat.finditer(body_l))
            if not ms:
                continue
            # URL 内的命中＝导航（横幅"账户主页/全目录"），正文命中＝真引用
            prose = []
            for m in ms:
                head = body_l[max(0, m.start() - 22):m.start()]
                if "github.com/" in head or "http://" in head or "://" in head[-9:]:
                    continue
                prose.append(m)
            if not prose:
                continue                     # 只出现在链接里 → 丢弃
            if all(any(x.start() >= c[0] and x.end() <= c[1] for c in claimed) for x in prose):
                continue                     # 全部命中都在更长名内部 → 不算独立提及
            claimed.append((prose[0].start(), prose[0].end(), dst))
            line = next((l.strip() for l in body.splitlines()
                         if dst.lower() in l.lower() and "github.com/" not in l.lower()),
                        body.splitlines()[0].strip())[:110]
            key = (src, dst)
            if key not in edges:
                edges[key] = {"from": src, "to": dst, "kind": "ref",
                              "mentions": len(prose), "sample": line}
            else:
                edges[key]["mentions"] += len(prose)
        if scanned % 25 == 0:
            print("   已扫 %d/%d，边 %d 条" % (scanned, len(by_len), len(edges)))
        time.sleep(0.1)

    out = os.path.join(here, "data", "edges_live.json")
    payload = sorted(edges.values(), key=lambda e: (-e["mentions"], e["from"], e["to"]))
    json.dump(payload, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("   写出", out)
    print("   节点 =", len(names), " 有向边 =", len(payload))
    if payload:
        print("   提及最多前 8:")
        for e in payload[:8]:
            print("     %-30s -> %-28s x%-3d %s" % (e["from"], e["to"], e["mentions"], e["sample"][:58]))


if __name__ == "__main__":
    sys.exit(main())
