# 工程规范与发布标准

> 本文件是本项目的**强制规范**。任何人（包括 AI 助手）改动代码前都应先读本文件；
> 与规范冲突的改动，需要在提交说明里写明原因。
> 目标：让系统在功能持续增加的情况下，**每次改动只影响它该影响的地方**，且问题在启动阶段就暴露。

---

## 0. 一句话原则

**改动前先量化影响面，改动后必须证明影响面之外没被碰到。**

历史上绝大多数"改 A 坏 B"都来自三类失误，规范围绕它们展开：

| 失误类型 | 典型事故 | 防线 |
|---|---|---|
| 凭记忆改代码 / 漏改使用点 | 2026-12-24 标签 500：`tags.py` 用 `view_user` 却没 import | 启动自检 `app/selfcheck.py` + 改动前全局搜索 |
| 改共享结构没查消费方 | 改接口字段名、改 DOM id、改 helper 签名，别处静默失效 | 影响面清单（§2）+ 回归矩阵（§5） |
| 在生产真实数据上试错 | 直接改库、测试数据未清理、删错客户 | 数据纪律（§6）+ 先备份 |

---

## 1. 改动纪律（每次都必须执行）

1. **先读后改**：用 `read` 读完整文件（或相关整段），禁止凭记忆、凭 grep 片段直接改。
2. **先搜后改**：改动任何函数/字段/DOM id/全局函数/CSS class 之前，先全局搜索它的**所有**使用点：
   - 后端：`grep -rn "函数名\|字段名" app/` ；尤其注意 `from app.routes._util import ...`、`services/`、`routes/` 交叉引用。
   - 前端：`grep -n "App\.函数名\|#domId\|className" static/ templates/`；`static/js/app.js` 里 `App.xxx` 由 HTML 的 `onclick` 直接调用，改签名会静默失效。
3. **小步单一目的**：一次改动只解决一件事；不"顺手重构"、不混入格式调整。大任务拆成若干可独立验证的提交。
4. **改完立刻自检**：`tools/check_all.sh`（= `python -m app.selfcheck` + `compileall`）。改前端时不跑，但必须走 §5 的前端回归。
5. **提交即说明**：一个关注点一个 commit；信息写清「改了什么 / 为什么 / 影响面 / 验证方式」。

---

## 2. 影响面清单（改动前口头过一遍，复杂改动写进任务说明）

### 2.1 后端

- [ ] 函数/常量有了**全部**使用点吗？新增 import 是否只加在该加的文件（`selfcheck` 能查漏 import，但查不出"忘改另一个文件"）？
- [ ] 路由返回值字段改名/删除了吗？前端 `app.js` 里所有读该字段的地方一起改（搜索字段名）。
- [ ] 权限：新接口是否走统一入口 `get_current_user` / `require_admin` / `get_owned_customer` / `view_user`？是否按 `owner_user_id` 过滤（销售只看自己；管理员 `?owner=` 只读）？
- [ ] 写操作是否触发**数据口径重算**（`communication_count` / `last_communication_date` / `grade_changes` / 推荐快照）？是否影响 `/api/version` 签名（无感刷新依赖它）？
- [ ] schema 变化是否写成 `CREATE TABLE IF NOT EXISTS` / 幂等 `ALTER TABLE`（`init_db()` 对旧库自动迁移）？是否需要历史回填，且回填 `WHERE` 条件能重复执行不重复写入？
- [ ] 导出的文件名/列结构变了吗？两处同名导出（统计报表 vs 今日联系客户）是否保持一致？

### 2.2 前端

- [ ] `App.*` 全局函数是否被 inline `onclick` 引用？调用点是否同步？
- [ ] DOM id 是否唯一且带视图前缀（`crow-<prefix>-<id>` / `cdetail-<prefix>-<id>` / `cpanel-<prefix>-<id>`）？多标签页共存时会不会撞 id？
- [ ] 是否破坏"无感刷新"：静默刷新路径（`renderXxx(silent)`）里不能出现"加载中"占位、不能重建用户正在编辑的输入框、不能丢滚动位置和展开状态。
- [ ] 新增/修改视图渲染函数是否用了 `enterView(el, silent)` + `el.dataset.rendered='1'`（再次进入自动静默）；需要重建工具栏状态时才用 `renderXxx('force')`。
- [ ] 静态资源版本号 `?v=` 是否 bump（`templates/app.html`、`templates/login.html` 共 4 处）？改完提醒用户 `Ctrl+F5`。
- [ ] 用户输入渲染是否统一走 `esc()`（XSS）？

### 2.3 数据

- [ ] 是否只在生产真实数据上读、不写？破坏性操作前是否已备份（`data/backups/` 或服务器 `backups/`）？
- [ ] 测试数据是否带可识别前缀（`冒烟测试` / `测试`），并在测试结束后删除、重算统计？

---

## 3. 启动自检（强制门禁）

`app/selfcheck.py` 在应用启动时执行三类检查，**任何一项失败都会拒绝启动**（而不是等到某个请求 500）：

