-- 已有数据库升级：在应用 schema 的 search_path 下执行。
-- 会议名称最多200个字符，与创建请求的长度校验一致，保留已有数据。
ALTER TABLE conferences
    ALTER COLUMN name TYPE VARCHAR(200 CHAR);
