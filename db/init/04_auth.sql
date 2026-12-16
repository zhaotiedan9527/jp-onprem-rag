-- 登录账号 + 应用设置。和人事数据分开放在 app schema：
-- Agent 查人事数据用的只读账号 rag_reader 看不到这里的密码哈希。
--
-- 新建数据库时自动执行；已有数据库时手动执行一次（可重复执行）：
--   docker compose exec db psql -U hr_admin -d hr -f /docker-entrypoint-initdb.d/04_auth.sql
-- 账号用命令创建（密码只存哈希）：
--   uv run python -m api.users add admin --role admin        ← 运行时输入密码
--   uv run python -m api.users demo                          ← 5 个演示员工账号

CREATE TABLE IF NOT EXISTS app.users (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      TEXT        NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_.-]{3,32}$'),
    password_hash TEXT        NOT NULL,                     -- scrypt$N$r$p$salt$hash（明文不保存）
    role          TEXT        NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    employee_no   TEXT,                                     -- 对应的员工（public.employees.employee_no）；admin 为空
    display_name  TEXT        NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at TIMESTAMPTZ
);

-- 网页上改的设置（例如回答模型用 Ollama 还是哪个 Pod）。API Key 之类的机密不放这里
CREATE TABLE IF NOT EXISTS app.settings (
    key        TEXT PRIMARY KEY,
    value      JSONB       NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by TEXT
);

GRANT SELECT, INSERT, UPDATE, DELETE ON app.users, app.settings TO app_rw;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA app TO app_rw;
