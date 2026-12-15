-- 应用自己的数据：聊天历史 + 评测记录。和人事数据（public schema）分开放在 app schema。
--
-- 权限设计：
--   rag_reader（Agent 查人事数据用）：只读 public，看不到 app
--   app_rw   （保存历史/评测用）    ：只能读写 app，碰不到人事数据
-- 这样即使某一边出问题，也不会波及另一边。
--
-- 新建数据库时会自动执行（docker-entrypoint-initdb.d）。
-- 已经有数据库（不想 down -v 清空）时，手动执行一次即可，可以重复执行：
--   docker compose exec db psql -U hr_admin -d hr -f /docker-entrypoint-initdb.d/03_app.sql

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_rw') THEN
    CREATE ROLE app_rw LOGIN PASSWORD 'dev_app_pw';   -- 仅开发用
  END IF;
END $$;

CREATE SCHEMA IF NOT EXISTS app;
GRANT CONNECT ON DATABASE hr TO app_rw;
GRANT USAGE ON SCHEMA app TO app_rw;

-- 聊天历史：一问一答一行
CREATE TABLE IF NOT EXISTS app.chat_history (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_no     TEXT        NOT NULL,                 -- 登录员工的社员番号；未登录 = 'guest'
    mode        TEXT        NOT NULL CHECK (mode IN ('ask', 'agent')),   -- ask=规则问答 / agent=规则+本人数据
    question    TEXT        NOT NULL,
    answer      TEXT        NOT NULL DEFAULT '',
    citations   JSONB       NOT NULL DEFAULT '[]',   -- 引用的条文（标题、页码、片段）
    tools       JSONB       NOT NULL DEFAULT '[]',   -- Agent 调用的工具
    settings    JSONB       NOT NULL DEFAULT '{}',   -- 文档、K、rerank、预取模式、模型名
    seconds     NUMERIC(7,2),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_history_user_time ON app.chat_history (user_no, created_at DESC);

-- 评测：每次运行一行
CREATE TABLE IF NOT EXISTS app.eval_runs (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        TEXT        NOT NULL CHECK (kind IN ('rag', 'agent')),
    dataset     TEXT        NOT NULL,                 -- 评测集文件名，如 golden_agent.jsonl
    params      JSONB       NOT NULL DEFAULT '{}',   -- 模型、裁判、预取、K、rerank、题数…
    status      TEXT        NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'done', 'failed', 'cancelled')),
    total       INT         NOT NULL DEFAULT 0,       -- 要跑的题数（matrix = 题数 × 模式数）
    done_count  INT         NOT NULL DEFAULT 0,
    metrics     JSONB       NOT NULL DEFAULT '{}',   -- 汇总数字（列表页显示用）
    summary_md  TEXT,                                 -- 汇总表（Markdown）
    error       TEXT,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);

-- 评测：每题结果。删除评测时一起删除（ON DELETE CASCADE）
CREATE TABLE IF NOT EXISTS app.eval_results (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      BIGINT      NOT NULL REFERENCES app.eval_runs(id) ON DELETE CASCADE,
    mode        TEXT,                                 -- Agent 的预取模式（RAG 评测为空）
    qid         INT         NOT NULL,
    type        TEXT,
    question    TEXT        NOT NULL,
    gold        TEXT,
    answer      TEXT,
    checks      JSONB       NOT NULL DEFAULT '{}',   -- 检索命中 / 工具 / 依据 / 语言等自动检查
    score       INT CHECK (score IN (0, 1, 2)),
    reason      TEXT,
    seconds     NUMERIC(7,2)
);
CREATE INDEX IF NOT EXISTS eval_results_run ON app.eval_results (run_id, id);

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO app_rw;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA app TO app_rw;
