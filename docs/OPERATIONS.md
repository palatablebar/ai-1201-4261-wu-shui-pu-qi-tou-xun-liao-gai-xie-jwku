# 污水曝气头询料改写运行手册

## 重放和核对

初次投入时运行 `seed`，随后查看 `status`。运行 `demo` 会自动重复这两个环节并另外处理一次更新。
如果需要按步骤交接，将样本事件文件中 `seed`、`change`、`restore` 分别提取为 JSON，供 `publish` 使用。
依次核对第一次检索、`change.rejected`、第二次检索、回滚版本和复查结果。完整样本位于 `sample_data/aeration_replacements.json`。

## 值守动作

在 `status` 确认待回退版本，再用单独的发布请求写入 `restore` 及当前 `expected`。命令失败时先读回状态，确认原因码，再决定重试原请求或登记一条新的发布。
文件库使用 WAL。拷贝正在运行的数据库时使用 SQLite 的备份接口，备份内带发布记录、撤回状态与曝光回执。
`docker compose down` 会保留数据卷，下次启动可继续查询；临时重放库由 `demo` 管理。

## 召回融合试用

试用策略经 `recall_trial` 发布，窗口 `[starts, review_at)` 内询单按内容哈希固定分组，重试不改组。装机回执经 `feedback` 或 `POST /api/outcomes` 登记，按 `exposure` 挂接询单台账；只有实际展示过的料号计入该组成功。
到 `review_at` 后 `status` 的 `trial` 给出切换或暂缓及依据：回执不足、总装机率提升不达标或任一老接口分段被拖累都会暂缓。晚到回执计入 `late_receipts`，不改写已截止的判定。决定切换时，把新版融合参数发布为默认并结束试用策略；决定继续试用时，发布新的 `review_at` 重开评审。
