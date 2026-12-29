# 交接文档（HANDOVER）

> 写给接手本项目的同事或 AI。
> 先读 **[AGENTS.md](../AGENTS.md)**（硬性约束）和 **[docs/ENGINEERING.md](ENGINEERING.md)**（工程规范/发布流程/回归矩阵）；本文档回答：**系统怎么运转、数据在哪、怎么上线、坑在哪**。
> 文档时间：2026-12-24。若与代码不一致，以代码 + `git log` 为准。

---

## 1. 系统是什么

**客户电联辅助系统（CRM）**：给销售/客服按账号管理客户与电话沟通记录，提供每日推荐跟进名单、待办提醒、统计报表、Excel 导入导出、附件、多账号数据隔离。

- 技术栈：**Python 3.11 + FastAPI + SQLite + Jinja2 + 原生 HTML/CSS/JS**（无前端构建、无 Node）
- 单进程单 worker 运行（SQLite 写并发有限，**不要加 `--workers`**）
- 生产：`/opt/crm_app`，内网 `http://10.0.8.62:8010`，公网经 cheapyun 控制台端口映射到 8010/tcp（具体公网端口以控制台为准）
- 本地：`python run.py` → `http://127.0.0.1:8000`

---

## 2. 当前状态（2026-12-29 10:38 部署后）

| 项 | 值 |
|---|---|
| 应用版本 | `1.0.0`（`app/config.py::APP_VERSION`） |
| 最近提交 | `40ef4f8`（销售明细：客户→订单→商品三层 + 物流单号/备注 + 标签提醒） |
| 生产客户（active） | **5166**：admin(1) 1610 / 19153188295(4) 200 / admin2(5) 1642 / 1125054717@qq.com(6) 1714（sales01/02 各 0） |
| 沟通记录 | 6626 |
| 待办 | 23 |
| 导入批次 | 4 |
| 销售明细 | 1 个订单 / 1 件商品（admin2 已录 1 条） |
| DB 大小 | 约 6.4 MB |
| 附件 | 0 |
| 静态资源版本 | 模板中 `?v=2026122914`（改动前端必须 bump） |

生产账号（密码请在「管理员中心 → 用户管理」查看/重置，**不要在仓库或聊天里记录真实密码**）：

| 用户名 | 角色 | 说明 |
|---|---|---|
| `admin` | 管理员 | 系统管理员 |
| `admin2` | 普通(sales) | 「管理员副本」：复制了 admin 创建时的客户数据，独立数据，用于交接/演示 |
| `19153188295` | 普通(sales) | 客户自助注册，自行导入 200 个客户 |
| `1125054717@qq.com` | 普通(sales) | 客户自助注册（XCC），自行导入 1715 个客户 |
| `sales01` / `sales02` | 普通(sales) | 早期演示账号，local 库有、生产有 |

---

## 3. 五分钟跑起来（本地）

```bash
cd crm_app
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python run.py                       # http://127.0.0.1:8000
```

- 本地库 `data/crm.db` 首次启动自动建表/迁移/写默认标签
- 本地默认账号 `admin / Crm@2026!Init`（仅本地；生产已轮换）
- 改代码后必须重启 `run.py`（uvicorn 无 reload）
- 自检与质量门禁见 §11

---

## 4. 目录结构与职责

