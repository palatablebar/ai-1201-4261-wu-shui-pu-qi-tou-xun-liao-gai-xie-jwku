# 污水曝气头询料改写接口与数据契约

法兰词条版本 → 曝气头索引切片 → 适配转接路径 → 替换料号凭据。同一查询固定读一个 SQLite 版本。配置表不变时，发布复用之前的模块版本；倒排只复制原有效切片并替换受影响的键。

## 业务请求

- `POST /api/cross-fit` 接受 `query`、`scope`、`limit`、`facts` 及可选 `thread`。`query` 最长 480 个字符，结果量上限 20。样本业务字段为 `airflow`, `thread`, `old_connection`, `necessary_units`, `required_thread_pitch`, `maximum_loss`。
- `POST /api/releases` 接受 `command`、`expected`、`reason`、按模块传递的 `operations`、`withdrawals` 或独立 `restore`。每项变更全量替换同键记录，`{"ref":"物料标识","delete":true}` 删除原记录。相同命令重试返回原回执；以同一标识提交不同内容返回 409。
- `POST /api/outcomes` 登记装机回执：`receipt`（回执标识）、`exposure`（询料台账号）、`ref`（装机料号）、可选 `at`。相同回执标识重试返回原回执；内容不同返回 409。料号未在该次询单实际展示，或回执晚于评审截止到达时，回执仍登记但不计入试验成功，应答 `reason` 分别为 `ref_not_shown`、`review_closed`。
- `GET /api/status` 返回已提交的版本号、当前模块摘要和最近 15 次发布。存在试用策略时附 `trial` 评审摘要。每条查询也记录版本、请求者和结果数量。有效期及窗口为 `[starts, ends)`，时间字段按 UTC 秒处理，样本用独立重放时钟。
- 结果信用度与候选筛选属于业务规则。主要文本通道以标题、别名和原文的命中权重结合当前可见集合的逆文档频率打分；另一条按业务字段独立召回。秩融合对每路第 r 位累加 `权重 / (常数 + r)`，同分按记录号。窗口、权限、禁用和版本条件仍能淘汰命中项。

## 召回融合试用

`recall_trial` 策略生效期间，询单在 `[starts, review_at)` 内按询单内容哈希固定分到 `control`（沿用现版融合）或 `treatment`（按 `fusion` 参数做新版秩融合），同一询单重试不改组。`review_at` 之后询单不再入组。评审以装机回执为准：

- 任一组回执数低于 `min_receipts`（或整组无曝光）→ 暂缓 `receipts_below_minimum`；
- 处理组总装机率提升低于 `min_lift` → 暂缓 `lift_below_threshold`；
- 任一老接口分段（按 `facts.old_connection`）处理组装机率下滑超过 `segment_drop` → 暂缓 `segment_regression`，避免全量放开拖累样本少的老法兰询单；
- 其余 → 切换 `lift_and_segments_hold`。

判定只统计截止前到达且料号实际展示过的回执；晚到回执计入 `late_receipts`，不改写已截止的判定。切换或继续试用均通过新的发布完成，系统只给出决定和依据。

## 发布表字段

| 模块表 | 职责 | 字段 |
|---|---|---|
| `flange_lexicon` | 组合词条按业务域和有效期解析，再沿别名展开。 | `form`, `expansions`, `scope`, `priority` |
| `diffuser_catalog` | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `label`, `group`, `field`, `keywords`, `location_code`, `quality`, `threads`, `max_airflow`, `connection`, `stocked_units`, `flange_pitch`, `lead_hours`, `thread_pitch`, `thread_depth`, `face_runout`, `seal_width`, `rated_flow`, `pressure_loss`, `bubble_span`, `supply_leak`, `connector_offset`, `torque_headroom`, `sealing_grade`, `fitting_legs`, `inspection_gap`, `trace_depth`, `approval_horizon`, `spare_coverage` |
| `thread_standards` | 螺纹制式和外径联合校验 | `offers`, `requires`, `unknown` |
| `airflow_envelope` | 按额定风量和温区留余量 | `low`, `high`, `margin` |
| `adapter_paths` | 查询老接口到现售法兰的转接最短链 | `origin`, `target`, `cost`, `cap` |
| `parts_approval` | 供应商批号进入停供范围时屏蔽 | `target`, `mode`, `why` |
| `recall_trial` | 新版召回融合的灰度试用策略与评审阈值 | `review_at`, `treatment_share`, `min_receipts`, `min_lift`, `segment_drop`, `fusion` |
| `retrofit_shortlist` | 按交付门槛生成业务动作，附参考数据和诊断。 | `group_cap`, `min_score` |

## 异常与恢复

单行时间区间倒置、重复业务键、已删除记录重复删或同一作用域内规则重叠时，发布回执登记原因码，保留同批其他有效变更。
通过 `restore` 指向已提交版本，系统提交一个新的发布号。撤回登记及当前的权限或禁用表继续生效，可由发布者单独调整。
查询降级统一由相同业务路径输出。无匹配时 `result` 为空，`context.decision` 返回带 `no_action` 的结论。
