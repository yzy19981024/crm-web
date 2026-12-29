# 客户电联辅助系统（CRM Call Assistant）

面向电联/销售场景的客户管理网页应用。复用「本地报价查询系统」的技术栈与交互习惯：
**FastAPI + SQLite + Jinja2 + OpenPyXL + 原生 HTML/CSS/JS**，无需前端构建工具，部署简单、易于二次开发。

> 设计稿与数据库设计见同级目录 `../crm_prototype/`（需求分析、schema、UI 原型）。
> 本目录为**可运行的真实系统**。

---

## 一、功能清单（对应需求）

| 需求 | 实现 |
|---|---|
| 登录 / 注册 | `/login` 页，Cookie 会话；注册默认「销售」角色 |
| 多用户隔离 | 客户表带 `owner_user_id`；**每个账号只能看/改自己名下客户**。管理员默认也只看自己名下数据，需要时可顶栏切换「只读查看其他账号」（黄色横幅提示，任何写操作前后端双重拦截） |
| 客户信息展示 | 客户列表（**序号**、联系人=客户名、客户单位、数据源、分级徽标、沟通次数、最近沟通、日期缺失标记）；**列表行可展开直接查看沟通记录并编辑**；每日推荐同样带序号 |
| 客户筛选 | 省份、城市、沟通日期区间、沟通次数区间、客户质量分级、来源、**数据源**、排序 |
| 客户搜索 | 全库关键词模糊搜索（名称/地址/联系人/电话/仪器/产品族/沟通内容） |
| 新增客户 | 列表内「新增客户」弹窗 |
| 前台改 / 删 | 每行「编辑 / 删除」，删除为软删除（可恢复） |
| 待办事项 | 主菜单「待办」：新建/编辑/删除待办，可关联一个客户（自动带出客户名、单位、联系方式）；字段含新建时间、待办时间（逾期标红）、办理状态（等待/办理中/已完结）、待办事项内容；按日/周/月/全部筛选 + 独立搜索框；多选后批量改状态 / 批量删除 / 导出所选；表格可导出当前筛选、搜索结果或多选（`待办清单_日期.xlsx`）；客户名可点击跳转客户详情；**到期提醒**：待办时间已过显示红色「逾期 n 天」，当天显示「今天到期」，3 天内显示橙色「n 天后到期」；侧栏红点=今天及已到期待办数（悬停显示明细） |
| 销售明细 | 主菜单「销售明细」：**客户 → 订单 → 商品 三层展示**——点客户展开订单、点订单定位具体商品，客户名可点击跳转客户详情。一条商品=一个成交行（34 个字段，本轮新增**物流单号**与**备注**；其余含省份/客户/状态/仪器型号/合同日期/产品货号与品名/市场价/数量/采购折扣与采购价/销售折扣与单价/销售金额/货期/发货时间/申请开票/开票/收款日期与金额/利润/应发提成/总提成/提成发放月份/已发提成/剩余应发/高开票金额/应返佣/返佣申请日期与形式/另支付运费/关联工程师）；**标签提醒**：商品有物流单号=已发货（**商品行标签只显示「未发货」**，已发货不重复显示），发货时间与物流单号只填一个时另一个**红字提醒**「缺物流时间/缺物流单号」；订单据明细自动打「未开票/未收款/未发货/有未发货」（全部未发=未发货，部分已发=有未发货）；订单标签**红色透传**到首层客户行，进页面即可看出哪个客户有未发货/未收款/未开票，点客户看订单、点订单定位商品；**自动计算（可编辑）**：右侧「自动计算」7 项（采购价/销售单价/销售金额/利润/应发提成/剩余应发/总提成）可直接修改并**反向推算**——改采购价/销售单价/销售金额回推折扣，改利润回推销售金额与折扣，改应发提成/剩余应发/总提成回推利润、销售金额与折扣；改市场价/数量/折扣/已发提成按公式重算；选择关联客户后客户名自动填入搜索框。公式：采购价=市场价×采购折扣、销售单价=市场价×销售折扣、销售金额=销售单价×数量、利润=销售金额-采购价×数量、应发提成=利润×0.1、剩余应发=应发-已发、总提成默认=利润×0.2（可手工填，留空自动）；收款金额≠销售金额时**红字标红**；客户必须关联客户管理中的客户；行内点击即可修改、状态下拉直改、每行可删除，订单可新建/编辑/删除（删空商品订单自动清理）；必填缺失红字；**显示选项**可自定义列（记住到本地）；筛选（收款/发货/开票/已发提成/提成发放月份）+ 独立搜索框；**序号+勾选多选**，导出按勾选优先、否则按筛选（`销售明细_日期.xlsx`）；按模板导入/导出，**导入时同一「订单号」自动归入同一订单**（模板含订单号/物流单号/备注列） |
| 新增沟通记录 | 详情页弹窗：时间、内容、**轮次（留空=自动，也可自由填写任意轮次）**、通话结果、**修改客户分级**、下次跟进 |
| 沟通记录行内编辑 | 客户信息展开面板中，可直接点击修改每条沟通的**内容、日期、通话结果、沟通轮次**（轮次会同步重排）；编辑记录可补录日期 |
| 每日推荐 | 按「距最后沟通 ≥ N 天 + 包含分级 + 每日上限」规则推荐；**候选总数 N / 今日推荐 M 分开展示**；**当日名单固定、不递补**（重新保存规则后才重算），客户资料被修改后不再符合规则（改分级/改电话/删除归档等）的会**即时移出显示**（不补位；改回符合条件会重新出现；当天联系过的客户保留，不因新增沟通记录消失）；**规则按账号独立**（每个账号可自己设置、互不影响，管理员默认规则作为未自定义账号的默认值）；规则卡提供「保存推荐规则 / 恢复默认」；可导出名单；右侧提供「今日联系客户」入口 |
| 沟通附件 | 每条沟通记录可上传/下载/删除附件（≤25MB/个），详情时间线内展示 |
| 沟通记录导出 | 单客户一键导出沟通记录；也可按当前筛选批量导出全部沟通记录 |
| 统计报表 | 沟通趋势、分级分布（**环形图带百分比**，右侧数量后显示**当日/当月升降：红色 +n / 绿色 -n**）、**销售/回款/未回款（按月分组柱状、柱顶标注数值 + 总计）**、**利润/应发提成（按月分组柱状、柱顶标注数值 + 总计）**、省份分布、沟通次数分布、通话结果、距今天数分布、来源分布、活跃客户 TOP；含「今日/本月联系客户」清单与标准表下载 |
| 今日联系客户 | 推荐页入口打开独立标签页，展示当天有沟通记录的客户与沟通内容摘要，可下载标准表（与统计报表导出为同一份表，命名 `yyyy-MM-dd客户沟通记录（n）.xlsx`） |
| 无感实时同步 | 数据变更与后台定时校验时**只更新变化的行/卡片**，不整页重建、无加载闪烁，保留滚动位置与展开状态 |
| 新客户导入 | Excel 上传 + 字段映射 + 去重；**两种模板：两 Sheet（客户+沟通）/ 单表宽表** |
| 模板下载 | 两种模板均可下载（含说明页） |
| 数据库导出 | 全库 / 当前筛选；Excel（客户/沟通/合并宽表三 Sheet）或 CSV；销售仅导出自己客户 |
| 管理员 | 用户管理、导入批次（删除需密码校验）、数据备份（含导入自动备份）、系统设置、操作日志 |
| 响应式 UI | 桌面 / 平板 / 手机自适应，侧栏抽屉、表格横向滚动 |
| 可维护性 | 分层结构、集中配置、模板继承、CSS 变量、REST API 清晰分层 |

