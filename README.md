# 主数据治理与参考数据管理平台

覆盖主数据抽取、标准化清洗、去重合并、金记录发布与下游订阅分发的治理平台

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8021/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5201/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8021`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 源系统登记 | `source_system` | 源系统 | 系统标识、系统名称、数据域 |
| 主数据实体 | `entity_model` | 实体定义 | 实体编码、实体名称、唯一键规则 |
| 记录抽取作业 | `record_extract` | 抽取作业 | 作业名称、源系统、实体编码 |
| 标准化清洗 | `std_cleanse` | 清洗规则 | 规则名称、实体编码、清洗阶段 |
| 重复检测器 | `dup_detect` | 检测结果 | 检测批次、实体编码、候选组数 |
| 金记录合并 | `golden_merge` | 合并任务 | 合并任务、实体编码、候选组 |
| 金记录发布 | `golden_publish` | 发布批次 | 发布批次、实体编码、金记录数 |
| 下游订阅方 | `subscriber_mgr` | 订阅方 | 订阅方标识、订阅实体、分发格式 |
| 分发任务 | `dist_task` | 分发批次 | 分发批次、订阅方、记录范围 |
| 血缘关系图 | `lineage_graph` | 血缘边 | 血缘边标识、上游节点、下游节点 |
| 质量规则库 | `quality_rule` | 质量规则 | 规则名称、实体编码、检查维度 |
| 质量报告 | `quality_result` | 质量结果 | 报告批次、实体编码、检查总数 |
| 合并复核队列 | `merge_review` | 复核记录 | 记录编号、候选组、复核结论 |
| 版本回滚器 | `version_rollback` | 回滚任务 | 回滚任务、目标版本、回滚原因 |
| 同步游标 | `sync_cursor` | 游标记录 | 源系统、实体编码、游标值 |
| 标识交叉映射 | `id_cross_map` | 交叉映射 | 映射批次、源系统标识、金记录标识 |
| 分发回执中心 | `dist_receipt` | 回执记录 | 回执编号、分发批次、订阅方 |
| 实体变更审批 | `model_change` | 变更单 | 变更单号、实体编码、变更内容 |
| 治理看板数据 | `stats_overview` | 统计快照 | 统计时间、实体编码、金记录数 |
| 参考数据管理 | `ref_data_mgr` | 参考数据集 | 数据集编码、数据集名称、码值条目 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载真实业务差异并维持36题位容量。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 重复检测资格判定与合并领用

在通用资源接口之外，新增了候选对「规则核验 → 合并提交 → 候选组领用 → 处理前口径核验」
的完整链路，领域逻辑统一在 `backend/app/services/merge_policy.py`：

- 阈值按 **实体编码 + 来源组合** 解析（来源组合专属 → 实体默认 `*` → 全局兜底），
  口径以完整版本快照发布（如 v1=0.90、收紧后 v2=0.97），旧版永久保留。
- 候选对按规范化的双方标识存储，A/B 调换顺序、来源顺序互换都得到同一 `pair_key` 与结论。
- 合并候选组只由同一锁定口径版本下核验通过的边做连通分量生成；未达标邻边的对端只列为
  「关联记录」，不会被连带确认。同批次 + 同口径版本 + 同确认成员重复提交幂等，不多建组。
- 领用生成 `golden_merge` 任务并关联候选组、成员快照、检测批次与判定口径；
  处理前可用 basis/verify 接口核验组成员与锁定口径。
- 提交前核对（precheck）比对选中时的相似度/口径快照，返回 `可续办` 或 `应重查`，
  页面保留原选中关系。接受/拒绝结论与审计可按检测批次 trace 回查。

页面入口：`/dup_detect`（判定口径、候选对核验、合并提交、批次回查）与
`/golden_merge?group=<id>`（可领用候选组、已确认范围、组成员及判定口径核验、执行合并）。

主要接口（同时提供连字符/下划线两种风格）：

```text
GET  /api/dup-detect/policy?entity_code=CUSTOMER
POST /api/dup-detect/policy/tighten          # 发布新口径版本
GET  /api/candidate-pairs?batch=...
POST /api/candidate-pairs                    # 登记检测候选对（同 pair_key 幂等）
POST /api/dup-detect/verify-pair             # 候选对规则核验
GET  /api/dup-detect/judge?a=&b=&score=...   # 只读风格的对称判定入口
POST /api/dup-detect/verify-batch            # 整批按同一口径版本核验
POST /api/dup-detect/submit-merge            # 服务端校验并幂等生成候选组
POST /api/dup-detect/selection/precheck      # 可续办 / 应重查
GET  /api/dup-detect/trace?batch_code=...    # 接受/拒收理由与审计回查
GET  /api/merge-groups[?claimable=true]
POST /api/merge-groups/{id}/claim            # 领用，生成 golden_merge 任务
GET  /api/golden-merge/tasks/{id}/basis
POST /api/golden-merge/tasks/{id}/verify
```

通用动作接口同样可用：`POST /api/dup_detect/{id}/actions` 支持
`规则核验`、`合并提交`；`POST /api/golden_merge/{id}/actions` 支持
`领用`、`核验组成员及判定口径`、`执行合并`。

领域：数据工程
子方向：数仓与数据湖
