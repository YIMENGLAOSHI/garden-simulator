# SIM-002 残差归因：把"准不准"改成"错在哪"

**状态**：已启用　**协议 ID**：`SIM-002`　**写入**：2026-12-26　**扩展**：2026-12-26（候选模型类比较）

## 1 问题

本仓现有 `docs/analysis_live.md`、`docs/conclusions.md` 报告误差指标。只报 RMSE / R² 时，"残差小"可以是**把诊断信号拟合掉**的结果。

残差里混着三种来源不同的信号，都表现为**非白噪声的系统性偏差**：

| 信号 | 来源 | 能否靠调参消除 | 意义 |
|---|---|---|---|
| 模型形式误差 `model_form` | 简化假设与真实世界不一致 | 否 | 先天缺陷 |
| 参数误差 `parameter` | 参数取值不对 | 是 | 可修 |
| 状态漂移 `state_drift` | 真实损伤、工况迁移、结构变化 | **不应消除** | 这正是要检测的 |

## 2 量级事实

模型形式误差往往**大于**真实信号：

- 桥梁毫米级损伤 → 形变变化约 **0.1 mm**
- 边界假设不准 → 偏差可达 **0.5 mm**

不区分来源，就无法判断"结构是否真出问题"。

## 3 盲目拟合的三个后果

1. 参数被调到恰好抵消模型形式误差，残差归零，模型显示"很准"；换工况立即失效。
2. 模型以高置信度输出错误结果——它从未被允许"承认没见过这个场景"。
3. 真实损伤信号被当误差拟掉，输出"一切正常"。

## 4 做法

`engine/residual_attribution.py` 做四件事：

1. **对称方差分解**：对 `resid ~ X_param` 与 `resid ~ X_form` 两种投影顺序各算一次，取平均，避免顺序偏倚。
2. **未解释残差** = 两通道扣完后剩余的方差，作为 `state_drift` 候选。
3. **CUSUM 变点检测**：在未解释残差上找结构变点，变点报告与"模型误差"分开归档。
4. **候选模型类比较**（可选，输入带 `candidates` 时启用）：由 `engine/model_class_compare.py` 在边际似然尺度上排名候选结构假设，并判定数据是否足以分开它们。见第 7 节。

前三条回答"误差里有多少不是参数问题"；第 4 条才回答"那是哪种结构问题"。**只有前者时不得声称已定位结构原因。**

## 5 硬规则

- 校准报告**禁止只报** RMSE / R² / MAE，缺三分解 → 报告标 `unsupported`
- 模型越界必须输出 `out_of_domain: true`，禁止静默外推
- 校准集来自"无损伤 / 无异常"状态时必须写明前提
- 变点不得被解释为"模型误差"，也不得因指标变差而调参拟掉
- 候选比较为 `indeterminate` 时，**禁止**把它转写成结构结论

## 6 用法

```bash
python engine/residual_attribution.py   --input protocols/residual_attribution.example.json   --out docs/residual_attribution_report.json
python engine/model_class_compare.py    --input protocols/residual_attribution.example.json   --out docs/model_class_compare.json
```

输入结构：

```json
{
  "t": [0, 1, 2],
  "y_obs": [1.0, 1.1, 1.3],
  "y_model": [1.0, 1.0, 1.0],
  "X_param": [[0.0], [0.5], [1.0]],
  "X_form":  [[0.0], [1.0], [2.0]],
  "calibration_state": "normal"
}
```

`X_param` / `X_form` 是两通道的解释变量（可为多列），由使用者按模型结构给出；本工具不猜特征。

## 7 候选模型类比较

残差分解能说"多少误差不是参数问题"，不能说"那是哪种结构问题"——后者至少需要两个结构假设互相比。

`engine/model_class_compare.py` 用边际似然（Laplace 近似）给每个候选模型类打分：

```
log Z_k ≈ log p(y | θ̂_k)
          − (p_k / 2) log n
          + (p_k / 2) log 2π
          − 0.5 log |X_k' X_k|
          + p_k log σ_k
```

