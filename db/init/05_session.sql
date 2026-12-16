-- 一个账号同时只能在一个地方登录：每次登录生成新的 session_id 存在这里，并写进 token。
-- 请求带来的 token 里的 session_id 和这里不一样 → 说明别处又登录了 → 这个 token 作废（被踢下线）。
--
-- 新建数据库时自动执行；已有数据库时手动执行一次（可重复执行）：
--   docker compose exec db psql -U hr_admin -d hr -f /docker-entrypoint-initdb.d/05_session.sql
ALTER TABLE app.users ADD COLUMN IF NOT EXISTS session_id TEXT;
