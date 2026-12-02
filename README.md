> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 污水曝气头询料改写

污水站采购员用它处理曝气头替换询料单，输出新词典生效后的法兰兼容料号。轮换法兰词条并撤回压力等级存疑的现售批次。

## 终端演示

```sh
PYTHONPATH=src python3 -m diffuserdesk demo
python3 -m unittest -v
PYTHONPATH=src python3 -m diffuserdesk seed
PYTHONPATH=src python3 -m diffuserdesk cross-fit sample_data/request.json
PYTHONPATH=src python3 -m diffuserdesk feedback 回执.json
PYTHONPATH=src python3 -m diffuserdesk status
```

`demo` 在临时库跑完初始发布、增量、降级、回滚和复查，并登记一笔装机回执。`seed`、`publish`、`cross-fit`、`feedback` 与 `status` 则共享 `--db` 所指的 SQLite 台账，进程重启可继续使用。首次样本发布的预期版本为 0；同一个导入命令可以重复执行。

试用策略生效时，`cross-fit` 应答的 `context.trial` 给出询单所在试验组；`feedback` 按 `exposure` 登记装机回执，只有实际展示过的料号计入该组成功；评审截止后 `status` 的 `trial` 给出切换或暂缓的决定和依据，晚到回执不改写已截止的判定。

## 本机 API

```sh
docker compose up -d --build --wait
docker compose exec -T app python3 -m diffuserdesk seed
curl -s http://127.0.0.1:18360/healthz
curl -s http://127.0.0.1:18360/routes
curl -s http://127.0.0.1:18360/api/cross-fit \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer diffuserdesk-replay-local' \
  --data-binary @sample_data/request.json
docker compose down
```

如需更换本机监听端口，启动 Compose 时设置 `HTTP_PORT`。CLI 可用 `--db` 指定台账位置。

`sample_data/aeration_replacements.json` 保存可重放的台账变更和查询请求。服务应答包含发布版本、各模块所用配置、结果和降级原因。业务字段见 [接口与数据契约](docs/SPEC.md)，业务规则与单独的回归测试见 [规则和回归索引](docs/DEPTH.md)。