```
crm_app/
├─ run.py                  # 本地启动入口（uvicorn）
├─ app/
│  ├─ main.py              # FastAPI 应用装配：路由 include、startup 自检、/ 与 /login 页面
│  ├─ config.py            # 路径/常量/默认推荐规则/分级文案（改配置先看这里）
│  ├─ database.py          # 连接、db() 上下文、init_db() 建表迁移、rows()、log_action()
│  ├─ deps.py              # get_current_user / require_admin / view_user(owner 只读) / owner_scope_sql
│  ├─ selfcheck.py         # 启动自检（未定义全局名/导入/路由重复或不可调用）→ 有问题拒绝启动
│  ├─ schema.sql           # 全部建表语句（新增表用 CREATE TABLE IF NOT EXISTS 即自动迁移）
│  ├─ routers.py           # 汇总注册各 APIRouter
│  ├─ routes/              # 接口层：auth/customers/dashboard/reports/recommend/todos/sales/imports/exports/attachments/tags/admin/backup
│  ├─ services/            # 业务层：customer_service(查询/统计重算)/recommend_service(规则+快照)/sales_service(销售明细计算/校验/模板导入)/excel_service(解析导出)/backup_service(自动备份)
│  ├─ templates/           # Jinja2：app.html(单页应用骨架) / login.html
│  └─ static/              # css/app.css、js/app.js（全部前端逻辑，约 2600 行）
├─ tools/                  # 一次性/可重复的数据脚本：rebuild_dataset.py / dedupe_merge_by_name.py / purge_test_data.py / check_all.sh
├─ tests/                  # smoke.py（接口冒烟，stdlib 即可）+ ui_test.py（Playwright 端到端）
├─ scripts/                # backup.sh（每日备份）、deploy.sh（一键部署到生产）
├─ deploy/                 # DEPLOY.md / SERVER_STATUS.md / systemd unit / nginx 示例
├─ docs/                   # ENGINEERING.md / HANDOVER.md（本文）/ 数据合并说明 / 数据重建说明 / 需求分析与数据库设计
├─ data/                   # crm.db + uploads/（附件），不入库
├─ backups/                # 手动/自动备份产物，不入库
└─ screenshots/            # README 截图
```

---

## 5. 数据模型（核心表）

| 表 | 作用 | 关键字段/说明 |
|---|---|---|
| `users` | 账号 | `role=admin\|sales`；`password_plain` 供管理员查看；`sessions` 存登录 token |
| `customers` | 客户（本来一行=一客户） | `owner_user_id` 决定归属；`status='active'`/软删除；`communication_count`、`last_communication_date` 由重算维护；`grade` A/B/C/D；`import_batch_id` 溯源批次 |
| `communications` | 沟通记录 | 一个客户 1—N 条；`communication_date`、`round_number`（轮次）、`round_explicit`（手动/自动）、`content`（沟通内容）、`contact_result`（通话结果）、`grade_after`（本次后分级）、`next_follow_up_date`；`original_note_*`/`source_*` 保留导入原文 |
| `customer_contacts` / `customer_instruments` | 多联系人 / 仪器 | 可扩展，当前主要用 customers 上的冗余字段 |
| `tags` / `customer_tags` | 标签 | 默认「已加微信/有故障/已成交」，管理员可增删 |
| `grade_changes` | 分级变更流水 | 统计报表「当日/当月分级升降」数据来源 |
| `import_batches` / `source_records` | 导入批次 / 溯源 | 批次计数 inserted/updated/skipped；删除批次=客户归档 |
| `communication_attachments` | 沟通附件 | 文件落 `data/uploads/attachments/` |
| `todos` | 待办 | `status=waiting\|doing\|done`；`due_date`；冗余客户名/单位/电话；`owner_user_id`；`todo_title` 待办标题（显示在客户名称下方，可空；老数据为 NULL） |
| `sales_details` | 销售明细 | 一条=一次成交；32 个业务字段 + `owner_user_id`/`import_batch_id`；计算列 `purchase_price/sale_price/sale_amount/profit/commission_payable/commission_remaining/total_commission` 由 `sales_service.compute()` 落库；`customer_id` 必须关联本账号 active 客户；`status=正常\|退货` |
| `app_settings` | 配置 | `recommend.rules`（系统默认规则）、`recommend.rules.user.<uid>`（某账号自定义规则，未自定义回退默认） |
| `recommend_snapshots` | 每日推荐快照 | `(snapshot_date,user_id,customer_id,rank,rules_hash)`；当天名单不递补；读取时按当前规则复核，客户资料被改到不符合的移出显示（当天联系过的保留）；自动保留最近 60 天，更早的在新名单生成时清理 |
| `export_counters` | 导出流水号 | 键如 `2026-12-24|客户沟通记录`，用于 `（1）（2）…` 命名 |
| `audit_logs` | 操作日志 | `log_action()` 写入，管理员中心「操作日志」可查 |

