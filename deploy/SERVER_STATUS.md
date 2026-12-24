# 服务器部署状态（2026-12-24 更新）

- 主机：`cheap-host1.cheapyun.com`（NAT VPS，VM510114280）
- SSH：公网 `17048` → 内网 `22`（root）；**只授权**本机 `~/.ssh/crm_deploy`，短时间多次连接会被限流（重试 10–15s）
- 内网 IP：`10.0.8.62`（eth1）、`192.168.2.110`（eth0）
- 应用目录：`/opt/crm_app`
- 运行方式：systemd 服务 `crm-web`，`uvicorn app.main:app --host 0.0.0.0 --port 8010 --workers 1`
- Python：复用 `/opt/bj261211-web/.venv`（Python 3.11.18，已装 FastAPI 等；**该服务器无外网 pip**，不要新建 venv 装包）
- 数据：`/opt/crm_app/data/crm.db` + `data/uploads/`（附件）；当前 DB 约 5 MB
- 备份：
  - `scripts/backup.sh` + systemd `crm-backup.timer`，每日 02:00，产物 `backups/crm_backup_*.tar.gz`（保留 14 份）
  - 管理员中心可手动备份/下载/删除（同目录）
  - 部署前快照由 `scripts/deploy.sh` 生成：`backups/crm_YYYY-MM-DD_HHMM.db`
- 现有 `bj261211` 应用(:8000) 与 Nginx(:80) **未改动**
- 公网访问：cheapyun 控制台端口映射 `公网端口 → 10.0.8.62:8010 (tcp)`；具体公网端口以控制台为准；HTTPS/反代未配置
- 部署：本地执行 `scripts/deploy.sh`（备份 + rsync + 重启 + 验证输出）
- 验证：`curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8010/login` = 200；页面 `?v=` 版本号是最新
- 生产账号（密码在管理员中心查看，不记录在此）：`admin`（管理员）、`admin2`（普通·管理员数据副本）、`19153188295`（普通·客户自助注册）、`sales01`/`sales02`（演示）
- 数据量（2026-12-24）：客户 3447（admin 1610 / admin2 1625 / 19153188295 212）、沟通 4839、批次 3、待办 2
