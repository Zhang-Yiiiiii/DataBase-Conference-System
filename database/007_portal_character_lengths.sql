-- 在应用schema下执行，门户展示字段按字符数限制，保留现有资料。
ALTER TABLE conference_topics ALTER COLUMN name TYPE VARCHAR(200 CHAR);
ALTER TABLE conference_talks ALTER COLUMN title TYPE VARCHAR(500 CHAR);
ALTER TABLE conference_announcements ALTER COLUMN title TYPE VARCHAR(200 CHAR);
ALTER TABLE conference_announcements ALTER COLUMN publisher_name TYPE VARCHAR(200 CHAR);
ALTER TABLE conference_resources ALTER COLUMN title TYPE VARCHAR(200 CHAR);
ALTER TABLE conference_members ALTER COLUMN name TYPE VARCHAR(100 CHAR);
ALTER TABLE conference_members ALTER COLUMN homepage_url TYPE VARCHAR(2048 CHAR);
ALTER TABLE conference_member_positions ALTER COLUMN position_name TYPE VARCHAR(100 CHAR);
ALTER TABLE schedule_events ALTER COLUMN name TYPE VARCHAR(200 CHAR);
ALTER TABLE schedule_events ALTER COLUMN location TYPE VARCHAR(200 CHAR);