**统计字段纪律**：任何增删/修改沟通、导入、清理脚本之后，必须调用 `customer_service.recalc_stats(conn, customer_id)`（或批量重算），否则列表「沟通次数/最近沟通」与报表会不一致。

---

## 6. 权限与数据范围（最容易改错的地方）

- **角色**：`admin`（管理员）、`sales`（普通账号，自助注册默认）。
- **数据归属**：客户/沟通/待办/附件全部按 `owner_user_id` 归属到账号，**默认只可见自己的数据**。
- **读接口**：用 `deps.view_user(request, owner)` → 管理员可用 `?owner=<uid>` **只读**查看他人数据（前端「数据范围」下拉）；普通账号忽略该参数。
- **写接口**：用 `deps.get_owned_customer()` / 自身 owner 校验，越权（不存在或非本人）统一返回 **404「客户不存在」**，不暴露存在性。
- **管理员只读视图**：`view_scope` 下前端隐藏/禁用写按钮，后端对 `owner!=self` 的写操作返回 403。
- **推荐规则按账号独立**：`PUT /api/settings/recommend` 写当前账号；`DELETE` 恢复默认（删除本账号覆盖）；快照按 `user_id` 隔离。
- **待办**：列表/导出/批量均限定本账号；管理员只读查看他人。
- **`GET /api/version`**（无感刷新签名）按当前账号可见范围计算，别人改动不会触发你的页面刷新。
- 新增任何「列表/统计/导出」接口时，**必须**复用 `view_user` 或 `owner_scope_sql`，否则就是越权/串数据。

---

## 7. 接口地图（`/api`）

| 模块 | 方法与路径 | 说明 |
|---|---|---|
| 认证 | `POST /login` `POST /register` `POST /logout` `GET /me` | Cookie 会话（7 天） |
| 客户 | `GET /customers` `GET /customers/meta` `GET /customers/{id}` `POST /customers` `PUT /customers/{id}` `DELETE /customers/{id}` `POST /customers/{id}/restore` | 列表支持筛选/排序/分页/全库搜索（多词 AND） |
| 沟通 | `GET/POST /customers/{id}/communications` `PUT/DELETE /communications/{id}` | 新增时 `round_number` 留空=自动 |
| 工作台 | `GET /dashboard` `GET /version` | 汇总卡 + 数据签名 |
| 推荐 | `GET /recommend` `GET/PUT/DELETE /settings/recommend` `GET /export-recommend` | PUT 保存本账号规则并重算名单；DELETE 恢复默认 |
| 待办 | `GET/POST /todos` `PUT/DELETE /todos/{id}` `POST /todos/bulk` `GET /todos/export` | 列表返回 `due_count/overdue_count`，每条含 `due_state` |
| 销售明细 | `GET /sales`（扁平）`GET /sales/grouped`（客户→订单→商品+标签）`POST /sales` `GET /sales/meta` `PUT/DELETE /sales/{id}` `POST /sales/orders` `PUT/DELETE /sales/orders/{id}` `GET /sales/template` `GET /sales/export` `POST /sales/import/preview` `POST /sales/import` | 按账号隔离；导出勾选优先、否则按筛选；订单删除级联商品；导入同「订单号」合并到同一订单 |
| 报表 | `GET /reports` `GET /reports/contacted-today` | 含今日/本月联系客户清单 |
| 导入 | `GET /template?mode=two_sheet\|wide` `POST /import/preview` `POST /import` `GET /batches` `DELETE /batches/{id}` | 预览检查 + 字段映射 + 批次删除需密码+二次确认 |
| 导出 | `GET /export` `GET /export-communications` `GET /export-standard` `GET /customers/{id}/communications/export` | 见 §8.4 |
| 附件 | `POST /communications/{id}/attachments` `GET/DELETE /attachments/{id}` | 单文件 ≤30MB |
| 标签 | `GET /tags` `POST /tags` `DELETE /tags/{id}` `PUT /customers/{id}/tags` | 管理员增删标签 |
| 管理 | `GET/POST/PUT/DELETE /users` `GET /logs` `GET/POST/DELETE /backups` `GET /backups/auto` | 仅管理员 |

---

## 8. 关键业务规则

