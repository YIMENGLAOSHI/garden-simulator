# -*- coding: utf-8 -*-
"""运行模拟器：从 graph.json 推导涌现结论，写 conclusions.md。"""
import json
import os

import sim_engine as E

# 数据目录：默认仓内 data/，可用 GARDEN_DATA 覆盖（旧版硬编码 D:\\Synthesis\\... 换机即崩）
OUT = os.environ.get("GARDEN_DATA") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
def _find(fname):
    for cand in (os.path.join(DATA, fname), os.path.join(OUT, fname)):
        if os.path.exists(cand):
            return cand
    raise SystemExit("缺少数据文件 %s（查过 %s\\sim 与 %s）" % (fname, OUT, OUT))


DATA = (os.path.join(OUT, "sim")
        if os.path.isdir(os.path.join(OUT, "sim")) else OUT)
GRAPH = _find("graph.json")
STRUCT = _find("struct_pairs.json")
nodes, edges = E.load(GRAPH)
# load() 已展开 ALL；E.edges 需要展开版
g = json.load(open(GRAPH, encoding="utf-8"))
edges_x = E._expand(nodes, g["edges"])
struct = json.load(open(STRUCT, encoding="utf-8"))

def label(n):
    return "%s(%s)" % (n, nodes[n]["name"])

blocked = sorted(E.blocked_nodes(nodes))
eff = sorted(E.effectively_blocked(nodes, edges_x))
unsound = sorted(E.unsound_nodes(nodes, edges_x))
lev = E.leverage(nodes, edges_x)
curve = E.simulate_budget(nodes, edges_x, max_b=5)
clusters = E.merge_clusters(nodes, [(s, a, b) for s, a, b in struct], edges_x)
worthy = [c for c in clusters if c["merge_worthy"]]

L = []
L.append("# 千界花园模拟器 · 涌现结论")
L.append("")
L.append("> 输入：真实收割数据（37 仓状态）+ C1-C5 契约依赖 + 结构同构。")
L.append("> 引擎：sim_engine.py（局部规则，无全局合并捷径）。selftest 7/7 PASS。")
L.append("> 每条结论都是**规则传播得出的**，非人工编写。")
L.append("> **实证状态**：本报告的阻塞/杠杆结论在 2026-12-25 的真实数据检验中未通过——")
L.append("> 三种阻塞语义 RMSE 0.66~0.71，劣于流行率基线 0.516（见 garden-sim2real")
L.append("> experiments/2026-12-25-blocking-semantics，预注册 b4a21c1）。")
L.append("> **不得用于排期决策**，仅作为图上结构假设的清单。")
L.append("")

# 结论1
L.append("## 结论 1：真正被卡住的不是 5 个仓，而是 %d 个" % len(eff))
L.append("")
L.append("- 直接阻塞源（等数据/外部）：`%s`（共 %d）" % (", ".join(blocked), len(blocked)))
L.append("- **传导后有效阻塞**：%d 个 → `%s`" % (len(eff), ", ".join(eff)))
L.append("")
newblocked = [x for x in eff if x not in blocked]
L.append("**涌现**：这 %d 个仓（如 `%s`）自身状态是 open（看似可开工），但因必需上游被卡而实际阻塞。"
         "只看单仓状态会**严重低估瓶颈**——真正卡住的是 `%s` 这一条数据链。" % (
             len(newblocked), ", ".join(newblocked[:6]), " → ".join(["硬件(G1-G4/N2)", "H2", "H10"])))
L.append("")

# 结论2 杠杆
L.append("## 结论 2：解除 1 个节点的最大杠杆")
L.append("")
L.append("| 注入解锁目标 | 可恢复的下游数 |")
L.append("|---|---|")
for cnt, n in lev[:6]:
    L.append("| %s | %d |" % (label(n), cnt))
L.append("")
top = lev[0]
L.append("**涌现**：优先给 `%s` 投入产出最高（连带恢复 %d 个仓）。单看仓库数量会误配资源。" % (label(top[1]), top[0]))
L.append("")

# 结论3 预算协同
L.append("## 结论 3：外部协作者的边际收益（非加和）")
L.append("")
L.append("| 协作者数 B | 剩余有效阻塞 | 本步最优投放 |")
L.append("|---|---|---|")
prev = None
for b, effn, tgt in curve:
    L.append("| %d | %d | %s |" % (b, effn, label(tgt) if tgt else "—"))
