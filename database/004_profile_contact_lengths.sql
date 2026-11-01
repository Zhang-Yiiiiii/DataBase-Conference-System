-- 已有数据库升级：在应用 schema 的 search_path 下执行。
ALTER TABLE users
    ALTER COLUMN address TYPE VARCHAR(500 CHAR),
    ALTER COLUMN homepage TYPE VARCHAR(2048 CHAR);