### 8.1 沟通轮次
- 新增沟通时 `round_number` 留空 → 自动 `MAX(round_number)+1`（`round_explicit='否（自动生成）'`）；也可手选/手填任意轮次。
- 行内编辑轮次会**按日期重排相邻记录**（避免轮次与时间倒挂）；补录日期的记录参与重排。
- 修改内容/日期/结果优先走「行内编辑」（无弹窗、不丢展开状态）。

### 8.2 备注解析与日期识别（历史数据重建规则）
- 备注**只拆分、不改写、不总结、不删除**；每个日期段=一条沟通。
- 四位 MMDD（如 `1014`）= 2026-10-14；首次联系常无「1、」，`2、`/`3、` 表示第 2/3 次沟通。
- 无序号但含多个日期（如「0828挂断…1119挂断」）按日期拆多条；同一客户无日期的沟通合并为一条。
- 固话区号不得误判为日期（`_is_date_run()` 电话守卫）。
- 同名客户按**名字**合并；单位/电话/仪器用 ` / ` 并列保留。
- 重建/合并脚本：`tools/rebuild_dataset.py`、`tools/dedupe_merge_by_name.py`；细节见 `docs/数据合并说明.md`、`docs/数据重建说明.md`。

### 8.3 导入流程
1. 下载模板（两 Sheet：客户+沟通 / 单表宽表）
2. 选文件 → **导入前检查**（表头识别、行数、必填缺失、重复客户提示）
3. 表头别名自动识别；识别不了可手动指定「客户名称列」
4. 入库：按当前账号归属（`owner_user_id`）；同账号内按客户名/单位去重合并；统计 inserted/updated/skipped；写 `import_batches` + `source_records`
5. 导入后自动生成一次独立备份（`backup_service`）
6. 批次可删除：**需登录密码 + 二次确认**，删除=该批次客户归档隐藏（批次记录保留标记「已删除」），删除前自动备份

> 用户故障案例：源表列名不规范时曾出现「只导入 1 行（示例行）」——先跑导入前检查看 skipped 原因。

### 8.4 导出与命名
| 导出 | 入口 | 文件名 |
|---|---|---|
| 全库/筛选 | 导入导出页 | Excel 三 Sheet（客户/沟通/合并宽表）或 CSV |
| 标准导出 | 客户列表/筛选 | 按客户合并沟通：`日期：内容`（三空格分隔） |
| 沟通导出 | 列表筛选 / 单客户 | 沟通明细 |
| 今日/本月联系客户 | 统计报表 + 今日页 | `yyyy-MM-dd客户沟通记录（n）.xlsx`（n 由 `export_counters` 递增） |
| 推荐名单 | 每日推荐 | 当日推荐客户清单 |
| 待办 | 待办页 | `待办清单_yyyy-MM-dd.xlsx`（支持当前筛选/搜索/多选） |
| 销售明细 | 销售明细页 | `销售明细_yyyy-MM-dd.xlsx`（勾选优先，否则按筛选；计算列灰底；含订单号/物流单号/备注列） |

### 8.5 每日推荐
- 规则字段：距最后沟通 ≥N 天、包含分级、每日上限、排除无电话、包含从未联系、排序策略。
- **当日名单固定、不递补**：同账号同规则当天不再生成新候选，**保存规则**或点「恢复默认」后重算；名单读取时按当前规则**复核**，客户**资料**被修改后（改分级、改电话、删除归档等）不再符合条件的会即时移出显示（快照行保留，不触发补位；改回符合条件的会重新出现）。**当天联系过的客户仍保留**——新增当天沟通记录不会把客户挤出名单，符合「联系后名单不减」的既定口径。
- 规则按账号独立保存；系统默认规则是未自定义账号的默认值（`app_settings.recommend.rules`）。

### 8.6 待办
- 状态：等待 / 办理中 / 已完结；`PUT` 改状态、`POST /todos/bulk` 批量改状态/删除。
- 到期计算：`due_state = overdue | today | soon | normal`；侧栏红点 = 今天及已到期数；表格里逾期红字、今天到期红字、3 天内橙色。
- 待办内容冗余客户名/单位/电话，客户被改名/删除后待办仍可读。

