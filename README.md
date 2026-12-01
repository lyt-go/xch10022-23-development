# 考古发掘资料管理系统

考古学家、发掘技师和文物修复师共同管理考古发掘探方，记录出土遗物遗存，鉴定修复后按发掘规程编制报告归档。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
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

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 遗址登记 | `site_register` | 遗址档案 | 遗址编号、遗址名称、所属年代 |
| 探方布设 | `trench_layout` | 探方档案 | 探方编号、所属遗址、边长尺寸 |
| 地层记录 | `stratum_record` | 地层档案 | 所属探方、层位编号、土层描述 |
| 遗物登记 | `artifact_register` | 遗物档案 | 遗物编号、出土地点、出土层位 |
| 遗迹记录 | `feature_record` | 遗迹档案 | 遗迹编号、所属探方、遗迹类型 |
| 摄影记录 | `photography_log` | 照片档案 | 拍摄对象、拍摄类型、拍摄角度 |
| 绘图档案 | `drawing_archive` | 绘图记录 | 绘图编号、绘图对象、绘图类型 |
| 土样采集 | `soil_sample_tag` | 土样档案 | 样品编号、取样探方、取样层位 |
| 测年鉴定 | `dating_test` | 测年记录 | 送检样品、测年方法、测年结果 |
| 文物修复 | `restoration_record` | 修复档案 | 修复对象、病害类型、修复方法 |
| 保存环境 | `conservation_env` | 环境记录 | 保存空间、温度读数、湿度读数 |
| 陶器类型学 | `ceramic_typology` | 类型记录 | 器物编号、器型类型、纹饰描述 |
| 发掘日志 | `daily_journal` | 日志档案 | 发掘日期、所属探方、工作内容 |
| 测绘记录 | `survey_mapping` | 测绘数据 | 测绘对象、测绘方法、控制点数量 |
| 田野报告 | `field_report` | 报告档案 | 报告编号、所属遗址、报告章节 |
| 学术论文 | `academic_paper` | 论文档案 | 论文标题、研究遗址、作者团队 |
| 合作团队 | `cooperation_team` | 团队档案 | 团队名称、所属机构、参与人员 |
| 公众传播 | `public_outreach` | 传播资料 | 资料名称、传播主题、目标受众 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 重编号勘正与入库核验（遗物登记）

针对历史撞号（如两张旧卡共用 `Q07`，分别是铜镜与残片）提供持久化勘正能力，
核心规则：

- **稳定器物身份**：每件遗物在登记时取得 `器物身份`（`ART-xxxx`），勘正只改业务编号，身份永不变；
  陶器类型稿必须凭器物身份认领器物实例，铜镜的定类结论不会因同号流到残片。
- **编号唯一性**：普通登记的新编号只能对应一件可流通遗物；同号旧卡通过 `legacy` 通道补录并保留撞号事实。
- **勘正沿革持久化**：重编号记录与改正前确切快照（含出土层位）写入独立 `ledger` 表，
  卡片同时保留 `重编号沿革`，不会被后续登记覆盖或丢弃。
- **搁置而非覆盖**：勘正未决期间的登记、入库核验、类型复核统一落成「搁置申请」留痕，
  绝不静默用最近登记覆盖旧依据；勘正办结或撤销后自动放行，可凭原稿/原申请重试。
- **入库核验**：凭器物编号须唯一解析；凭器物身份随时可验独立实体，不被同号卡住；
  核验通过签发入库凭据，已入库不重复签发。

### 专用接口（前缀 `/api/artifact_register`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/corrections` | 发起重编号勘正（旧号冻结、改正前记录留痕） |
| GET | `/corrections` | 回查全部勘正沿革 |
| POST | `/corrections/{id}/complete` | 办结勘正，类型稿按身份跟随、搁置申请放行 |
| POST | `/corrections/{id}/cancel` | 撤销勘正，解除冻结且旧依据原样保留 |
| GET | `/{entry_id}/correction-history` | 按卡片回查单件遗物完整沿革 |
| POST | `/intake-verifications` | 入库核验（按编号或器物身份），签发凭据 |
| GET | `/holds` | 查看搁置申请台账 |
| POST | `/holds/{id}/retry` | 勘正办结后重试搁置申请 |

领域冲突与搁置返回 HTTP 409，`detail` 为可读原因；搁置申请已先行持久留痕。

### 验收脚本（`backend/scripts/`）

```bash
# 领域服务场景：两件旧 Q07、镜改号、原稿重试、新旧号核验、凭据统计
WORKBENCH_DB=runtime/scenario.sqlite3 .venv/bin/python -I scripts/scenario_q07.py
# 边界与安全：撞号认领、撤销重办、未知实体、历史旧卡补录
WORKBENCH_DB=runtime/edge.sqlite3 .venv/bin/python -I scripts/edge_cases.py
# 真实 HTTP 端到端（先在 8015 端口起服务）
.venv/bin/python -I scripts/http_scenario_q07.py
```

