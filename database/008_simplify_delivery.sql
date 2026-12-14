-- 旧版数据库升级。调用方指定目标模式并在同一事务内执行。
ALTER TABLE users ADD COLUMN initial_password_times TIMESTAMPTZ[] NOT NULL DEFAULT '{}';

-- 保留近一小时的初始密码申请时间，继续执行原有重发限制。
UPDATE users u SET initial_password_times = ARRAY(
    SELECT created_at FROM email_tasks
    WHERE event_key LIKE 'initial-password:' || u.id::text || ':%'
      AND created_at > clock_timestamp() - INTERVAL '1 hour'
    ORDER BY created_at
);

DROP TABLE email_tasks;
DROP INDEX IF EXISTS idx_files_cleanup;
ALTER TABLE files DROP COLUMN cleanup_after, DROP COLUMN cleanup_attempts, DROP COLUMN last_cleanup_error;
CREATE INDEX idx_files_created ON files (created_at, id);