**为什么不用 RSS 排名**：候选越复杂，样本内拟合必然越好，比 RSS 永远选最复杂的那个。`p log n` 与 `log|X'X|` 就是复杂度的价格，付在证据尺度上，而不是藏在 R² 里。

### 7.1 判定四态

| verdict | 条件 | 允许的表述 |
|---|---|---|
| `resolved` | 最优领先次优 `ΔlogZ ≥ 阈值` | "在给定候选集内，X 类比 Y 类更可信" |
| `indeterminate` | `ΔlogZ < 阈值` | 只能说"这些数据分不开它们"，**禁止**点名结构原因 |
| `insufficient_candidates` | 可用候选少于 2 个 | 不构成结构判定 |
| `incomparable` | 混用 `laplace` 与 `bic` 两种证据形式 | 不构成结构判定 |

`decision_threshold` 默认 `1.0`，取 Jeffreys 尺度"仅值得一提"的上沿（以 ln Bayes factor 计）。低于它的差距不叫发现。

### 7.2 硬规则

- **候选集随结论一起公布**：`log Z` 只在给定候选集内排名。真实结构若不在集合里，比较照样给出"最优"，而那个名字是错的。报告必带 `candidate_set` 与 `scope_note`。
- **病态候选不得静默排名**：`cond(X'X) > 1e10` 时 `−0.5 log|X'X|` 主导得分，`ΔlogZ` 可能是缩放产物而非证据。实测：一列按 `1e-6` 缩放、拟合完全相同，原始写法会给出 `ΔlogZ ≈ 9`。此类候选输出 `log_evidence = null` 并写明理由，不参与排名。
- **`y_pred` 必须带 `n_params`**：不给复杂度就无法计算惩罚，工具报错退出而不是猜一个。
- **多候选需注明未做多重比较校正**：K ≥ 3 时 `flags` 会写明。
- **两种证据形式不可混用**：`laplace` 含 `log|X'X|` 体积项，`bic` 不含，混用时差值不在同一把尺上。

### 7.3 已实测行为

| 用例 | 结果 |
|---|---|
| 三候选，真结构含 sin 项（n=60） | `resolved`，`sine` 胜，`ΔlogZ = 60.88` |
| 两候选设计完全相同 | `indeterminate`，`Δ = 0` |
| 一列按 `1e-6` 缩放（近共线） | 该候选被排除（`cond = 1.73e12`），不再产生 `ΔlogZ ≈ 9` 的假证据 |
| `y_pred` 缺 `n_params` | 记入 `problems` 并拒绝，不出排名 |
| `laplace` 与 `bic` 混用 | `incomparable` |
| n = 8 | `resolved`，同时带小样本 flag |
| 示例三候选（含一列无信息载荷 `load`） | `resolved`，`quadratic_in_t` 胜 `ΔlogZ = 4.80`；加 `load` 列后 RSS 几乎不变（`0.00011349 → 0.00011336`）但多付一个参数，`logZ` 从 `26.74` 降到 `21.94` |

最后一行是边际似然应有的行为：**加参数不改善拟合，就被罚**。若换成比 RSS，`quadratic_plus_load` 会赢，而它只是多了一个不提供信息的自由度。

### 7.4 中心化

`--center`（或输入里 `center_columns: true`）对每个候选的列去均值。列空间不变（截距已在内），拟合值与 RSS 完全相同，只改善条件数：示例中 `quadratic_in_t` 的 `cond(X'X)` 从 `24938` 降到 `1846`。

报告标 `basis: centered`，因为中心化会改变 `log|X'X|`，这一步必须可见。原始多项式基经常需要它。

## 8 已知缺口

- 候选比较只回答"离散候选集内哪个更可信"，**不回答"真实结构是否在候选集内"**。结构不确定性的连续预算（前验不确定性预算）仍未实现。
- `log Z` 的 Laplace/BIC 近似在 `n < 10` 时不可靠。已加 flag 提示，但未量化其误判率。
- 多候选比较未做多重比较校正，只在 `flags` 注明，未膨胀阈值。
- CUSUM 阈值直接影响变点假阳性率，尚无统一校准方式（默认 `k=0.5*std, h=5*std` 需按场景调）。