# 生产部署指南（客户电联辅助系统）

技术栈：Python 3.10+ / FastAPI / SQLite / Uvicorn。SQLite 为单文件数据库，**建议单实例单 worker 运行**，并定期备份 `data/`。下面给出两种方式：Docker（推荐）与 手动 systemd + Nginx。

---

## 方式一：Docker Compose（推荐）

1. 服务器安装 Docker 与 Docker Compose。
2. 上传本项目到服务器目录（如 `/opt/crm_app`）。
3. 首次如需示例数据：把源 Excel 放进 `./imports/`，在 `docker-compose.yml` 取消 `SEED_XLSX` 注释并指向它。
4. 启动：

```bash
cd /opt/crm_app
docker compose up -d --build
docker compose logs -f
```

- 访问：`http://服务器IP:8000`
- 数据持久化在宿主机 `./data/crm.db` 与 `./data/uploads/`（附件）。
- 备份：`cp data/crm.db backups/crm_$(date +%F).db`，附件目录一并备份。

---

## 方式二：手动部署（systemd + Nginx）

```bash
# 1) 系统依赖
sudo apt update && sudo apt install -y python3 python3-venv nginx

# 2) 代码与虚拟环境
sudo mkdir -p /opt/crm_app && sudo chown $USER /opt/crm_app
# 上传代码到 /opt/crm_app 后：
cd /opt/crm_app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3) 初始化（可选：python seed.py /path/客户数据.xlsx）
python -c "from app.database import init_db; init_db()"

# 4) 前台试跑
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

### systemd 服务

`/etc/systemd/system/crm.service`：

```ini
[Unit]
Description=CRM Call Assistant
After=network.target

[Service]
User=www-data
WorkingDirectory=/opt/crm_app
Environment=TZ=Asia/Shanghai
ExecStart=/opt/crm_app/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now crm
sudo systemctl status crm
```

### Nginx 反向代理 + HTTPS

参考 `deploy/nginx.conf`（把域名替换成你的）。启用：

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/crm.conf
sudo ln -s /etc/nginx/sites-available/crm.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
# 证书：sudo certbot --nginx -d your.domain.com
```

要点：
- `client_max_body_size 30m;`（导入 Excel/附件上限）
- 反代到 `127.0.0.1:8000`
- HTTPS 由 Certbot/云厂商证书提供

---

## 上线检查清单

- [ ] 首次登录后**立即修改 admin 密码**（管理员中心 → 重置密码）
- [ ] 按需创建真实销售账号（注册默认销售，或管理员中心新增）
- [ ] 确认 `data/` 目录权限与备份策略（建议每日 cron）
- [ ] Nginx `client_max_body_size` ≥ 30m
- [ ] 防火墙仅开放 80/443（8000 不对公网）
- [ ] 定期备份 `data/crm.db` 与 `data/uploads/`

## 备份 cron 示例

```bash
# 每天 2:00 备份数据库与附件
0 2 * * * cd /opt/crm_app && mkdir -p backups && tar czf backups/crm_$(date +\%F).tgz data/crm.db data/uploads
```

---

## 每日自动备份

服务器已配置 **systemd timer**（比 cron 更可靠）：每天 02:00 执行 `scripts/backup.sh`，对 SQLite 做一致性快照并打包附件，保留最近 14 份，存于 `/opt/crm_app/backups/`。

- 安装：
  ```bash
  sudo cp deploy/crm-backup.service deploy/crm-backup.timer /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now crm-backup.timer
  sudo systemctl start crm-backup.service   # 立即跑一次
  ```
- 查看：`systemctl list-timers crm-backup.timer`、`ls -lh /opt/crm_app/backups/`
- 也可在网页「管理员 → 数据备份」里**一键备份 / 下载到本地 / 删除**。
- 若服务器有 cron，也可用：`0 2 * * * /opt/crm_app/scripts/backup.sh >> /opt/crm_app/backups/backup.log 2>&1`
