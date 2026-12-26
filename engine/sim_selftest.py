# -*- coding: utf-8 -*-
"""自检：小图上断言已知推导结果。体系对自己也生效——先证明引擎正确，再喂真实数据。"""
import io
import math
import os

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

# ---------- 新鲜度判定（harvest_live.classify_state，修 round(None) 崩溃） ----------
import time as _t
import harvest_live as _hl

import calendar as _cal
_now = _cal.timegm(_t.strptime("2026-12-26T00:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))
# 基准时刻必须与用例日期同源：曾因随手写死 1766000000（实为 2025-12-17）
# 让 2026 年的日期全变成"未来"，stale 判定集体失效。


def _iso(days):
    return _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(_now - days * 86400))


chk("stale_by_real_commit", _hl.classify_state(False, _iso(200), _iso(0.0), _now)["state"],
    "stale")
chk("fresh_commit_open", _hl.classify_state(False, _iso(3), _iso(0.0), _now)["state"], "open")
# 关键回归：pushed_at 被批量 ci: 提交刷新成"刚刚"，真提交很久以前 -> 必须判 stale
chk("ci_push_disguise_detected",
    _hl.classify_state(False, _iso(200), _iso(0.0), _now)["state"] != "open", True)
_ns = _hl.classify_state(False, "NO_SIGNAL", _iso(0.0), _now)
chk("all_ci_only_unknown", _ns["state"], "unknown")
chk("all_ci_only_age_is_none", _ns["real_age"], None)
chk("no_signal_source_tag", _ns["source"], "no_signal")
chk("archived_wins_over_age", _hl.classify_state(True, None, _iso(0.0), _now)["state"],
    "archived")
_fb = _hl.classify_state(False, None, _iso(0.0), _now)
chk("api_fail_falls_back_but_tagged", _fb["source"], "fallback_pushed_at")
chk("unparseable_date_unknown",
    _hl.classify_state(False, "not-a-date", _iso(1), _now)["state"], "unknown")
chk("threshold_moves_verdict",
    _hl.classify_state(False, _iso(20), _iso(0.0), _now, stale_days=30)["state"], "open")

# ---------- 账号级铺量识别（ci: 前缀法漏掉的那一类） ----------
_by_repo = {
    "a": [("2026-12-25T00:00:00Z", "docs(readme): 统一状态头"),
          ("2026-12-24T20:00:00Z", "ci: GHCR 快照"),
          ("2026-11-01T00:00:00Z", "feat: 真实改动 A")],
    "b": [("2026-12-25T00:00:00Z", "docs(readme): 统一状态头"),
          ("2026-12-24T20:00:00Z", "ci: GHCR 快照")],
    "c": [("2026-12-25T00:00:00Z", "docs(readme): 统一状态头"),
          ("2026-10-05T00:00:00Z", "fix: 真实改动 C")],
    "d": [("2026-12-20T00:00:00Z", "docs(readme): 只有三个仓用"),
          ("2026-12-01T00:00:00Z", "chore: 独立改动")],
}
_sw, _cut, _hits = _hl.sweep_messages(_by_repo, min_share=0.5, min_repos=2)
chk("sweep_threshold_counts_repos", _cut, 2)
chk("sweep_detected", "docs(readme): 统一状态头" in _sw, True)
chk("sweep_not_confused_with_solo", "chore: 独立改动" in _sw, False)
chk("sweep_stats_recorded", _hits.get("docs(readme): 统一状态头"), 3)
chk("sweep_single_repo_ignored", "docs(readme): 只有三个仓用" in _sw, False)

_d1, _sk1 = _hl.pick_real_push(_by_repo["a"], _sw)
chk("picks_last_non_sweep_commit", _d1, "2026-11-01T00:00:00Z")
chk("skips_both_kinds", _sk1, 2)
_d2, _sk2 = _hl.pick_real_push(_by_repo["b"], _sw)
chk("all_automation_is_no_signal", _d2, "NO_SIGNAL")
# 未达阈值的相似消息**不算**铺量：d 仓取到的应是它自己最新那条（2026-12-20）
_d4, _sk4 = _hl.pick_real_push(_by_repo["d"], _sw)
chk("non_sweep_message_counts_as_activity", _d4, "2026-12-20T00:00:00Z")
chk("non_sweep_nothing_skipped", _sk4, 0)
chk("api_none_propagates", _hl.pick_real_push(None, _sw), (None, 0))
# 关键：铺量仓必须被判 stale，而不是"刚刚"
_s = _hl.classify_state(False, _d1, _iso(0.0), _now, stale_days=7)
chk("swept_repo_now_stale", _s["state"], "stale")

# ---------- 休眠仓处置分层（把"一半是脚手架"这句过度声称按回事实） ----------
import triage_dormant as _td

_row = lambda **kw: dict({"name": "x", "age_days": 11.0, "commits": [], "size_kb": 80,
                          "language": "Python", "in_edges": 4, "out_edges": 2,
                          "struct_twins": 0}, **kw)
_sw_s = {"docs(readme): 铺量"}
_s1 = _td.triage(_row(commits=[("2026-12-01T00:00:00Z", "feat: 真改动"),
                               ("2026-12-25T00:00:00Z", "docs(readme): 铺量")]), _sw_s)
chk("triage_has_real_activity_keeps", _s1["disposition"], "KEEP_LABELLED")
chk("triage_counts_only_non_sweep", _s1["real_commits_in_window"], 1)
chk("triage_last_real_skips_sweep", _s1["last_real"], "2026-12-01T00:00:00Z")
_s2 = _td.triage(_row(commits=[("2026-12-25T00:00:00Z", "docs(readme): 铺量")]), _sw_s)
chk("triage_all_sweep_needs_review", _s2["disposition"], "REVIEW")
_s3 = _td.triage(_row(size_kb=5, commits=[("2026-12-01T00:00:00Z", "x")]), _sw_s)
chk("triage_tiny_needs_review", _s3["disposition"], "REVIEW")
_s4 = _td.triage(_row(name="someone.github.io", size_kb=5,
                      commits=[("2026-12-01T00:00:00Z", "x")]), _sw_s)
chk("triage_profile_repo_annotated", "小≠可删" in _s4["rationale"], True)
_s5 = _td.triage(_row(struct_twins=3, in_edges=1, out_edges=1,
                      commits=[("2026-12-01T00:00:00Z", "x")]), _sw_s)
chk("triage_twin_isolated_merge", _s5["disposition"], "MERGE_CANDIDATE")
_s6 = _td.triage(_row(struct_twins=3, in_edges=9, out_edges=4,
                      commits=[("2026-12-01T00:00:00Z", "x")]), _sw_s)
chk("triage_twin_connected_not_merge", _s6["disposition"], "KEEP_LABELLED")
# 台账落盘后必须与分层结果一致（防止 CSV 与代码各说各话）
import csv as _csv
_tp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "ledger", "dormant_triage.csv")
if os.path.exists(_tp):
    with io.open(_tp, encoding="utf-8-sig") as _fh:
        _csvrows = list(_csv.DictReader(_fh))
    chk("triage_csv_row_count", len(_csvrows), len(_td.build()[0]))
    chk("triage_csv_no_archive_verdict",
        [r["repo"] for r in _csvrows if r["disposition"] == "ARCHIVE"], [])

