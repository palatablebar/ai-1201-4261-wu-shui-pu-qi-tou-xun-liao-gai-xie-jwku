# 规则和回归索引

## 功能模块

| 模块 | 使用者动作 | 入口 | 核心文件 | 回归测试 |
|---|---|---|---|---|
| M1 flange_lexicon | 组合词条按业务域和有效期解析，再沿别名展开。 | `flange_lexicon.service` | `src/diffuserdesk/flange_lexicon/rewrite.py` `src/diffuserdesk/flange_lexicon/contracts.py` | `tests/test_flange_lexicon.py` |
| M2 diffuser_catalog | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `diffuser_catalog.service` | `src/diffuserdesk/diffuser_catalog/retrieval.py` `src/diffuserdesk/diffuser_catalog/contracts.py` | `tests/test_diffuser_catalog.py` |
| M3 thread_standards | 螺纹制式和外径联合校验 | `thread_standards.service` | `src/diffuserdesk/thread_standards/decisions.py` `src/diffuserdesk/thread_standards/contracts.py` | `tests/test_thread_standards.py` |
| M4 airflow_envelope | 按额定风量和温区留余量 | `airflow_envelope.service` | `src/diffuserdesk/airflow_envelope/decisions.py` `src/diffuserdesk/airflow_envelope/contracts.py` | `tests/test_airflow_envelope.py` |
| M5 adapter_paths | 查询老接口到现售法兰的转接最短链 | `adapter_paths.service` | `src/diffuserdesk/adapter_paths/transitions.py` `src/diffuserdesk/adapter_paths/contracts.py` | `tests/test_adapter_paths.py` |
| M6 parts_approval | 供应商批号进入停供范围时屏蔽 | `parts_approval.service` | `src/diffuserdesk/parts_approval/decisions.py` `src/diffuserdesk/parts_approval/contracts.py` | `tests/test_parts_approval.py` |
| M7 retrofit_shortlist | 按交付门槛生成业务动作，附参考数据和诊断。 | `retrofit_shortlist.service` | `src/diffuserdesk/retrofit_shortlist/publication.py` `src/diffuserdesk/retrofit_shortlist/contracts.py` | `tests/test_retrofit_shortlist.py` |

## 边界回归

| 编号 | 业务边界 | 处理位置 | 测试 |
|---|---|---|---|
| TRAP-54 | 更新词条后下一次检索使用新展开。 | `src/diffuserdesk/flange_lexicon/rewrite.py` | `tests/test_flange_lexicon.py::TestBusinessRules::test_replacement_drops_previous_expansion` |
| TRAP-50 | 两个召回通道用名次合并，重复候选未重复占位。 | `src/diffuserdesk/diffuser_catalog/retrieval.py` | `tests/test_diffuser_catalog.py::TestBusinessRules::test_reciprocal_ranking` |
| TRAP-42 | 未来版本及撤回记录被排除。 | `src/diffuserdesk/diffuser_catalog/retrieval.py` | `tests/test_diffuser_catalog.py::TestBusinessRules::test_visibility_clock` |
| TRAP-43 | 没有可交付候选时给出空动作和原因。 | `src/diffuserdesk/retrofit_shortlist/publication.py` | `tests/test_retrofit_shortlist.py::TestBusinessRules::test_empty_decision` |
| TRAP-53 | 同条业务记录重放时其他写请求不会改写结果；重排在预期版本中确定。 | `src/diffuserdesk/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_request_does_not_inherit_previous_candidates` |
| TRAP-26 | 两个调用方不能用同一旧版本各自推进发布。 | `src/diffuserdesk/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_stale_revision_does_not_publish` |
| TRAP-14 | 同一批内重复业务键被一并隔离。 | `src/diffuserdesk/flange_lexicon/service.py` | `tests/test_flange_lexicon.py::TestBusinessRules::test_reject_duplicate_references` |
| TRAP-36 | 封顶等于下限时计算有效余量，禁止除零。 | `src/diffuserdesk/airflow_envelope/decisions.py` | `tests/test_airflow_envelope.py::TestBusinessRules::test_degenerate_capacity_range` |
| TRAP-20 | 存在环时只保留已经确定的最短合法路径。 | `src/diffuserdesk/adapter_paths/transitions.py` | `tests/test_adapter_paths.py::TestBusinessRules::test_transfer_cycle` |
