-- 虚构公司「さくらテック株式会社」的人事数据（演示用，全部为虚构）
-- 年休的发放规则按 モデル就業規則 第23条

CREATE TABLE employees (
    id              SERIAL PRIMARY KEY,
    employee_no     TEXT UNIQUE NOT NULL,          -- 社員番号
    name            TEXT NOT NULL,
    department      TEXT NOT NULL,
    employment_type TEXT NOT NULL CHECK (employment_type IN ('正社員', 'パートタイム')),
    weekly_days     INT  NOT NULL,                 -- 週所定労働日数
    daily_hours     NUMERIC(3,1) NOT NULL,         -- 1日の所定労働時間（時間単位年休の換算に使う）
    hire_date       DATE NOT NULL
);

-- 年次有給休暇の付与（第23条）：付与日から2年で時効（第23条第7項）
CREATE TABLE leave_grants (
    id          SERIAL PRIMARY KEY,
    employee_id INT  NOT NULL REFERENCES employees(id),
    grant_date  DATE NOT NULL,
    days        NUMERIC(4,1) NOT NULL,
    expires_on  DATE NOT NULL,
    UNIQUE (employee_id, grant_date)
);

-- 年次有給休暇の取得記録：全日=1、半日=0.5、時間単位は 時間数 ÷ 1日の所定労働時間
CREATE TABLE leave_usages (
    id          SERIAL PRIMARY KEY,
    employee_id INT  NOT NULL REFERENCES employees(id),
    used_on     DATE NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('全日', '半日', '時間単位')),
    hours       NUMERIC(3,1),                     -- 時間単位のときだけ
    days        NUMERIC(5,3) NOT NULL,            -- 日数換算
    note        TEXT
);
CREATE INDEX ON leave_usages (employee_id, used_on);

-- 应用程序用的「只读」账号：只能 SELECT，不能改数据（就算大模型被诱导也改不了）
CREATE ROLE rag_reader LOGIN PASSWORD 'dev_reader_pw';
GRANT CONNECT ON DATABASE hr TO rag_reader;
GRANT USAGE ON SCHEMA public TO rag_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO rag_reader;