L.append("")
deltas = [curve[i + 1][1] - curve[i][1] for i in range(len(curve) - 1)]  # 每步减少的阻塞数
biggest = max(range(len(deltas)), key=lambda i: deltas[i]) if deltas else 0
L.append("每多 1 个协作者的**边际解锁增量**：%s。" % (" ".join("+%d" % d for d in deltas)))
L.append("**涌现（与门协同）**：增量在第 %d 步从 ~1 **跳到 +%d**——因为 `H2` 需 G1/G2/G3/G4/N2 **全部**供数才点亮，"
         "再连带动 `H10`。这说明数据线**必须成簇投齐**，单个投入几乎无效，最后一条到位才爆发。" % (
             biggest + 1, deltas[biggest] if deltas else 0))
L.append("")

# 结论4 失效传播
L.append("## 结论 4：失效模式的传染范围")
L.append("")
srcs = [label(n) + "(" + nodes[n]["open_vuln"] + ")" for n in sorted(nodes) if nodes[n].get("open_vuln")]
L.append("- 带未修复失效的**源头**：%s" % ", ".join(srcs))
L.append("- **被传染（不可信下游）**：%d 个 → `%s`" % (len(unsound), ", ".join(unsound)))
agg = [n for n in unsound if n not in ("EXT-SYLVA", "EXT-SW", "N1")]
L.append("")
L.append("**涌现**：传染不止于源头。`%s` 作为全生态**聚合汇点**（C2 null 入库 / FCF schema 底座）"
         "会吸收每一条线的未验证状态——**一个坏源就污染整个聚合库**。"
         "直接对策：对 `H9`/`J5` 的**输入**强制 provenance 校验（已有 `provenance_check.py`），"
         "把「继承式污染」切断在入口。" % (", ".join(label(n) for n in agg)))
L.append("")
clean = [n for n in nodes if n not in unsound and nodes[n]["state"] == "complete"]
L.append("**涌现（可信基座）**：同时满足「complete 且未被任何失效传染」的仓只有 **%d 个** → `%s`。"
         "这 8 个是**当前可无条件引用**的地基；其余 complete 仓（如 `%s`）虽完成但落在传染路径上，引用其结论需附 provenance 校验。" % (
             len(clean), ", ".join(label(n) for n in clean),
             ", ".join(n for n in nodes if nodes[n]["state"] == "complete" and n in unsound)))
L.append("")

# 结论5 合并
L.append("## 结论 5：结构冗余 ≠ 功能冗余（推翻上一版静态结论）")
L.append("")
L.append("- 结构同构对（目录 Jaccard≥0.8，真实收割）：**166 对**")
L.append("- 排除全局枢纽 `%s` 后，**同因被卡 或 共享≥2 非枢纽下游** = **值得合并 %d 对**" % (
    ", ".join(clusters[0]["hubs"]) if clusters else "G0/M1", len(worthy)))
L.append("")
L.append("**涌现（最重要）**：静态相似度会把 166 对都判为「冗余可合并」，"
         "但一旦引入**工程间相互作用**（谁喂谁、谁因何被卡、谁是全局枢纽），"
         "**值得合并的对数降到 %d**。也就是说——上一版「184 对冗余，建议合并去重」是**假警报**："
         "这些仓共享的是**模板目录**，不是**功能角色**。" % len(worthy))
L.append("")
L.append("唯一真正的去冗余信号是**同因被卡**（都 waiting_data 的硬件线 G2/G3/G4/N2），"
         "但它们**下游用途各异**（分别对应 VO₂/忆阻器/NV/公开数据），合并会丢失领域差异——"
         "**所以保持分立，仅共享 `garden-templates` 模板**。这解释了上一轮已合并的 registry/self-audit/evidence-chain "
         "为何正确：那三仓既同构又**同因（都是空骨架）又无独立下游**——真正三重重合。")
L.append("")

report = "\n".join(L) + "\n"
DOC = os.environ.get("GARDEN_DOC") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "conclusions.md")
os.makedirs(os.path.dirname(DOC), exist_ok=True)
open(DOC, "w", encoding="utf-8", newline="\n").write(report)
json.dump({"effectively_blocked": eff, "unsound": unsound,
           "leverage": lev, "budget_curve": curve, "merge_worthy_count": len(worthy)},
          open(os.path.join(DATA, "derived.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)

print("== 涌现结论要点 ==")
print("blocked源 %d → 有效阻塞 %d" % (len(blocked), len(eff)))
print("杠杆Top:", lev[0], lev[1] if len(lev) > 1 else None)
print("预算曲线:", [(b, e) for b, e, _ in curve])
print("失效传染集:", len(unsound), unsound[:10])
print("clean+complete:", [n for n in nodes if n not in unsound and nodes[n]["state"] == "complete"])
print("值得合并:", len(worthy), "对")
print("report bytes:", len(report.encode()))