---

## 二、快速开始

```bash
cd crm_app
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python seed.py        # 首次：创建账号并导入源 Excel（已有数据则跳过）
python run.py         # 启动： http://127.0.0.1:8000
```

- 也可直接执行 `./start_mac_linux.sh`（mac/Linux）或双击 `start_windows.bat`。
- 演示账号：

| 账号 | 密码 | 角色 | 可见范围 |
|---|---|---|---|
| admin | admin123 | 管理员 | 全部客户 |
| sales01 | sales123 | 销售 | 自己上传的客户（演示数据：山东客户 541） |
| sales02 | sales123 | 销售 | 自己上传的客户（演示数据 150） |

> `seed.py` 默认读取 `/Users/yzy/Downloads/客户CRM_三表合并与数据整理.xlsx`，也可传入其它 Excel：
> `python seed.py /path/to/客户数据.xlsx`
> 源表无「客户分级」字段，seed 会按沟通内容做**演示分级**（真实使用中由业务人员在前台设置）。

---

## 三、目录结构（可维护性）

> 交接/运维请看 **[docs/HANDOVER.md](docs/HANDOVER.md)**；工程规范见 **[docs/ENGINEERING.md](docs/ENGINEERING.md)**。

```
crm_app/
├─ run.py                 # 启动入口
├─ seed.py                # 初始化/演示数据
├─ requirements.txt
├─ app/
│  ├─ config.py           # ★ 集中配置：路径、推荐默认规则、分级定义
│  ├─ schema.sql          # ★ 数据库结构唯一来源（建表/视图/索引）
│  ├─ database.py         # 连接、初始化、审计日志
│  ├─ security.py         # 密码哈希、会话令牌
│  ├─ deps.py             # 登录用户 / 管理员 / 数据范围
│  ├─ main.py             # 应用装配、页面路由、startup 自检
│  ├─ selfcheck.py        # ★ 启动自检：未定义全局名 / 导入 / 路由完整性
│  ├─ routes/             # 接口分层：auth / customers / dashboard / recommend / imports / admin / todos / tags / exports
│  └─ services/           # 业务：customer_service / recommend_service / excel_service
├─ templates/             # Jinja2：login.html / app.html
├─ static/
│  ├─ css/app.css         # ★ 全部样式 + 响应式断点（CSS 变量集中配色）
│  └─ js/app.js           # 单页应用逻辑（按视图分函数）
├─ data/crm.db            # SQLite 数据库（请定期备份）
├─ backups/auto/          # 导入 / 删除批次时自动生成的独立备份
├─ tools/                  # data 脚本 + check_all.sh 一键自检
├─ docs/ENGINEERING.md     # ★ 工程规范与发布标准（改动前必读）
├─ AGENTS.md               # 给接手者（含 AI）的硬性要求速查
└─ tests/                 # smoke.py 接口回归、ui_test.py 浏览器测试
```