| 检查 | 手段 | 拦截什么 |
|---|---|---|
| `static` | 标准库 `symtable` 作用域分析 | 函数体引用了模块里不存在的全局名（漏 import、拼错、删除后残留调用） |
| `import` | `importlib` 逐个导入 `app` 包模块 | 语法错误、循环依赖 |
| `routes` | 遍历 `app.routes` | endpoint 不可调用、同 `(method, path)` 重复注册 |

使用方式：

```bash
python -m app.selfcheck          # 独立运行，有问题退出码 1
python -m app.selfcheck --quiet  # 只在有问题时输出
tools/check_all.sh               # 自检 + 语法编译（+ RUN_SMOKE=1 时接口冒烟）
```

规则：

1. **不许绕过**：不能为了启动而注释掉自检；报错必须修到根因。
2. 新增全局函数、跨模块引用后，必须跑一次 `python -m app.selfcheck`。
3. 自检本身是代码（`app/selfcheck.py`），修改它同样要走回归。

---

## 4. 代码结构与命名

```
app/
  main.py        # 应用入口：中间件、路由注册、startup（自检→init_db）
  config.py      # 路径/常量
  database.py    # 连接、init_db、日志
  deps.py        # 依赖注入（get_current_user / require_admin / owner_scope_sql）
  selfcheck.py   # 启动自检
  routes/        # 只做 HTTP：参数解析、权限、序列化。一个业务域一个文件
  services/      # 业务逻辑：SQL 查询、Excel 生成/解析、推荐计算、备份
  schema.sql     # 全量 DDL（必须幂等）
templates/       # Jinja2 模板
static/          # 原生 JS/CSS（无构建、无第三方库）
tools/           # 运维/数据脚本（可重复执行）
tests/           # smoke.py（接口回归）、ui_test.py（Playwright）
docs/            # 说明文档（本文件、数据口径、需求分析）
```

- 分层边界：`routes/` 不写复杂 SQL 与 Excel 逻辑；`services/` 不处理 HTTP 语义。
- 权限统一入口：查询用 `view_user()`（管理员可 `owner=` 只读查看他人），写操作用 `get_owned_customer()` + `readonly_guard`；不要自创过滤条件。
- SQL 全部参数化；跨表统计口径集中在 `services/` 或单个路由函数内，不散落。
- 不新增全局可变状态；不引入第三方前端库；不引入需要构建步骤的前端框架。
- 命名：表 `snake_case` 复数、接口 `/api/<资源>`、DOM id 用短横线、CSS class 用语义名。

---

## 5. 回归矩阵（改了什么 → 至少测什么）

| 改动类型 | 最小必测集 |
|---|---|
| 任意后端 Python | `python -m app.selfcheck` + 启动服务 + `RUN_SMOKE=1 python tests/smoke.py` |
| 权限/数据范围 | 冒烟全部 + `tests/smoke.py` 的"只读数据范围 / 销售隔离"段（他人客户 404、管理员接口 403、只读写 403） |
| 客户/沟通 CRUD | 冒烟 + 前台手动：新增→保存→展开面板→沟通轮次+1→统计与左下角更新（≤2s） |
| 待办 | 冒烟 + 前台：新建/关联客户/筛选(日周月全部)/搜索/多选批量/导出/客户名跳详情 |
| 报表/推荐/导出 | 冒烟 + 前台：报表环状图百分比与升降、推荐名单冻结、两处"今日联系客户"导出一致、文件名流水号 |
| 导入 | 冒烟 + 用 `tests/` 下样例走一次"预览→列映射→导入→批次记录"，确认跳过行数有明确提示 |
| 前端 JS/CSS | `tests/ui_test.py`（或手测）：登录→5 个视图无 console 错误→静默刷新无闪烁/无收起→弹窗保存 |
| 无感刷新相关 | 前台：12s 内外部改动自动更新；正在输入时不打断；滚动位置与展开状态保持 |
| schema/数据迁移 | 自检 + 启动（旧库自动迁移）+ 冒烟 + 启动日志确认无异常 |

> 冒烟测试可对**任意环境**执行：`CRM_BASE=http://127.0.0.1:8010 python tests/smoke.py`（先经 SSH 隧道映射端口）。
> 冒烟会在 `finally` 清理自己创建的客户/待办/标签；本机运行还会自动调用
> `tools/purge_test_data.py` 物理清除（客户删除是软删除，避免测试数据残留污染统计）。
> 跑完核对一下总数没变：活跃客户、沟通总数应与测试前一致。

---

## 6. 数据纪律

1. **生产库只读优先**：排查问题先用只读 SQL；任何写操作前，先 `cp data/crm.db data/backups/crm_yyyyMMdd_HHmm.db`（服务器 `/opt/crm_app/backups/`）。
2. 测试客户/沟通/待办/标签必须用可识别名称（含「冒烟测试」「测试」），且自动清理；清理后重算受影响客户的 `communication_count`、`last_communication_date`。
3. 不手工删真实客户；需要删除走应用接口（软删除）。
4. 批量数据修复写成 `tools/` 下脚本，要求：**幂等**、可 dry-run、输出影响行数、执行前备份。
5. 推荐规则、导出流水号（`export_counters`）、推荐快照（`recommend_snapshots`）属于运行态数据，测试后要恢复/清空。