### 8.7 销售明细
- **三层结构**：客户 → 订单（`sales_orders`）→ 商品（`sales_details`）。首层按客户聚合展示（订单数/商品数/销售金额合计/最近合同日期），点客户展开订单、点订单定位商品；客户名可跳客户详情。新建商品时若只传 `order_id`，后端自动取该订单的客户（不再要求前端重复传客户）。
- **标签规则**（`sales_service.item_tags/order_tags/merge_tags`）：
  - 商品：`tracking_number` 非空 → 「已发货」，否则「未发货」。**商品层前端标签行不显示「已发货」**（有单号即已发，无需噪音），仍返回该标签供订单聚合；**发货时间与物流单号只填一个**时，另一个红字提醒「缺物流时间」/「缺物流单号」（`.sale-warn`，列表单元格与标签行同时标注）。
  - 订单：明细未开票 → 「未开票」；未收款 → 「未收款」；全部未发 → 「未发货」；部分已发 → 「有未发货」。
  - 客户：合并其订单标签（**红色** `tag-chip tag-red` 显示在第一层客户行），进页面即可看到哪个客户有未发货/未收款/未开票，逐层点开定位到具体订单与商品。
- **订单维护**：`POST /api/sales/orders` 新建（可手工填订单号，同客户下重复会 400）、`PUT` 改订单号/备注、`DELETE` 级联删除商品；商品被删空时同事务自动删除空订单（`delete_sale`）。
- 计算口径（`app/services/sales_service.py::compute`）：采购价=市场价×采购折扣、销售单价=市场价×销售折扣、销售金额=销售单价×数量、利润=销售金额-采购价×数量、应发提成=利润×0.1、剩余应发提成=应发提成-已发提成、总提成默认=利润×0.2。
- 总提成允许手工填写（需求清单把它列为手工字段）：**填了就用填的值，留空/清空则按利润×0.2 自动计算**。
- **自动计算可编辑 + 反向推算**（前端 `saleCalcPanelHtml/_saleCalcForward/saleCalcInput`，后端 `compute(row, provided=())`）：
  - 采购价/销售单价/销售金额 → 回推 `purchase_discount`/`sale_discount`；利润 → 回推销售金额与销售折扣；应发提成/剩余应发/总提成 → 回推利润、销售金额与销售折扣；改源字段（市场价/数量/折扣/已发提成）→ 清空覆盖按公式重算。
  - **覆盖语义**：显式给定派生字段时后端 `compute(row, provided)` 保留该值并落库；`PUT` 只传非派生字段（如改市场价）时保留旧派生值再按公式重算，避免误清。序列化读取时传全部派生字段以保证展示与库值一致。
  - 数字输入统一 `step="any"`：反推折扣是 6 位小数（如 `0.375799`），`step=0.01` 会触发浏览器 stepMismatch，表单**静默不提交**（本次踩坑）。
  - 清空派生字段时立即回填公式值：`_saleCalcForward(keep, forceAll)` 中 `forceAll` 强制写入当前焦点输入框（平时焦点字段不回写，避免打断输入）。
- 选择关联客户后，客户名称自动填入搜索框（`salePickCust` 写回 `#saleCustSearch`），并显示「已选：客户名 单位」。
- 折扣按小数录（`0.52`=52 折）；收款金额≠销售金额时列表/弹窗红字提示，不改数据。
- 必填：客户名称（必须关联本账号 active 客户）、产品货号、产品名、市场价、采购折扣、销售折扣、客户合同日期；缺失行内红字/提交校验 400。
- 列表：勾选框+小序号（与客户管理风格一致）、行内点击改字段、状态下拉直改、显示列可自定义（localStorage `crm_sales_cols_v1`）、筛选（收款/发货/开票/已发提成/提成发放月份）+ 独立关键词搜索、分页、多选导出。
- 导入：`GET /api/sales/template` 下载模板，预览返回 `{total,valid,error_count,errors}`，导入按表头别名识别、客户名称匹配本账号客户，导入前自动备份（`before_sales_import`，成功后 `after_sales_import`）。
- 隔离：所有读写按 `owner_user_id` 过滤；他人明细 404；只读视图禁止增删改（前端提示 + 后端 `readonly` 用户无写权限）。