### 常见二次开发指引（改哪里）
- **加字段**：改 `app/schema.sql` + `routes` 的增改逻辑 + `app.js` 表单/表格；主表加列无需动视图。
- **改推荐规则默认值**：`app/config.py` 的 `DEFAULT_RECOMMEND_RULES`（运行中可管理员界面覆盖）。
- **改配色 / 主题**：`static/css/app.css` 顶部 `:root` 变量。
- **加新接口**：在 `app/routes/` 新建模块，`app/main.py` 中 `include_router` 注册。
- **加新页面**：`templates/app.html` 增加 `<section id="view-xxx">`，`app.js` 的 `nav()` + `renderXxx()`。

---

## 删除导入批次（原「归档」）
- 导入批次列表里的「删除」= 该批次导入的客户归档隐藏（不再出现在客户列表 / 每日推荐 / 报表），批次记录标记「已删除」；数据仍保留，可由备份恢复。
- 防误删两步：① 浏览器确认框（列出批次信息与影响）；② 二次确认弹窗要求输入**当前登录账号密码**，后端校验通过才执行（销售仅能删自己上传的批次；管理员可删所有用户批次，但同样需要自己的密码）。
- 每次导入、每次删除批次都会自动生成**独立备份** `backups/auto/crm_auto_*.tar.gz`（含 crm.db 与附件），保留最近 200 份；管理员「数据备份」页可查看下载。该备份**不受批次删除影响**。

