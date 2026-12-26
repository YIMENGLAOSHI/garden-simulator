# garden-simulator · 工程相互作用模拟器


> [!NOTE]
> **📌 仓库状态** · 🟢 活跃 · `Python` · 最近推送 2026-12-25 · 提交历史见 [commits](https://github.com/YIMENGLAOSHI/garden-simulator/commits/main) · **千界花园 · 研究线**
> 🏠 [账户主页](https://github.com/YIMENGLAOSHI) ｜ 🗂 [全目录 garden-index](https://github.com/YIMENGLAOSHI/garden-index) ｜ 📜 [运营登记 garden-registry](https://github.com/YIMENGLAOSHI/garden-registry)

> 不创新内容，只做**涌现推理**：把 37 个工程当作相互作用的系统，用局部规则推导出人工写不出的结论。

## 实证状态（2026-12-25 更新，请先读这条）

下表的"有效阻塞/杠杆点"等结论是**图上的规则推导结果**，内部自洽、可复算，
但**已经在真实数据上被否证过一次**：

- 检验见 `garden-sim2real/experiments/2026-12-25-blocking-semantics/`（预注册 `b4a21c1`）：
  把 12-11 的判定对上 12-11→12-25 的**实质提交数**（非 `ci:` 提交），
  三种阻塞语义（`any` / `all` / `majority`）RMSE = 0.707 / 0.658 / 0.683，
  全部**劣于**"猜没有仓被卡住"的流行率基线 0.516，且不优于随机标签置换。
- 具体反例：判定"被上游卡死"的 7 个仓，窗口内实质提交 6-7 条，**不低于中位数**。
- 因此：**瓶颈名单不得用于排期决策**，杠杆排序只可作为"图上还有哪些结构可能"的假设清单。
- 规则保留（默认口径不变），但降级为待验证假设；问题不在 any/all/majority 的阈值选择，
  而在"上游未就绪 ⇒ 下游动不了"这条因果假设本身不成立。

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
data/graph.json        # 12-11 人工建模图：35 节点 + 依赖/契约边（C1-C5）
data/struct_pairs.json # 166 结构同构对（GitHub API Jaccard）
data/graph_live.json   # 实时收割图：136 节点（新鲜度/CI/归档，来自 GitHub API）
data/edges_live.json   # 606 条 README 正文共引用边（自动收割，可复查）
data/commits_live.json # 每仓最近 30 条提交缓存（支撑 --from-cache 离线 A/B 重算）
ledger/dormant_triage.csv # 58 个休眠仓的处置分层台账（57 KEEP_LABELLED / 1 REVIEW / 0 归档）
engine/sim_engine.py   # 规则引擎（阻塞传播/杠杆/失效传染/预算/合并）
engine/sim_selftest.py # 60 断言（含环检测、渗流、敏感性、新鲜度/铺量识别、休眠处置分层 + 负向对照）
engine/triage_dormant.py # 休眠仓处置分层：只读本地快照，输出 ledger/dormant_triage.csv（默认不归档）
engine/sim_run.py      # 建模图 → 推导 → docs/conclusions.md
engine/harvest_live.py # GitHub API 收割节点状态（owner 从 remote 推断，不写死）
engine/harvest_edges.py# README 共引用边收割（URL 内命中＝导航，正文命中＝引用）
engine/sim_analyze.py  # 环检测 / 渗流鲁棒性 / 结论敏感性 → docs/analysis_live.md
docs/conclusions.md    # 建模图上的涌现结论
docs/analysis_live.md  # 实时图上的三项分析
```

数据目录可用 `GARDEN_DATA` 覆盖，结论文档可用 `GARDEN_DOC` 覆盖；
默认全部落在仓内（旧版硬编码 `D:\Synthesis\garden_data`，换机即 FileNotFoundError）。

## 设计原则

1. **局部规则**：无「全局合并」捷径；结论只能由边传播得出。
2. **结论服从数据**：叙述文本按实际数值生成，不硬编码故事。
3. **枢纽识别**：喂全局的门禁/流水线不算「同类可去冗」，避免误判。
4. **可复算**：`python engine/sim_run.py` 重跑即得同样结论（确定性）。
   这条此前**名不副实**：`simulate_budget` 的贪心候选从 `set` 迭代，并列最优时随
   `PYTHONHASHSEED` 漂移，同一份数据两次跑出的预算表不一样。已改为 `sorted()` 候选，
   并用 seed 0/1/7/42 各跑一次验证 `conclusions.md` sha 全同。

## 实时图上的三项新分析（`engine/sim_analyze.py`）

| 分析 | 口径 | 本次结果 |
|---|---|---|
| 环检测 | 迭代 Tarjan SCC；**互引对先剔除**（目录/横幅双向链接不构成开工顺序约束） | 606 边含 81 对互引；剩 444 单向边 → **真非对称环 1 个**：`ai-capsule → score-universal-ir → seam-audit` |
| 渗流鲁棒性 | 40 次试验分位数；随机摘 vs 按被引度数定向摘 | GCC 减半需随机 **>90** 个 vs 定向枢纽 **20** 个（省 4.5 倍）→ 枢纽主导的无标度形态 |
| 结论敏感性 | 边权重阈值 1/2/3/5，另测剔除索引仓 | 边数 606→286→96→26；枢纽集合在 ≥2 口径下变化（`ai-capsule` 进、`yimeng2026` 出）→ **排名对阈值敏感，口径必须先固定** |

随机列 p10=p50=p90 且满足 GCC = N−k，**不是 bug**：摘掉的都是叶子，是图对随机故障免疫的证据。

## 诚实边界

- 依赖边是**建模假设**（据 C1-C5 契约 + 依赖图整理），非从代码自动抽取。
- 状态取 2026-12-11 快照；随工程推进需重跑 harvest+graph。
- 「值得合并=0」是本图下的结论；若改变枢纽判定或下游定义会变——**结论标注了前提**。
- **共引用边 ≠ 依赖边**。`edges_live.json` 记录的是"仓 A 的 README 正文提到了仓 B"，
  首版混入了横幅链接噪音（739 条），区分"URL 内＝导航 / 正文＝引用"后降到 606 条。
  它适合看结构位置，不能当作数据流依赖使用。
- **阻塞传播规则已被真实数据打脸一次**（见 `garden-sim2real` 实验
  `2026-12-25-garden-blocked-backtest`，预注册 `e074b2e`）：12-11 判定"被上游卡住"的
  7 个仓，随后 14 天**全部**产生了非 `ci:` 提交。该规则系统性高估阻塞，
  缺"可绕行/并行推进"例外，其瓶颈名单目前**不能用于排期决策**。
- **归档不由结构位置决定**（同仓实验 `2026-12-25-structure-archival`，预注册 `f5f418c`）：
  入度=0 的仅 3 个仓、0 个归档；14 个归档仓**全部有入边**。本账号的归档是治理动作
  （内容收编进 `garden-registry`），引用计数预测不了它。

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

**已修正的过度声称（保留原文与修正记录）**：
- 此处曾写"`sim_run.py` 等把输入/输出硬编码为 `D:\Synthesis\garden_data`，Linux 无法运行，
  未在本机验证"。**该缺陷已修**：目录改为默认仓内 `data/`，可用 `GARDEN_DATA` / `GARDEN_DOC`
  覆盖；结论文档改写入仓内 `docs/conclusions.md`（不再写到工作区外的绝对路径）。
- 同一轮还修掉一个**确定性缺陷**：`simulate_budget` 的贪心候选来自 set 迭代，
  结果随 `PYTHONHASHSEED` 变化。改为 `sorted()` 后，seed 0/1/7/42 四种哈希种子复跑
  输出 sha 完全一致（这条有自检断言钉住）。

## 账号新鲜度：一次"0 stale"假信号的追查

`pushed_at` **不能**用来判断仓库是否活跃：本账号做过多轮**账号级批量提交**，
它们把 115+ 个仓的 `pushed_at` 刷成"刚刚"，但**不代表那些仓有活动**。

第一版按消息前缀 `ci:` 过滤，改完仍然得到 `stale: 0`。原因是前缀黑名单治不干净——
同一批铺量里还有 `docs(license):` 与 `docs(readme):` 开头的：

| 铺量提交（按覆盖仓数） | 仓数 |
|---|---|
| `ci: GHCR 容器快照（全账号发布计划）` | 115 |
| `ci: GHCR 容器发布工作流` / `ci: dockerignore` | 115 / 115 |
| `docs(license): 版权行统一为「人名 + 机构」署名式` | 95 |
| `docs(readme): 链接与状态头修缮（账号改名后遗留）` | 84 |
| `docs(license): 版权行账号名改为现名` | 64 |
| `docs(readme): refresh real status, ...` | 58 |
| `docs: complete license text` | 53 |

所以判据改成**数据驱动**（`sweep_messages()`）：同一条提交信息覆盖
≥ `max(min_repos, ceil(min_share × 仓数))` 个仓即判为自动化铺量，不计入活动；
阈值与命中清单写进快照的 `sweep_detection` 字段，换阈值即换结论，因此必须留痕。
共跳过 **540 条**自动化提交（每仓最近 30 条口径）。

修正后的真实分布（阈值 7 天，`GARDEN_STALE_DAYS` 可覆盖；每仓取最近 30 条提交，
`GARDEN_COMMIT_PAGES` 可覆盖，两个口径都写进快照）：

| 状态 | 仓数 |
|---|---|
| open（≤7 天有真实活动） | 64 |
| **stale（>7 天无真实活动）** | **58** |
| archived | 14 |
| unknown | 0 |

**A/B 对照（同一天、同一份提交缓存，只换判据）**——这才是有效对照：直接比两次联网结果
分不清差异来自判据还是"这两天真有提交"。用 `--from-cache` 重算：

| 判据 | open | stale |
|---|---|---|
| 仅按 `ci:` 前缀过滤（旧口径） | 122 | **0** |
| 铺量识别（新口径，阈值 31 仓） | 64 | **58** |

即 **58 个仓被旧口径误判为新鲜**。复现命令：

```
python engine/harvest_live.py --from-cache data/commits_live.json            # 新口径
python engine/harvest_live.py --from-cache data/commits_live.json --no-sweep # 旧口径对照
```

分布还是**双峰**：≤2 天的 60 个仓、≥10 天没动的 54 个仓，中间（2–10 天）只有 8 个。

### 但"约一半是休眠脚手架"这句是我自己加过头了（已按回）

上面向读者解释 58 这个数字时，我写成了"账号约一半是建号后只被铺量提交刷过的**休眠脚手架**"。
`engine/triage_dormant.py` 逐仓核过之后，**"脚手架"这半句不成立**：

| 检查项 | 结果 |
|---|---|
| 窗口内真实提交为 0 的仓 | **0 个**（最少 1 条） |
| 无语言标记（近空仓特征） | 0 个 |
| 体积 <100 KB | 43 个——但这些是协议/审计仓，小是设计使然 |
| 边数 ≤2（真正孤立） | 3 个，其中一个是主页仓 `YIMENGLAOSHI.github.io` |
| 处置结论 | **KEEP_LABELLED 57 / REVIEW 1 / 归档 0** |

两条同时说明它为什么会错：
1. 休眠（>7 天无真实活动）是事实；空壳不是——每个仓在自己最近 30 条里都有非铺量提交。
2. 反方向也不该用"边多"论证它们很重要：`analysis_live.md` 自己写着共引用图在双向导航下
   **92.5% 互通，该数字不能用来论证依赖强度**。同一条证据链不能只在方便时讲。

所以处置是：**一个都不归档**（归档对外可见且会停 CI，属难撤销操作，需逐条人工确认），
也**不做批量 README 标注**——上一轮刚证明"账号级铺量提交"会污染活动信号，
再推 58 个状态头提交就是亲手制造下一个假信号。标注只写进单文件台账
`ledger/dormant_triage.csv`（阈值常量随 CSV 留痕）。

边界：`unknown` 为 0 说明没有仓的最近 30 条提交全是自动化；API 失败时判定**回落**到
`pushed_at` 但会在 `freshness_source` 标 `fallback_pushed_at`，不静默冒充实测。


## 🔗 关联项目（千界花园）

| 项目 | 关系 |
|---|---|
| [garden-registry](https://github.com/YIMENGLAOSHI/garden-registry) | 运营登记 |
| [urban-rural-cluster-sim](https://github.com/YIMENGLAOSHI/urban-rural-cluster-sim) | 首个应用模型 |
| [garden-index](https://github.com/YIMENGLAOSHI/garden-index) | 总目录 |

**完整目录**：[garden-index](https://github.com/YIMENGLAOSHI/garden-index)

---

**跨线连接层**：[映射表](https://github.com/YIMENGLAOSHI/garden-crosswalk) · [领域模板](https://github.com/YIMENGLAOSHI/garden-templates) · [端到端演示](https://github.com/YIMENGLAOSHI/garden-demo) · [总索引](https://github.com/YIMENGLAOSHI/garden-index)
