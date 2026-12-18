# 服务器部署状态（2026-12-18）

- 主机：`cheap-host1.cheapyun.com`（NAT VPS，VM510114280）
- SSH：公网 `17048` → 内网 `22`（root）
- 内网 IP：`10.0.8.62`（eth1）、`192.168.2.110`（eth0）
- 应用目录：`/opt/crm_app`
- 运行方式：systemd 服务 `crm-web`，`uvicorn app.main:app --host 0.0.0.0 --port 8010 --workers 1`
- Python：复用 `/opt/bj261211-web/.venv`（Python 3.11.18，已装 FastAPI 等；该服务器无外网 pip）
- 数据：`/opt/crm_app/data/crm.db` + `data/uploads/`（附件）
- 现有 `bj261211` 应用(:8000) 与 Nginx(:80) **未改动**
- 公网访问：需在 cheapyun 控制台新增端口映射 `公网端口 → 10.0.8.62:8010 (tcp)`
- 管理员：`admin`（初始密码已轮换，登录后请立即修改）