## 账户与数据隔离
- 角色：`admin`（管理员）与 `sales`（普通账号，自助注册默认）。**客户数据的可见范围 = 本人 `owner_user_id` 名下**：客户列表/搜索/筛选、工作台、每日推荐、统计报表、今日联系客户、左下角联系统计，以及所有导出（整库导出、沟通导出、标准导出、推荐名单）都只统计当前账号自己的客户。
- **管理员默认也只统计/只显示自己名下客户**；需要核对其他账号数据时，用顶栏「数据范围」下拉切换（`?owner=<用户ID>`），此模式为**只读**：前端拦截写操作，后端仅放开 GET，任何写请求返回 403；切换后页面顶部有黄色横幅提示，点「切回我的数据」恢复。
- 普通账号之间完全隔离，访问非本人客户/沟通/附件统一返回「不存在」（不暴露其他账号数据是否存在）；待办同样按账号隔离。
- 实时刷新签名 `GET /api/version` 也按当前账号可见范围（含待办）计算：别人改动数据不会触发你页面的刷新。
- **推荐规则按账号独立存储**：账号 A 保存规则不影响账号 B；「恢复默认」= 删除该账号自己的规则（`DELETE /api/settings/recommend`），回退到系统默认基线。
- 标签定义全局共享，但「使用次数」只统计当前账号可见客户。
- 批次：普通账号只能看到、只能删除自己上传的批次（删除仍需输入本人密码）；管理员可管理全部批次。管理员接口（用户管理、日志、备份、推荐规则）仅 `admin` 可访问。

## 四、数据模型

- `customers`（客户主表，主键 `customer_id`）1 ── N `communications`（沟通记录，`customer_id` 外键）
- `users` 用户 / `sessions` 会话 / `import_batches` 导入批次 / `app_settings` 设置 / `audit_logs` 审计
- 扩展表：`customer_instruments`、`customer_contacts`、`source_records`
- 合并视图：`v_customer_communication`（每条沟通+客户字段）、`v_customer_overview`（每客户+统计）
- 沟通轮次：新增时 `round_number = 该客户现有最大轮次 + 1`
- 数据隔离：`customers.owner_user_id = 上传/创建者用户ID`

---

## 五、主要接口（REST /api）

- 认证：`POST /api/auth/login|register|logout`，`GET /api/auth/me`
- 客户：`GET/POST /api/customers`，`GET/PUT/DELETE /api/customers/{id}`，`GET /api/customers/meta`
- 沟通：`GET/POST /api/customers/{id}/communications`，`PUT/DELETE /api/communications/{id}`
- 推荐：`GET /api/recommend`（当日名单固定、不递补；读取时按当前规则复核：资料被改到不符合的移出显示，当天联系过的保留），`GET/PUT/DELETE /api/settings/recommend`（PUT 保存本账号规则并重算名单；DELETE 恢复默认），`GET /api/export-recommend`
- 导入导出：`GET /api/template?mode=two_sheet|wide`，`POST /api/import/preview`（导入前检查），`POST /api/import`，`GET /api/export`，`GET /api/batches`
- 删除批次：`DELETE /api/batches/{id}`，body 需 `{"password":"当前登录账号密码"}`；仅归档该批次客户并标记批次已删除，删除前自动备份
- 管理：`GET/POST/PUT/DELETE /api/admin/users`，`GET /api/admin/logs`
- 备份：`GET/POST /api/admin/backups`（每日备份），`GET /api/admin/backups/auto`（导入 / 删除批次自动备份）
- 附件：`POST /api/communications/{id}/attachments`，`GET/DELETE /api/attachments/{id}`
- 沟通导出：`GET /api/customers/{id}/communications/export`，`GET /api/export-communications`
- 待办：`GET/POST /api/todos`（列表返回 `due_count`/`overdue_count`，每条含 `due_state`），`PUT/DELETE /api/todos/{id}`，`POST /api/todos/bulk`（批量改状态/删除），`GET /api/todos/export`（筛选/搜索/多选导出）
- 销售明细：`GET /api/sales`（扁平列表）、`GET /api/sales/grouped`（客户→订单→商品，含标签）、`POST /api/sales/orders`、`PUT/DELETE /api/sales/orders/{id}`（删除级联商品）、`GET/POST /api/sales`、`GET /api/sales/meta`、`PUT/DELETE /api/sales/{id}`、`GET /api/sales/template`（导入模板，含订单号/物流单号/备注）、`GET /api/sales/export`（勾选优先，否则按筛选）、`POST /api/sales/import/preview`、`POST /api/sales/import`（同订单号合并为一个订单）
- 报表：`GET /api/reports`（含分级当日/当月升降 `grade_delta`），`GET /api/reports/contacted-today`（今日联系客户清单）
- 数据范围：所有 GET 接口支持 `?owner=<用户ID>`（仅管理员，只读）
- 工作台：`GET /api/dashboard`