---

## 7. 发布流程（本地 → 生产）

```bash
# 1) 本地自检
cd crm_app
tools/check_all.sh                 # 静态 + 编译
pkill -f run.py; nohup python3 run.py > /tmp/crm_server.log 2>&1 &   # 重启本地
RUN_SMOKE=1 tools/check_all.sh     # 接口冒烟（需服务在跑）

# 2) 版本号 + 提交
#    templates/app.html / login.html 中 ?v=2026MMDDHH 一起 bump
git add -A && git commit -m "feat: ..." && git push origin main

# 3) 部署（服务器）
ssh -i ~/.ssh/crm_deploy -p 17048 root@cheap-host1.cheapyun.com \
  "mkdir -p /opt/crm_app/backups && cp /opt/crm_app/data/crm.db /opt/crm_app/backups/crm_before_$(date +%Y%m%d_%H%M).db"
rsync -az --delete --exclude __pycache__ --exclude .git \
  -e "ssh -i ~/.ssh/crm_deploy -p 17048" app/ root@cheap-host1.cheapyun.com:/opt/crm_app/app/
# static/ templates/ tools/ docs/ 同理
ssh ... "systemctl restart crm-web && sleep 2 && systemctl is-active crm-web"

# 4) 生产验证
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8010/login   # 200
ssh ... "journalctl -u crm-web -n 30 --no-pager"                     # 见「启动自检通过」
```

**发布验收（缺一不可）**：服务 active；`/login` 200；启动日志出现「启动自检通过」；核心页面（工作台/客户/推荐/待办/报表）无报错；静态资源 `?v=` 与本地一致。

---

## 8. AI 协作规则（给接手代码的 AI）

1. 每次任务开始：读 `AGENTS.md` + 本文件；先 `git log --oneline -10` 了解最近改动。
2. 动手前先输出**影响面清单**（§2）；跨文件改动必须列出每个被改文件及其原因。
3. 严禁"凭印象"改：改任何一个共享函数/DOM id/接口字段前，必须先 grep 全部引用点。
4. 严禁顺手重构：发现无关旧问题，记录在回复里，另开任务修。
5. 无法验证的改动，不得声称"已完成"；必须报告：改了什么、跑了什么测试、结果、未覆盖的风险。
6. 前端改动后必须确认：无 console 报错、静默刷新不破坏、版本号已 bump。
7. 每次交付前跑 §7 的验收清单；生产操作前先备份，操作后回报验证输出。

---

## 9. Definition of Done

- [ ] `tools/check_all.sh` 通过（后端改动含 `RUN_SMOKE=1` 冒烟）
- [ ] 影响面清单逐项确认，回归矩阵对应项已测
- [ ] 无新增 console 错误 / 无 500；权限与数据范围符合"销售只看自己、管理员可只读切换"
- [ ] 静态资源版本 bump；测试数据已清理；生产已备份
- [ ] commit 信息与文档同步更新（README / docs/）
- [ ] 交付说明写清：改了什么、验证结果、已知限制、需要用户操作（如 `Ctrl+F5`）

---

## 10. 变更记录

| 日期 | 内容 |
|---|---|
| 2026-12-28 | 修复侧栏「每日推荐」徽标：改由 `loadRecBadge()` 独立刷新（初始化/切换视图/刷新/30s 轮询），不再只依赖工作台；推荐名单读取时按当前规则复核 `_prune()`，客户资料被改到不符合条件（分级/电话/状态等）的即时移出显示，当天联系过的客户保留（快照行保留，不补位）。文档同步 |
| 2026-12-24 | 建立本规范；新增启动自检 `app/selfcheck.py`、`tools/check_all.sh`、重构 `tests/smoke.py` |
| 2026-12-24 | 新增 **[交接文档 HANDOVER.md](HANDOVER.md)**（系统运转/数据/上线/踩坑）；新增 `scripts/deploy.sh` 一键部署；更新服务器状态文档 |
| 2026-12-25 | 待办新增 `todo_title` 待办标题（客户名称下方小字条、弹窗填写、导出列「待办标题」）；待办列表排序改为纯 `due_date ASC`（到期的在上、时间长的在下） |
| 2026-12-25 | 按需求变更**取消订单跟进模块**：其历史数据用 `tools/merge_orders_into_todos.py` 幂等合并进「待办」后删表；代码/接口/前端入口全部回退到 2026-12-24 版本（待办功能保持不变） |
| 2026-12-24 | 推荐规则改为**按账号独立**（`app_settings` key `recommend.rules.user.<uid>`，未自定义回退 `recommend.rules`）；新增 `DELETE /api/settings/recommend` 恢复默认；快照按 `user_id` 隔离。待办增加**到期提醒**（`due_state`/`due_days`/`due_count`/`overdue_count`，侧栏红点=今天+已到期，表格逾期红字）。冒烟补两项回归 |
