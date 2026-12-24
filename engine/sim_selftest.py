# -*- coding: utf-8 -*-
"""自检：小图上断言已知推导结果。体系对自己也生效——先证明引擎正确，再喂真实数据。"""
import sim_engine as E

# 合成图：A(waiting_data) --data--> B(open) --acceptance--> C(open)
nodes = {
    "A": {"state": "waiting_data", "open_vuln": None},
    "B": {"state": "open", "open_vuln": None},
    "C": {"state": "open", "open_vuln": None},
    "D": {"state": "complete", "open_vuln": "SID-F8"},
    "E": {"state": "open", "open_vuln": None},
}
edges = [
    {"from": "A", "to": "B", "type": "data"},
    {"from": "B", "to": "C", "type": "acceptance"},
    {"from": "D", "to": "E", "type": "data"},
]

fail = 0


def chk(name, got, exp):
    global fail
    ok = got == exp
    if not ok:
        fail += 1
    print("  [%s] %-28s got=%s exp=%s" % ("OK" if ok else "XX", name, got, exp))


# 1. 直接阻塞
chk("blocked_nodes", E.blocked_nodes(nodes), {"A"})

# 2. 有效阻塞：A 阻塞 → 经 data 传导给 B → 经 acceptance 传导给 C
eff = E.effectively_blocked(nodes, edges)
chk("effectively_blocked(transitive)", eff, {"A", "B", "C"})

# 3. 失效传播：D 有 open_vuln → 传给 E；但不传给 A/B/C（无路径）
uns = E.unsound_nodes(nodes, edges)
chk("unsound(vuln-propagation)", uns, {"D", "E"})

# 4. 杠杆：解除 A 一次解锁 {A,B,C}=3
lev = E.leverage(nodes, edges)
chk("leverage_top", lev[0], (3, "A"))

# 5. 预算协同：B=1 投 A → eff 从 3 降到 0（A 是唯一源头）
curve = E.simulate_budget(nodes, edges, max_b=2)
chk("budget0_eff", curve[0][1], 3)
chk("budget1_target", curve[1][2], "A")
chk("budget1_eff", curve[1][1], 0)

# 6. 合并判据：同因被卡算，结构相似但枢纽端不算
nodes2 = {
    "HUB": {"state": "complete", "open_vuln": None},
    "A": {"state": "waiting_data", "open_vuln": None},
    "B": {"state": "waiting_data", "open_vuln": None},
    "C": {"state": "open", "open_vuln": None},
}
edges2 = [
    {"from": "HUB", "to": "ALL", "type": "prereq"},  # HUB 喂全部 → 枢纽
    {"from": "A", "to": "C", "type": "data"},
    {"from": "B", "to": "C", "type": "data"},
]
ex2 = E._expand(nodes2, edges2)
# 结构相似对：A~B（同因）、A~HUB、B~HUB（枢纽端应否决）
sims2 = [(0.9, "A", "B"), (0.9, "A", "HUB"), (0.9, "B", "HUB")]
cl2 = E.merge_clusters(nodes2, sims2, ex2)
worthy2 = sorted(tuple(sorted(c["pair"])) for c in cl2 if c["merge_worthy"])
chk("merge_same_cause_only", worthy2, [("A", "B")])
chk("hub_excluded", all("HUB" not in w for w in worthy2), True)

# 7. 策略反事实：杠杆优先的累计阻塞残量 应 ≤ 反杠杆
nodes3 = {
    "S1": {"state": "waiting_data", "open_vuln": None},   # 解锁它恢复一大片
    "S2": {"state": "waiting_data", "open_vuln": None},
    "L1": {"state": "open", "open_vuln": None},
    "L2": {"state": "open", "open_vuln": None},
    "D1": {"state": "open", "open_vuln": None},
}
edges3 = [
    {"from": "S1", "to": "L1", "type": "data"},
    {"from": "S1", "to": "L2", "type": "data"},
    {"from": "S1", "to": "D1", "type": "data"},
    {"from": "S2", "to": "L1", "type": "data"},
]
ex3 = E._expand(nodes3, edges3)
cmp3 = E.compare_strategies(nodes3, ex3)
chk("greedy_area_le_worst", cmp3["greedy"]["area"] <= cmp3["worst"]["area"], True)
chk("greedy_clears_first_S1", cmp3["greedy"]["order"][0], "S1")

