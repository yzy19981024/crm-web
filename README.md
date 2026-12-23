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
| 多用户隔离 | 客户表带 `owner_user_id`；**销售只能看/改自己上传创建的客户**，管理员可见全部 |
| 客户信息展示 | 客户列表（联系人=客户名、客户单位、数据源、分级徽标、沟通次数、最近沟通、日期缺失标记）；**列表行可展开直接查看沟通记录并编辑** |
| 客户筛选 | 省份、城市、沟通日期区间、沟通次数区间、客户质量分级、来源、**数据源**、排序 |
| 客户搜索 | 全库关键词模糊搜索（名称/地址/联系人/电话/仪器/产品族/沟通内容） |
| 新增客户 | 列表内「新增客户」弹窗 |
| 前台改 / 删 | 每行「编辑 / 删除」，删除为软删除（可恢复） |
| 新增沟通记录 | 详情页弹窗：时间、内容、**轮次（留空=自动，也可自由填写任意轮次）**、通话结果、**修改客户分级**、下次跟进 |
| 沟通记录行内编辑 | 客户信息展开面板中，可直接点击修改每条沟通的**内容、日期、通话结果、沟通轮次**（轮次会同步重排）；编辑记录可补录日期 |
| 每日推荐 | 按「距最后沟通 ≥ N 天 + 包含分级 + 每日上限」规则推荐；**候选总数 N / 今日推荐 M 分开展示**；**当日名单快照冻结、不递补**（重新保存规则后才重算）；规则管理员可配置；可导出名单；右侧提供「今日联系客户」入口 |
| 沟通附件 | 每条沟通记录可上传/下载/删除附件（≤25MB/个），详情时间线内展示 |
| 沟通记录导出 | 单客户一键导出沟通记录；也可按当前筛选批量导出全部沟通记录 |
| 统计报表 | 沟通趋势、分级分布、省份分布、沟通次数分布、通话结果、距今天数分布、来源分布、活跃客户 TOP、负责人分布；含「今日/本月联系客户」清单与标准表下载 |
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
│  ├─ main.py             # 应用装配、页面路由
│  ├─ routes/             # 接口分层：auth / customers / dashboard / recommend / imports / admin
│  └─ services/           # 业务：customer_service / recommend_service / excel_service
├─ templates/             # Jinja2：login.html / app.html
├─ static/
│  ├─ css/app.css         # ★ 全部样式 + 响应式断点（CSS 变量集中配色）
│  └─ js/app.js           # 单页应用逻辑（按视图分函数）
├─ data/crm.db            # SQLite 数据库（请定期备份）
├─ backups/auto/          # 导入 / 删除批次时自动生成的独立备份
└─ tests/                 # smoke.py 接口测试、ui_test.py 浏览器截图测试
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
- 管理员按设计可查看全部账号的客户（用于汇总与运维）；普通账号之间完全隔离，访问非本人客户/沟通/附件统一返回「不存在」（不暴露其他账号数据是否存在）。
- 实时刷新签名 `GET /api/version` 也按当前账号可见范围计算：别人改动数据不会触发你页面的刷新。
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
- 推荐：`GET /api/recommend`（当日快照冻结），`GET/PUT /api/settings/recommend`（PUT 后名单重算），`GET /api/export-recommend`
- 导入导出：`GET /api/template?mode=two_sheet|wide`，`POST /api/import/preview`（导入前检查），`POST /api/import`，`GET /api/export`，`GET /api/batches`
- 删除批次：`DELETE /api/batches/{id}`，body 需 `{"password":"当前登录账号密码"}`；仅归档该批次客户并标记批次已删除，删除前自动备份
- 管理：`GET/POST/PUT/DELETE /api/admin/users`，`GET /api/admin/logs`
- 备份：`GET/POST /api/admin/backups`（每日备份），`GET /api/admin/backups/auto`（导入 / 删除批次自动备份）
- 附件：`POST /api/communications/{id}/attachments`，`GET/DELETE /api/attachments/{id}`
- 沟通导出：`GET /api/customers/{id}/communications/export`，`GET /api/export-communications`
- 报表：`GET /api/reports`，`GET /api/reports/contacted-today`（今日联系客户清单）
- 工作台：`GET /api/dashboard`

---

## 六、测试

```bash
python tests/smoke.py       # 接口冒烟：登录/CRUD/轮次/推荐/隔离/权限（需先启动服务）
python tests/ui_test.py     # Playwright 打开真实页面截图 + 检查前端错误（需 pip install playwright && playwright install chromium）
```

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