### 8.8 无感局部刷新（前端约定）
- `api()` 对非 GET 成功后 `markDataChanged()`（300ms 防抖）→ `refreshAll({force:true})`；每 10s 轮询 `/api/version` 比对签名；窗口 focus/visibility 立即核对。
- 静默路径**只 patch 变化的行/卡片**（`patchTable/patchRows/patchChildren`），禁止整页 `innerHTML`、禁止出现「加载中」、禁止收起展开面板、刷新后恢复滚动位置。
- **视图再次进入必须静默**：每个 `renderXxx(silent)` 头部用 `silent = enterView(el, silent); el.dataset.rendered='1';`，`enterView` 发现 `dataset.rendered` 已存在就自动转静默——否则每次点侧栏/标签都会走非静默分支，整页写「加载中…」再重建，肉眼即为闪白。
- `renderXxx('force')` 是"强制整页重建"的唯一入口（重置筛选/重置显示列/恢复默认规则这类需要同步工具栏控件状态的场景）：它会跳过 `enterView`、跳过「加载中」占位，直接重建外壳。
- 编辑中（弹窗打开/输入框聚焦）跳过后台刷新，避免覆盖用户输入。
- **当前页面写进 URL hash**：`#/customers`、`#/todos`、`#/detail/C000074`（`setHash` 用 `history.replaceState`，不产生浏览器历史）；`DOMContentLoaded` 按 hash 恢复视图/客户详情，`hashchange` 响应前进后退。刷新（F5）不再跳回工作台。
- 待办排序：`DONE_LAST_SQL`（`ORDER BY CASE t.status WHEN 'done' THEN 1 ELSE 0 END, t.due_date, t.todo_id`）——已完结统一沉底，列表与导出共用。

---

## 9. 数据文件与备份

| 位置 | 内容 |
|---|---|
| `data/crm.db` | SQLite 主库（生产约 5MB） |
| `data/uploads/attachments/` | 沟通附件原文件 |
| `backups/crm_backup_*.tar.gz` | 手动备份（管理员中心可创建/下载），保留最近 **14** 份 |
| `backups/auto/` | 业务自动备份（客户导入/销售明细导入/删除批次前），保留最近 **200** 份 |
| `backups/crm_*.db` | 部署前 DB 快照（scripts/deploy.sh） |
| 服务器 `scripts/backup.sh` | 每日 **02:00**（systemd timer `crm-backup.timer`）打包 DB+uploads，保留 14 份 |

**恢复流程（务必先停服务）**：

```bash
systemctl stop crm-web
cd /opt/crm_app
tar xzf backups/crm_backup_YYYYMMDD_HHMMSS.tar.gz -C data/   # 覆盖 crm.db + uploads
chown -R root:root data
systemctl start crm-web
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8010/login   # 期望 200
```

清理测试数据：`tools/purge_test_data.py`（按「测试/冒烟测试」前缀，带 `--apply` 才真删，并重算统计）。

---

## 10. 部署与运维

| 项 | 值 |
|---|---|
| 主机 | `cheap-host1.cheapyun.com`（NAT VPS，VM510114280） |
| SSH | `ssh -i ~/.ssh/crm_deploy -p 17048 root@cheap-host1.cheapyun.com`（**只有该 key 被授权**；短时间多次连接会限流，重试即可） |
| 内网 IP | `10.0.8.62`(eth1) / `192.168.2.110`(eth0) |
| 应用目录 | `/opt/crm_app` |
| 服务 | `crm-web.service` → `uvicorn app.main:app --host 0.0.0.0 --port 8010 --workers 1` |
| Python | 复用 `/opt/bj261211-web/.venv/bin/python3.11`（该机**无外网 pip**，不要新建 venv 装包） |
| 定时备份 | `crm-backup.timer`（每日 02:00，`scripts/backup.sh`） |
| 日志 | `journalctl -u crm-web -n 100 --no-pager` |
| 公网 | cheapyun 控制台端口映射 `公网端口 → 10.0.8.62:8010 (tcp)`；HTTPS/反代未配置 |

