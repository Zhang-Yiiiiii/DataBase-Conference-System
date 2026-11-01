-- 已有数据库升级：在应用 schema 的 search_path 下执行。
-- 个人资料长度按字符计数，与接口校验一致；保留已有数据。
ALTER TABLE users
    ALTER COLUMN name TYPE VARCHAR(100 CHAR),
    ALTER COLUMN education TYPE VARCHAR(100 CHAR),
    ALTER COLUMN professional_title TYPE VARCHAR(100 CHAR),
    ALTER COLUMN phone TYPE VARCHAR(32 CHAR),
    ALTER COLUMN institution TYPE VARCHAR(200 CHAR),
    ALTER COLUMN department TYPE VARCHAR(200 CHAR),
    ALTER COLUMN postal_code TYPE VARCHAR(20 CHAR);