# ---------- SIM-002：残差归因 + 候选模型类比较 ----------
# 这两条此前没有自检覆盖：分解能算、变点能找，但没人证明它算对；
# 候选比较上线后如果只靠人工看报告，等于没门禁。
import residual_attribution as _ra
import model_class_compare as _mc

# 分解：残差完全由参数通道解释 -> parameter 应占满，model_form 与 drift 应接近 0
_sr = [0.1 * (i + 1) for i in range(20)]
_dec = _ra.decompose(_sr, [[v] for v in _sr], [[0.0] for _ in _sr])
chk("sim002_param_dominant", round(_dec["parameter"], 4), 1.0)
chk("sim002_form_zero", round(_dec["model_form"], 4), 0.0)
chk("sim002_drift_zero", round(_dec["state_drift"], 4), 0.0)

# CUSUM：平稳序列不报警，阶跃必须报警
_flat = [0.01 * ((i % 7) - 3) for i in range(40)]
chk("sim002_cusum_flat_quiet", _ra.cusum(_flat, 0.5, 5.0), [])
chk("sim002_cusum_step_fires", len(_ra.cusum([0.0] * 20 + [10.0] * 20, 0.5, 5.0)) >= 1, True)

# 候选比较：确定性数据，真结构含 sin 项
_sx = [0.1 * i for i in range(60)]
_sy = [1.0 + 0.5 * t + 0.3 * math.sin(t) + 0.01 * ((-1) ** i) for i, t in enumerate(_sx)]
_c3 = [{"id": "linear", "X": [[t] for t in _sx]},
       {"id": "quadratic", "X": [[t, t * t] for t in _sx]},
       {"id": "sine", "X": [[t, math.sin(t)] for t in _sx]}]