**升级流程**（本地改完、测试通过后）：

```bash
cd crm_app
scripts/deploy.sh          # 备份 + rsync + 重启 + 输出 login 状态码/版本号
```

验证：`/login` 200、页面 `?v=` 是新的、`journalctl -u crm-web -n 50` 无异常、关键页面/接口手点一遍。
**回滚**：`git revert <sha>` → `scripts/deploy.sh`；数据回滚用 §9 备份。

常见故障：
- SSH `kex_exchange_identification: Connection reset` → 连接被限流，等 10–15s 重试
- 静态资源 404 / 页面不更新 → 检查 `?v=` 是否 bump、用户是否 `Ctrl+F5`
- 服务起不来 → `python -m app.selfcheck`（启动自检会拒绝带 NameError 的代码）
- `Address already in use`（本地 8000）→ `lsof -ti tcp:8000 | xargs -r kill -9`

---

## 11. 质量门禁与测试

```bash
python -m app.selfcheck            # 启动自检：未定义全局名 / 导入 / 路由完整性
tools/check_all.sh                 # 自检 + 语法编译
RUN_SMOKE=1 tools/check_all.sh     # 再加接口冒烟（需本地服务已启动）
PYTHON=<python> tools/check_all.sh # 指定解释器（本机默认 python3 可能缺依赖）
```

- `tests/smoke.py`：登录、工作台、客户 CRUD、沟通轮次、标签、待办（含到期）、报表/今日页、推荐、导出、导入模板、管理员、只读数据范围、销售隔离（他人客户 404 / 管理接口 403）、**推荐规则按账号独立与恢复默认**。会创建「冒烟测试…」数据并**自动清理**。
- `tests/ui_test.py`：Playwright 端到端（需 `pip install playwright && playwright install chromium`）。本机用 DSH 运行时：
  `/Users/yzy/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3`
- 前端改动后必须确认：无 console 报错、静默刷新无闪烁/不收起展开面板、`?v=` 已 bump。

---

## 12. 踩坑记录（历史事故 → 结论）

| # | 事故 | 根因 | 现在的防线 |
|---|---|---|---|
| 1 | `/api/tags` 500 | `tags.py` 用了 `view_user` 却没 import | 启动自检拒绝启动；smoke 覆盖 |
| 2 | 保存客户「没反应」 | 曾为禁用输入历史随机改 `input name`，导致读不到值 | 不改 name + `readForm()` 兜底 |
| 3 | 两个标签页同客户互相串 | DOM id 重复 `cdetail-<id>` | 全部带视图前缀 `crow-<prefix>-<id>` |
| 4 | 改信息后展开面板被收起、页面往上跳 | 静默刷新整表重建、展开状态丢失 | in-place patch + `state.expanded*` 恢复 + 滚动位置恢复 |
| 5 | 用户看不到新版本 | 静态缓存 | `?v=2026MMDDHH` 必须 bump + 告知 `Ctrl+F5` |
| 6 | 固话被当成日期 | `0530-5198226` 命中日期正则 | `_is_date_run()` 电话守卫 |
| 7 | 搜索「王君 139…」查不到 | 整串当一个关键字 | 空格分词 AND |
| 8 | 备注大量缺失 | 用了旧版源 Excel | 以 `2019-2024客户表_整理后(1).xlsx` 重建 |
| 9 | 同名客户没合并 | 先按「名字+单位」合并 | 改为仅按名字合并 |
| 10 | 切标签/侧栏时页面整体闪白（每日推荐最明显） | 每次 nav 都走非静默渲染，整页写「加载中…」再重建 | `enterView`+`dataset.rendered` 让再次进入走静默 patch；`force` 专门用于重置类操作 |
| 10 | 导入只进示例行 | 列名不规范→几乎全 skipped | 导入前检查 + 手动指定客户名称列 |
| 11 | 服务器没有 sqlite3 命令 | 精简镜像 | 用 `/opt/bj261211-web/.venv/bin/python3.11 -c` |
| 12 | 本机 python3 缺依赖 | 系统 Python 无 fastapi/playwright | 用 DSH runtime 解释器 |
| 13 | 部署 SSH 被拒 | 用了默认 `id_ed25519` | 统一 `-i ~/.ssh/crm_deploy` |

