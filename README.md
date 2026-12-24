# garden-simulator · 工程相互作用模拟器


> [!NOTE]
> **📌 仓库状态** · 🟢 活跃 · `Python` · 最近推送 2026-12-25 · 提交历史见 [commits](https://github.com/YIMENGLAOSHI/garden-simulator/commits/main) · **千界花园 · 研究线**
> 🏠 [账户主页](https://github.com/YIMENGLAOSHI) ｜ 🗂 [全目录 garden-index](https://github.com/YIMENGLAOSHI/garden-index) ｜ 📜 [运营登记 garden-registry](https://github.com/YIMENGLAOSHI/garden-registry)

> 不创新内容，只做**涌现推理**：把 37 个工程当作相互作用的系统，用局部规则推导出人工写不出的结论。

## 它解决什么

静态看每个仓，只会得出「5 个仓等数据」。模拟器把仓连成图后运行规则，涌现出：

| 结论 | 内容 | 为何是「新」的 |
|---|---|---|
| **有效阻塞** | 直接阻塞 5 → 传导后 7（`H2`/`H10` 看似 open 实则被数据链卡死） | 需沿依赖边不动点传播才看得到 |
| **杠杆点** | 解锁 `G1(enclosure)` 连带恢复 5 个仓，第一优先 | 需反向可达性计算 |
| **与门协同** | 外部协作者边际：+1+1+1+1+**3**，最后一条数据线到位才爆发 | 需逐步贪心模拟 |
| **失效传染** | `H9`/`J5` 作为聚合汇点会吸收全生态未验证状态；干净地基仅 8 仓 | 需失效沿边正向传播 |
| **结构≠功能冗余** | 166 结构同构对，排除枢纽+要求功能重叠后**值得合并=0** → 推翻上一版「184 冗余应合并」假警报 | 需结合下游角色与枢纽识别 |

## 架构

```
data/graph.json     # 35 节点 + 依赖/契约边（来自真实收割数据 + C1-C5）
data/struct_pairs.json # 166 结构同构对（GitHub API Jaccard）
engine/sim_engine.py  # 规则引擎（阻塞传播/杠杆/失效传染/预算/合并）
engine/sim_selftest.py # 9 断言验证引擎正确（含枢纽排除）
engine/sim_run.py     # 加载真实图 → 推导 → docs/conclusions.md
docs/conclusions.md   # 涌现结论（本报告）
```

## 设计原则

1. **局部规则**：无「全局合并」捷径；结论只能由边传播得出。
2. **结论服从数据**：叙述文本按实际数值生成，不硬编码故事。
3. **枢纽识别**：喂全局的门禁/流水线不算「同类可去冗」，避免误判。
4. **可复算**：`python engine/sim_run.py` 重跑即得同样结论（确定性）。

## 诚实边界

- 依赖边是**建模假设**（据 C1-C5 契约 + 依赖图整理），非从代码自动抽取。
- 状态取 2026-12-11 快照；随工程推进需重跑 harvest+graph。
- 「值得合并=0」是本图下的结论；若改变枢纽判定或下游定义会变——**结论标注了前提**。

## 目录说明

| 目录 | 用途 |
|---|---|
| `engine/` | 模拟引擎：图构建、结构对、反事实、溢出、批量运行与自检 |
| `data/` | 图与派生结果（graph.json / derived.json / struct_pairs.json / counterfactual.json） |
| `docs/` | 结论、反事实、溢出与 BET 说明 |

## 复现命令

```bash
# 引擎自检（与 CI 一致）
cd engine && python3 sim_selftest.py
```

**未在本机验证**：
- `engine/sim_run.py`、`sim_bet.py`、`sim_cf.py`、`sim_graph.py`、`sim_spill.py` 把输入/输出目录硬编码为 Windows 路径 `D:\Synthesis\garden_data`，Linux 下无法直接运行，**未在本机验证**；本机只验证了自检与纯函数部分。

## 🔗 关联项目（千界花园）

| 项目 | 关系 |
|---|---|
| [garden-registry](https://github.com/YIMENGLAOSHI/garden-registry) | 运营登记 |
| [urban-rural-cluster-sim](https://github.com/YIMENGLAOSHI/urban-rural-cluster-sim) | 首个应用模型 |
| [garden-index](https://github.com/YIMENGLAOSHI/garden-index) | 总目录 |

**完整目录**：[garden-index](https://github.com/YIMENGLAOSHI/garden-index)

---

**跨线连接层**：[映射表](https://github.com/YIMENGLAOSHI/garden-crosswalk) · [领域模板](https://github.com/YIMENGLAOSHI/garden-templates) · [端到端演示](https://github.com/YIMENGLAOSHI/garden-demo) · [总索引](https://github.com/YIMENGLAOSHI/garden-index)
