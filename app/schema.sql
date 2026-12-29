-- ============================================================
-- 客户电联辅助系统 数据库结构 v1.0 (SQLite)
-- 主表 customers(customer_id) 1 ── N communications(customer_id)
-- 多用户隔离：customers.owner_user_id = 上传/创建该客户的用户
-- ============================================================
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    password_plain TEXT,
    display_name  TEXT,
    role          TEXT NOT NULL DEFAULT 'sales' CHECK (role IN ('admin','sales')),
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    last_login    TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS import_batches (
    batch_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT NOT NULL,
    file_hash   TEXT,
    import_mode TEXT NOT NULL DEFAULT 'two_sheet',
    uploaded_by INTEGER REFERENCES users(user_id),
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    total_rows  INTEGER NOT NULL DEFAULT 0,
    inserted    INTEGER NOT NULL DEFAULT 0,
    updated     INTEGER NOT NULL DEFAULT 0,
    skipped     INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'success',
    note        TEXT
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id            TEXT PRIMARY KEY,
    customer_name          TEXT NOT NULL,          -- 客户名 = 联系人
    customer_unit          TEXT,                   -- 客户单位（公司/单位）
    data_source            TEXT,                   -- 数据源（原始表格名）
    province               TEXT,
    city                   TEXT,
    address                TEXT,
    contact_name           TEXT,
    phone_raw              TEXT,
    phone_normalized       TEXT,
    customer_source_type   TEXT,
    source_types           TEXT,
    instrument_models      TEXT,
    product_families       TEXT,
    engineer               TEXT,
    merge_basis            TEXT,
    grade                  TEXT NOT NULL DEFAULT 'C' CHECK (grade IN ('A','B','C','D')),
    grade_updated_at       TEXT,
    status                 TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
    owner_user_id          INTEGER REFERENCES users(user_id),
    import_batch_id        INTEGER REFERENCES import_batches(batch_id),
    communication_count    INTEGER NOT NULL DEFAULT 0,
    last_communication_date TEXT,
    note                   TEXT,
    other_info             TEXT,
    created_at             TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at             TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS communications (
    communication_id     TEXT PRIMARY KEY,
    customer_id          TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    communication_date   TEXT,
    date_parse_rule      TEXT,
    round_number         INTEGER NOT NULL DEFAULT 1,
    round_explicit       TEXT,
    content              TEXT,
    contact_result       TEXT,
    grade_after          TEXT CHECK (grade_after IN ('A','B','C','D') OR grade_after IS NULL),
    next_follow_up_date  TEXT,
    original_note_column TEXT,
    source_file          TEXT,
    source_sheet         TEXT,
    source_row_number    INTEGER,
    original_note_full   TEXT,
    created_by           INTEGER REFERENCES users(user_id),
    created_at           TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS source_records (
    source_record_id     TEXT PRIMARY KEY,
    customer_id          TEXT REFERENCES customers(customer_id),
    source_label         TEXT,
    source_file          TEXT,
    source_sheet         TEXT,
    source_row_number    INTEGER,
    original_fields_json TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key   TEXT PRIMARY KEY,
    setting_value TEXT,
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER REFERENCES users(user_id),
    action       TEXT NOT NULL,
    target_table TEXT,
    target_id    TEXT,
    detail       TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS customer_instruments (
    instrument_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id      TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    instrument_model TEXT,
    serial_no        TEXT,
    note             TEXT
);

CREATE TABLE IF NOT EXISTS customer_contacts (
    contact_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    name        TEXT,
    phone       TEXT,
    title       TEXT,
    wechat      TEXT,
    is_primary  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_cust_name    ON customers(customer_name);
CREATE INDEX IF NOT EXISTS idx_cust_unit    ON customers(customer_unit);
CREATE INDEX IF NOT EXISTS idx_data_source  ON customers(data_source);
CREATE INDEX IF NOT EXISTS idx_cust_prov    ON customers(province);
CREATE INDEX IF NOT EXISTS idx_cust_city    ON customers(city);
CREATE INDEX IF NOT EXISTS idx_cust_grade   ON customers(grade);
CREATE INDEX IF NOT EXISTS idx_cust_owner   ON customers(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_cust_lastcom ON customers(last_communication_date);
CREATE INDEX IF NOT EXISTS idx_comm_customer ON communications(customer_id);
CREATE INDEX IF NOT EXISTS idx_comm_date     ON communications(communication_date);

-- 合并宽表视图（“客户主表 + 沟通记录合成一个表”）
CREATE VIEW IF NOT EXISTS v_customer_communication AS
SELECT c.customer_id, c.customer_name, c.province, c.city, c.address,
       c.contact_name, c.phone_raw, c.grade AS customer_grade,
       c.customer_source_type, c.instrument_models, c.owner_user_id,
       m.communication_id, m.communication_date, m.round_number,
       m.content, m.contact_result, m.grade_after, m.next_follow_up_date
FROM customers c LEFT JOIN communications m ON m.customer_id = c.customer_id;

CREATE VIEW IF NOT EXISTS v_customer_overview AS
SELECT c.customer_id, c.customer_name, c.province, c.city, c.address,
       c.contact_name, c.phone_raw, c.phone_normalized, c.grade, c.status,
       c.owner_user_id, c.customer_source_type, c.instrument_models, c.product_families,
       c.communication_count, c.last_communication_date,
       (SELECT m.content FROM communications m WHERE m.customer_id=c.customer_id
          ORDER BY m.communication_date DESC, m.round_number DESC LIMIT 1) AS latest_content
FROM customers c;

-- ---------- 沟通附件 ----------
CREATE TABLE IF NOT EXISTS communication_attachments (
    attachment_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    communication_id TEXT NOT NULL REFERENCES communications(communication_id) ON DELETE CASCADE,
    customer_id     TEXT REFERENCES customers(customer_id) ON DELETE CASCADE,
    filename        TEXT NOT NULL,
    stored_path     TEXT NOT NULL,      -- 相对 data/uploads 的路径
    size            INTEGER NOT NULL DEFAULT 0,
    mime            TEXT,
    uploaded_by     INTEGER REFERENCES users(user_id),
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_att_comm ON communication_attachments(communication_id);

-- ---------- 标签 ----------
CREATE TABLE IF NOT EXISTS tags (
    tag_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS customer_tags (
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    tag_id      INTEGER NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (customer_id, tag_id)
);
CREATE INDEX IF NOT EXISTS idx_ctag_tag ON customer_tags(tag_id);


-- ---------- 每日推荐快照（当日名单固定，不递补） ----------
CREATE TABLE IF NOT EXISTS recommend_snapshots (
    snapshot_date TEXT NOT NULL,
    user_id       INTEGER NOT NULL,
    customer_id   TEXT NOT NULL,
    rank          INTEGER NOT NULL DEFAULT 0,
    rules_hash    TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (snapshot_date, user_id, customer_id)
);
CREATE INDEX IF NOT EXISTS idx_recsnap_user ON recommend_snapshots(snapshot_date, user_id, rank);

-- ---------- 导出流水号（同一天多次导出自动编号） ----------
CREATE TABLE IF NOT EXISTS export_counters (
    key TEXT PRIMARY KEY,
    seq INTEGER NOT NULL DEFAULT 0
);

-- ---------- 待办 ----------
CREATE TABLE IF NOT EXISTS todos (
    todo_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,                     -- 待办事项内容
    customer_id    TEXT REFERENCES customers(customer_id) ON DELETE SET NULL,
    customer_name  TEXT,                              -- 快照（客户被删也保留）
    customer_unit  TEXT,
    customer_phone TEXT,
    todo_title     TEXT,                              -- 待办标题（简短路标，显示在客户名称下方）
    due_date       TEXT NOT NULL,                     -- 待办时间 YYYY-MM-DD
    status         TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','doing','done')),
    priority       INTEGER NOT NULL DEFAULT 0,        -- 0 普通 1 重要 2 紧急
    remark         TEXT,
    owner_user_id  INTEGER NOT NULL REFERENCES users(user_id),
    created_by     INTEGER REFERENCES users(user_id),
    created_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    done_at        TEXT
);
CREATE INDEX IF NOT EXISTS idx_todo_owner   ON todos(owner_user_id, due_date);
CREATE INDEX IF NOT EXISTS idx_todo_status  ON todos(status);
CREATE INDEX IF NOT EXISTS idx_todo_cust    ON todos(customer_id);

-- ---------- 客户分级变更流水（统计报表当日/当月分级变化） ----------
CREATE TABLE IF NOT EXISTS grade_changes (
    change_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL,
    old_grade   TEXT,
    new_grade   TEXT,
    changed_by  INTEGER REFERENCES users(user_id),
    source      TEXT,
    changed_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_gradechg_cust ON grade_changes(customer_id);
CREATE INDEX IF NOT EXISTS idx_gradechg_time ON grade_changes(changed_at);

-- ---------- 销售订单（销售明细按客户→订单→商品三层展示） ----------
CREATE TABLE IF NOT EXISTS sales_orders (
    order_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id  INTEGER NOT NULL REFERENCES users(user_id),
    customer_id    TEXT,
    order_no       TEXT,
    remark         TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_salesord_owner ON sales_orders(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_salesord_cust  ON sales_orders(customer_id);

-- ---------- 销售明细（商品行，挂在订单下） ----------
CREATE TABLE IF NOT EXISTS sales_details (
    sale_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id      INTEGER NOT NULL REFERENCES users(user_id),
    import_batch_id    TEXT,
    order_id           INTEGER,
    province           TEXT,
    customer_id        TEXT,
    customer_name      TEXT,
    status             TEXT NOT NULL DEFAULT '正常',
    instrument_model   TEXT,
    contract_date      TEXT,
    product_no         TEXT,
    product_name       TEXT,
    market_price       REAL,
    quantity           REAL,
    purchase_discount  REAL,
    purchase_price     REAL,
    sale_discount      REAL,
    sale_price         REAL,
    sale_amount        REAL,
    lead_time          TEXT,
    ship_date          TEXT,
    tracking_number    TEXT,
    invoice_apply_date TEXT,
    invoice_date       TEXT,
    receive_date       TEXT,
    receive_amount     REAL,
    profit             REAL,
    commission_payable REAL,
    commission_month   TEXT,
    commission_paid    REAL,
    commission_remaining REAL,
    high_invoice_amount  REAL,
    rebate_payable       REAL,
    rebate_apply_date    TEXT,
    rebate_form          TEXT,
    extra_freight        REAL,
    engineer             TEXT,
    total_commission     REAL,
    remark             TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_sales_owner  ON sales_details(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_sales_cust   ON sales_details(customer_id);
CREATE INDEX IF NOT EXISTS idx_sales_month  ON sales_details(commission_month);
