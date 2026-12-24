# -*- coding: utf-8 -*-
"""千界花园模拟器：把工程当作相互作用、可推导新结论的系统。
不创新内容，只做涌现推理。规则均为局部、无「全局合并」捷径——结论由规则传播得出。"""
import json

READY = {"complete", "open", "external"}   # external 不阻塞下游（是外部目标）
REQUIRED = {"prereq", "data", "acceptance"}   # 这些边传递阻塞


def load(path):
    g = json.load(open(path, encoding="utf-8"))
    return g["nodes"], _expand(g["nodes"], g["edges"])


def _expand(nodes, edges):
    real = list(nodes)
    out = []
    for e in edges:
        fs = real if e["from"] == "ALL" else [e["from"]]
        ts = real if e["to"] == "ALL" else [e["to"]]
        for a in fs:
            for b in ts:
                if a != b:
                    out.append({"from": a, "to": b, "type": e["type"]})
    return out


def _adj(edges, kinds):
    adj = {}
    for e in edges:
        if e["type"] in kinds:
            adj.setdefault(e["from"], set()).add(e["to"])
    return adj


def _rev(edges, kinds):
    r = {}
    for e in edges:
        if e["type"] in kinds:
            r.setdefault(e["to"], set()).add(e["from"])
    return r


def blocked_nodes(nodes):
    return set(n for n, s in nodes.items() if s["state"] in ("waiting_data", "waiting_external"))


BLOCK_MODES = ("any", "all", "majority")


def effectively_blocked(nodes, edges, mode="any"):
    """自身 blocked，或经必需边依赖被阻塞节点（不动点传播）。

    mode: any=任一上游阻塞即阻塞（旧口径）；all=全部上游阻塞才阻塞；
          majority=阻塞上游数严格超过一半才阻塞。
    """
    if mode not in BLOCK_MODES:
        raise ValueError("未知 mode=%r，可选 %s" % (mode, list(BLOCK_MODES)))
    rrev = _rev(edges, REQUIRED)
    eff = set(blocked_nodes(nodes))
    changed = True
    while changed:
        changed = False
        for n in sorted(rrev):
            if n in eff:
                continue
            ups = rrev[n]
            hit = sum(1 for u in ups if u in eff)
            if not hit:
                continue
            if mode == "any":
                take = True
            elif mode == "all":
                take = hit == len(ups)
            else:
                take = hit * 2 > len(ups)
            if take:
                eff.add(n)
                changed = True
    return eff


def consumers_of(nodes, edges, x):
    """x 沿必需边能影响到的全部下游（不含自身）。"""
    fwd = _adj(edges, REQUIRED)
    seen = set()
    st = [x]
    while st:
        a = st.pop()
        for b in fwd.get(a, ()):
            if b not in seen:
                seen.add(b)
                st.append(b)
    return seen


def unsound_nodes(nodes, edges):
    """open_vuln 沿任意边正向传播到下游：继承上游未修复失效模式。"""
    all_adj = _adj(edges, REQUIRED | {"sink", "schema", "audit"})
    src = set(n for n, s in nodes.items() if s.get("open_vuln"))
    uns = set(src)
    st = list(src)
    while st:
        a = st.pop()
        for b in all_adj.get(a, ()):
            if b not in uns:
                uns.add(b)
                st.append(b)
    return uns


def leverage(nodes, edges):
    eff = effectively_blocked(nodes, edges)
    table = []
    for b in blocked_nodes(nodes):
        aff = (consumers_of(nodes, edges, b) | {b}) & eff
        table.append((len(aff), b))
    table.sort(reverse=True)
    return table


def _all_edges(edges):
    out = []
    for e in edges:
        out.append((e["from"], e["to"]))
    return out


def simulate_budget(nodes, edges, max_b=4):
    """贪心：每步给「解锁下游最多」的阻塞节点注入一个协作者→state=ready。
    逐步报告解锁数（体现非加和协同）。"""
    import copy
    sim = copy.deepcopy(nodes)
    for n in sim:
        if sim[n]["state"] in ("waiting_data", "waiting_external"):
            sim[n] = dict(sim[n])
    curve = []
    eff0 = effectively_blocked(sim, edges)
    curve.append((0, len(eff0), None))
    for k in range(1, max_b + 1):
        eff = effectively_blocked(sim, edges)
        cur_blocked = [b for b in sorted(blocked_nodes(sim))
                     if sim[b]["state"] in ("waiting_data", "waiting_external")]
        if not cur_blocked:
            break
        best = None
        best_gain = -1
        for cand in cur_blocked:
            save = copy.deepcopy(sim[cand])
            sim[cand]["state"] = "complete"
            e2 = effectively_blocked(sim, edges)
            gain = len(eff) - len(e2)
            sim[cand] = save
            if gain > best_gain:
                best_gain, best = gain, cand
        sim[best]["state"] = "complete"
        eff = effectively_blocked(sim, edges)
        curve.append((k, len(eff), best))
    return curve