# ---------- sim_analyze：环检测 / 渗流 / 敏感性 ----------
import sim_analyze as A

# 已知环 A→B→C→A，外加一对互引 X↔Y，再加一条无害单向边 Z→A
an = ["A", "B", "C", "X", "Y", "Z"]
ae = [("A", "B", 1), ("B", "C", 1), ("C", "A", 1),
      ("X", "Y", 2), ("Y", "X", 2), ("Z", "A", 1)]
comps, loops = A.cycles(an, ae)
sizes = sorted(len(c) for c in comps)
chk("scc_sizes_known", sizes, [2, 3])
chk("no_selfloop", loops, [])
mutual = sorted({tuple(sorted((a, b))) for a, b, _ in ae if (b, a) in {(x, y) for x, y, _ in ae}})
chk("mutual_pair_found", mutual, [("X", "Y")])
asym = [e for e in ae if tuple(sorted((e[0], e[1]))) not in set(mutual)]
ac, _ = A.cycles(an, asym)
chk("asym_cycle_only_ABC", [sorted(c) for c in ac], [["A", "B", "C"]])
# 负向对照：拆掉回边 C→A，同一批节点必须报 0 环（检测器不是永远报警）
ae_dag = [e for e in ae if (e[0], e[1]) != ("C", "A")]
mutual_dag = sorted({tuple(sorted((a, b))) for a, b, _ in ae_dag
                     if (b, a) in {(x, y) for x, y, _ in ae_dag}})
asym_dag = [e for e in ae_dag if tuple(sorted((e[0], e[1]))) not in set(mutual_dag)]
dc, _ = A.cycles(an, asym_dag)
chk("dag_no_cycle_NEGATIVE", dc, [])

# SCC 覆盖不变式：每节点恰好出现一次
flat = [n for c in A.scc(an, {v: sorted({b for a, b, _ in ae if a == v}) for v in an})
        for n in c]
chk("scc_partition_exact", sorted(flat), sorted(an))

# 渗流：星形图上，摘枢纽 vs 摘叶子
sn = ["H"] + ["L%d" % i for i in range(8)]
se = [("L%d" % i, "H", 1) for i in range(8)]
pr = A.percolation(sn, se, [1, 2], seed=7, trials=12)
chk("star_hub_strike_collapses", pr["hub"]["p50"][1], 1)
chk("star_leaf_strike_holds", pr["random"]["p50"][1], 8)
pr2 = A.percolation(sn, se, [1, 2], seed=7, trials=12)
chk("percolation_seed_deterministic", pr2["hub"]["p50"], pr["hub"]["p50"])

# 敏感性：阈值升高，边数只能不增
rows, h_all, h_th2 = A.sensitivity(an + ["W"], ae + [("W", "A", 1)])
cnts = [r[1] for r in rows[:4]]
chk("threshold_monotone_edges", all(cnts[i] >= cnts[i + 1] for i in range(len(cnts) - 1)), True)
chk("threshold_th5_subset", cnts[3] <= len(ae), True)

# ---------- 阻塞语义三口径（实验 1 高估阻塞后的口径摊开） ----------
bn = {"X": {"state": "open"}, "Y": {"state": "open"},
      "B1": {"state": "waiting_data"}, "B2": {"state": "waiting_data"},
      "O": {"state": "complete"}}
be = [{"from": "B1", "to": "X", "type": "data"}, {"from": "B2", "to": "X", "type": "data"},
      {"from": "B1", "to": "Y", "type": "data"}, {"from": "O", "to": "Y", "type": "data"}]
chk("mode_any_blocks_partial", "Y" in E.effectively_blocked(bn, be, "any"), True)
chk("mode_all_allows_partial", "Y" in E.effectively_blocked(bn, be, "all"), False)
chk("mode_majority_allows_half", "Y" in E.effectively_blocked(bn, be, "majority"), False)
chk("mode_all_blocks_full", "X" in E.effectively_blocked(bn, be, "all"), True)
try:
    E.effectively_blocked(bn, be, "whatever")
    chk("mode_invalid_rejected", "no-raise", "ValueError")
except ValueError:
    chk("mode_invalid_rejected", "ValueError", "ValueError")
chk("mode_default_is_any", E.effectively_blocked(bn, be),
    E.effectively_blocked(bn, be, "any"))

print("\nselftest:", "PASS" if fail == 0 else "FAIL=%d" % fail)
raise SystemExit(0 if fail == 0 else 1)
