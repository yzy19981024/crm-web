# AGENTS.md — 接手本仓库必须先读

详细规范见 **[docs/ENGINEERING.md](docs/ENGINEERING.md)**；系统全貌/部署/踩坑见 **[docs/HANDOVER.md](docs/HANDOVER.md)**。本文件只列最容易被忽略的硬性要求。

## 开工前

1. 读 `docs/ENGINEERING.md`；`git log --oneline -10` 看最近改动。
2. 列出本次改动的**影响面清单**（后端使用点、前端 `App.*`/DOM id/接口字段、数据口径、权限 scope）。
3. 先读文件再改；禁止凭记忆改共享函数、接口字段、DOM id、CSS class。

## 改代码时

- 后端：任何新增引用都要有 import；跨模块改动（`routes/` ↔ `services/`）两边同时确认。
- 权限：读用 `view_user()`（管理员 `?owner=` 只读）、写用 `get_owned_customer()`；不要自造过滤条件。
- 前端：不改输入框 `name`；DOM id 带视图前缀；静默刷新路径不能出现"加载中"、不能收起展开面板。
- 静态资源 `?v=2026MMDDHH` 必须 bump（`templates/app.html`、`templates/login.html` 共 4 处）。

## 改完必须

```bash
python -m app.selfcheck        # 启动自检（未定义全局名 / 导入 / 路由）
tools/check_all.sh             # 自检 + 编译
RUN_SMOKE=1 tools/check_all.sh # 接口冒烟（先重启本地服务）
```

后端改动没跑冒烟、前端改动没确认无 console 错误，**不得声称完成**。

## 数据纪律

- 生产库只读优先；写前先备份 `data/backups/` 或服务器 `/opt/crm_app/backups/`。
- 测试数据用「冒烟测试/测试」前缀，`finally` 清理并重算 `communication_count` / `last_communication_date`。
- 批量修复写成 `tools/` 幂等脚本，输出影响行数。

## 交付

一口气说清：改了什么、影响面、跑了什么测试与结果、已知限制、需要用户做什么（如 `Ctrl+F5`）。