---

## 13. 交接清单 / 已知限制 / 后续建议

**接手必做**
1. 拿到服务器 SSH key（`~/.ssh/crm_deploy`）与 cheapyun 控制台账号；确认公网端口映射现状。
2. 登录 `admin` 检查「管理员中心 → 用户管理/备份/操作日志」。
3. 跑 `tools/check_all.sh` + `RUN_SMOKE=1` 确认本地环境。
4. 阅读 `docs/ENGINEERING.md §7`（发布流程）后再动生产。

**已知限制**
- SQLite 单写者：**只能单 worker**；并发高时写会排队（`database is locked` 重试已内置超时）
- 没有 HTTPS/反向代理、没有登录失败锁定/验证码（内网/小团队定位）
- 软删除客户有恢复接口（`POST /customers/{id}/restore`）但前端无「回收站」界面
- 附件功能可用，但生产当前 0 附件
- 无邮件/短信提醒；待办提醒仅站内红点
- 时区固定 `Asia/Shanghai`
- 数据导入按「当前账号」归属；管理员不能代替他人导入

**后续建议（按价值排序）**
1. 客户回收站 UI（恢复误删）
2. 客户负责人批量分配（管理员把某批客户转给某销售）
3. 操作日志检索与导出
4. HTTPS + Nginx 反代 + 访问日志
5. 字段自定义 / 多联系人 UI
6. 报表增加导出与时间维度对比

---

## 14. 变更记录

| 日期 | 提交 | 内容 |
|---|---|---|
| 2026-12-29 | 见 `git log` | 统计报表：移除「负责人客户分布」；新增「销售/回款/未回款（按月）」与「利润/应发提成（按月）」两张分组柱状图（按客户合同日期归月，每根柱顶标注数值、图下方显示各系列总计），数据源 `sales_details` 并按账号数据范围过滤 |
| 2026-12-29 | 见 `git log` | 销售明细：商品标签行不再显示「已发货」；发货时间/物流单号只填一个时红字提醒（缺物流时间 / 缺物流单号，列表与标签行同标） |
| 2026-12-29 | 见 `git log` | 销售明细三层改造：新增 `sales_orders` 订单层与 `sales_details.order_id`，商品新增物流单号/备注，商品「已发货/未发货」与订单「未开票/未收款/未发货/有未发货」标签并透传到客户层红色显示；新增 `GET /api/sales/grouped` 与订单 CRUD；导入按「订单号」合并同一订单 |
| 2026-12-25 | 见 `git log` | 待办新增 `todo_title`（客户名称下方显示，导出含「待办标题」列，编辑弹窗可填）；列表默认按 `due_date` 升序（逾期/即将到期在前，时间越远越靠后，不再按状态分组） |
| 2026-12-25 | 见 `git log` | 按需求变更取消订单跟进模块；历史数据合并进待办（`tools/merge_orders_into_todos.py`） |
| 2026-12-24 | `eedf5ec` | 推荐规则按账号独立 + 恢复默认；待办到期提醒/侧栏红点 |
| 2026-12-24 | `82820cf` | 启动自检 `app/selfcheck.py`、`tools/check_all.sh`、`docs/ENGINEERING.md`、`AGENTS.md` |
| 2026-12-24 | `76aee32` | 修复 `/api/tags` 500（补 import） |
| 2026-12-23 | `aed07a1` / `a7b8b0e` | 待办模块、客户/推荐序号、分级分布升降与百分比、管理员只读数据范围 |
| 2026-12-23 | `8c1bad7` | 账户隔离加固（404 语义、版本签名 scope、标签计数 scope） |
| 2026-12-22 | `5ceb6a4` 等 | 无感局部刷新、推荐快照冻结、今日联系客户页、导出命名流水号 |
| 2026-12-18 | — | 数据重建（1587 客户 / 2319 沟通）、同日上线服务器与 GitHub |

> 更早的详细历史看 `git log --oneline` 与各次提交信息。