_rc = _mc.compare(_sy, _c3, 1.0)
chk("sim002_rank_picks_sine", _rc["best"], "sine")
chk("sim002_rank_resolved", _rc["verdict"], "resolved")
chk("sim002_rank_multi_flag",
    len([f for f in _rc["flags"] if "multiple comparison" in f]), 1)
chk("sim002_rank_scope_note", bool(_rc.get("scope_note")), True)

# 同一设计矩阵的两个候选：不可分辨，不得点名赢家
_id2 = _mc.compare(_sy, [{"id": "a", "X": [[t] for t in _sx]},
                         {"id": "b", "X": [[t] for t in _sx]}], 1.0)
chk("sim002_identical_indeterminate", _id2["verdict"], "indeterminate")
chk("sim002_identical_delta_zero", _id2["delta"], 0.0)

# 近共线列必须被排除，而不是给出巨大的假 delta（实测原始写法约 delta_logZ=9）
_tiny = _mc.compare(_sy, [{"id": "lin", "X": [[t] for t in _sx]},
                          {"id": "tiny", "X": [[t, 1e-6 * t * t] for t in _sx]}], 1.0)
chk("sim002_near_singular_excluded", _tiny["verdict"], "insufficient_candidates")
chk("sim002_near_singular_reasoned", len(_tiny["problems"]), 1)

# y_pred 不给 n_params 必须拒绝：猜复杂度等于决定排名
_np = _mc.compare([1.0] * 8, [{"id": "p", "y_pred": [1.0] * 8}])
chk("sim002_ypred_needs_nparams", len(_np["problems"]), 1)

# 混用 laplace 与 bic 不可比
_mx = _mc.compare(_sy, [{"id": "lp", "X": [[t] for t in _sx]},
                        {"id": "bc", "y_pred": [1.0 + 0.5 * t for t in _sx],
                         "n_params": 2}], 1.0)
chk("sim002_mixed_forms_incomparable", _mx["verdict"], "incomparable")

# 中心化：列空间不变，RSS 只应有浮点级差异
_o1 = _mc.compare(_sy, [{"id": "q", "X": [[t, t * t] for t in _sx]}], 1.0)
_o2 = _mc.compare(_sy, [{"id": "q", "X": [[t, t * t] for t in _sx]}], 1.0, True)
_r1, _r2 = _o1["candidates"][0]["rss"], _o2["candidates"][0]["rss"]
chk("sim002_center_rss_same", abs(_r1 - _r2) / max(_r1, 1e-18) < 1e-9, True)
chk("sim002_center_basis_label", _o2["basis"], "centered")

print("\nselftest:", "PASS" if fail == 0 else "FAIL=%d" % fail)
raise SystemExit(0 if fail == 0 else 1)