---

## 六、测试与质量门禁

```bash
python -m app.selfcheck          # 启动自检：未定义全局名（漏 import）/ 模块导入 / 路由完整性
tools/check_all.sh               # 自检 + 语法编译
RUN_SMOKE=1 tools/check_all.sh   # 再加接口冒烟（需先启动服务）
# 若系统 python3 没装 fastapi（如 macOS 自带 3.9），用项目解释器：PYTHON=/path/to/python3 RUN_SMOKE=1 tools/check_all.sh
python tests/smoke.py            # 接口回归（自动清理测试数据）；也可 CRM_BASE=... 指向其他环境
python tests/ui_test.py          # Playwright 页面测试（需 pip install playwright && playwright install chromium）
```

- **启动即自检**：`app/selfcheck.py` 在 FastAPI startup 阶段执行，任何未定义全局名、模块导入失败、路由重复/不可调用，都会让服务**拒绝启动**（历史事故：`tags.py` 用了 `view_user` 却没 import，导致 `/api/tags` 500）。
- 冒烟覆盖：登录、工作台、客户 CRUD、沟通轮次、标签、待办（含到期 overdue 标记与计数）、销售明细（计算公式/必填校验/筛选/导出/账号隔离 404/客户→订单→商品三层与标签/订单级联删除）、报表/今日联系客户、推荐、导出、导入模板、管理员、只读数据范围、销售隔离（他人客户 404 / 管理员接口 403）、**推荐规则按账号独立与恢复默认**。
- **工程规范**：[docs/ENGINEERING.md](docs/ENGINEERING.md) —— 影响面检查清单、回归矩阵、发布流程、数据纪律、AI 协作规则；[AGENTS.md](AGENTS.md) 为速查版。

---

## 七、部署

- 详见 `deploy/DEPLOY.md`：Docker Compose（推荐）或 systemd + Nginx。
- 已有文件：`Dockerfile`、`docker-compose.yml`、`docker-entrypoint.sh`、`deploy/nginx.conf`、`deploy/crm.service`。
- 生产建议单实例单 worker（SQLite），定期备份 `data/`（含 `crm.db` 与 `uploads/` 附件）。

## 八、说明与后续

- 数据备份：定期复制 `data/crm.db`；生产建议加定时备份与只读副本。
- 部署：可 `uvicorn app.main:app --host 0.0.0.0 --port 8000`（如需公网请置于反向代理并启用 HTTPS）。
- 跨浏览器：CSS 使用标准 flex/grid/媒体查询；已在 Chromium 内核验证，兼容现代 Chrome/Edge/Safari。
- 可继续扩展：客户回收站（恢复已删客户）、字段自定义、沟通附件、多联系人、批量分配负责人、数据看板导出等。