def _residual(sim_nodes, edges):
    return len(effectively_blocked(sim_nodes, edges))


def strategy(nodes, edges, mode="greedy", steps=None):
    """按不同排期策略逐个解锁阻塞源，返回每步剩余有效阻塞曲线 + 投放顺序。
    mode: greedy（杠杆优先）/ worst（反杠杆）/ fixed（字母序，模拟随手排期）。"""
    import copy
    sim = copy.deepcopy(nodes)
    blocked = sorted(b for b in blocked_nodes(nodes))
    if steps is None:
        steps = len(blocked)
    curve = [_residual(sim, edges)]
    order = []
    chosen = set()
    for _ in range(steps):
        cands = [b for b in blocked if b not in chosen and sim[b]["state"] in ("waiting_data", "waiting_external")]
        if not cands:
            break
        if mode in ("greedy", "worst"):
            best = None
            bestv = None
            for c in cands:
                s2 = copy.deepcopy(sim)
                s2[c]["state"] = "complete"
                v = _residual(s2, edges)
                better = (bestv is None) if mode == "greedy" else (bestv is None)
                if bestv is None:
                    bestv, best = v, c
                elif mode == "greedy" and v < bestv:
                    bestv, best = v, c
                elif mode == "worst" and v > bestv:
                    bestv, best = v, c
        else:  # fixed：字母序，忽略结构
            best = cands[0]
        chosen.add(best)
        order.append(best)
        sim[best]["state"] = "complete"
        curve.append(_residual(sim, edges))
    return {"mode": mode, "curve": curve, "order": order,
            "area": sum(curve[1:]),                       # 累计「阻塞·步」残量，越低越好
            "steps_to_clear": (next((i for i, v in enumerate(curve) if v == 0), None))}


def compare_strategies(nodes, edges):
    return {m: strategy(nodes, edges, m) for m in ("greedy", "worst", "fixed")}


def merge_clusters(nodes, sims, edges):
    """结构同构簇（Jaccard>=0.8）中，进一步筛「阻塞原因相同」的真合并候选。"""
    from itertools import combinations
    adj_pairs = {}
    for s, a, b in sims:
        adj_pairs.setdefault(a, set()).add(b)
        adj_pairs.setdefault(b, set()).add(a)
    reason = {}
    for n in nodes:
        st = nodes[n]["state"]
        reason[n] = st if st in ("waiting_data", "waiting_external") else None
    # 枢纽 = 在必需边中作为「供给方」出现于 >1/3 节点 → 其下游与所有人相交，非冗余信号
    fwd = _adj(edges, REQUIRED)
    nn = len(nodes)
    hubs = set(n for n, s in fwd.items() if len(s) > nn // 3)
    seen = set()
    clusters = []
    for a in adj_pairs:
        for b in adj_pairs[a]:
            key = tuple(sorted((a, b)))
            if key in seen:
                continue
            seen.add(key)
            same_cause = bool(reason[a]) and reason[a] == reason[b]
            sd = sorted((consumers_of(nodes, edges, a) & consumers_of(nodes, edges, b)) - hubs)
            su = sorted((_rev(edges, REQUIRED).get(a, set()) & _rev(edges, REQUIRED).get(b, set())) - hubs)
            clusters.append({"pair": key, "same_cause": same_cause, "hubs": sorted(hubs),
                             "shared_downstream": sd, "shared_upstream": su})
    # 「值得合并」= 同因被卡，或（排除枢纽后）共享≥2个真实下游/上游。
    # 任一端是枢纽（喂全局的门禁/流水线）不参与去冗余——它不是「同类研究线」。
    for c in clusters:
        a, b = c["pair"]
        if a in hubs or b in hubs:
            c["merge_worthy"] = False
            continue
        c["merge_worthy"] = c["same_cause"] or len(c["shared_downstream"]) >= 2 or len(c["shared_upstream"]) >= 2
    return clusters
