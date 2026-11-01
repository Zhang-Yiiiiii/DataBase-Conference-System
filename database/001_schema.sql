-- 会议系统初始表结构；openGauss 7.0.0，A 兼容模式。
-- 在空的目标 schema 中执行；由调用方设置 search_path 并控制事务。
-- updated_at 由业务更新语句显式维护；跨表业务校验由服务事务完成。
SET TIME ZONE 'UTC';

-- 用户与个人资料
CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    email VARCHAR(254) NOT NULL CHECK (email IS NULL OR (char_length(trim(email)) IS NOT NULL AND char_length(trim(email)) > 0)),
    password_hash VARCHAR(255) NOT NULL CHECK (password_hash IS NULL OR (char_length(trim(password_hash)) IS NOT NULL AND char_length(trim(password_hash)) > 0)),
    must_change_password BOOLEAN NOT NULL DEFAULT TRUE,
    email_verified_at TIMESTAMP(6) WITH TIME ZONE,
    initial_password_expires_at TIMESTAMP(6) WITH TIME ZONE,
    name VARCHAR(100 CHAR) CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    gender VARCHAR(32) CHECK (gender IN ('male', 'female', 'other', 'undisclosed')),
    education VARCHAR(100 CHAR) CHECK (education IS NULL OR (char_length(trim(education)) IS NOT NULL AND char_length(trim(education)) > 0)),
    professional_title VARCHAR(100 CHAR) CHECK (professional_title IS NULL OR (char_length(trim(professional_title)) IS NOT NULL AND char_length(trim(professional_title)) > 0)),
    phone VARCHAR(32 CHAR) CHECK (phone IS NULL OR (char_length(trim(phone)) IS NOT NULL AND char_length(trim(phone)) > 0)),
    institution VARCHAR(200 CHAR) CHECK (institution IS NULL OR (char_length(trim(institution)) IS NOT NULL AND char_length(trim(institution)) > 0)),
    department VARCHAR(200 CHAR) CHECK (department IS NULL OR (char_length(trim(department)) IS NOT NULL AND char_length(trim(department)) > 0)),
    postal_code VARCHAR(20 CHAR) CHECK (postal_code IS NULL OR (char_length(trim(postal_code)) IS NOT NULL AND char_length(trim(postal_code)) > 0)),
    address VARCHAR(500 CHAR) CHECK (address IS NULL OR (char_length(trim(address)) IS NOT NULL AND char_length(trim(address)) > 0)),
    homepage VARCHAR(2048 CHAR) CHECK (homepage IS NULL OR (char_length(trim(homepage)) IS NOT NULL AND char_length(trim(homepage)) > 0)),
    biography TEXT CHECK (biography IS NULL OR (char_length(trim(biography)) IS NOT NULL AND char_length(trim(biography)) > 0)),
    photo_file_id BIGINT,
    is_platform_admin BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (email),
    CHECK (email = lower(trim(email)))
);
COMMENT ON TABLE users IS '用户与个人资料';

-- 文件元数据
CREATE TABLE files (
    id BIGSERIAL PRIMARY KEY,
    original_name VARCHAR(255) NOT NULL CHECK (original_name IS NULL OR (char_length(trim(original_name)) IS NOT NULL AND char_length(trim(original_name)) > 0)),
    storage_key VARCHAR(255) NOT NULL CHECK (storage_key IS NULL OR (char_length(trim(storage_key)) IS NOT NULL AND char_length(trim(storage_key)) > 0)),
    file_type VARCHAR(32) NOT NULL CHECK (file_type IN ('pdf', 'doc', 'docx', 'jpg', 'jpeg', 'png', 'zip', 'ppt', 'pptx')),
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    uploaded_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cleanup_after TIMESTAMP(6) WITH TIME ZONE,
    cleanup_attempts INTEGER NOT NULL DEFAULT 0 CHECK (cleanup_attempts >= 0),
    last_cleanup_error VARCHAR(2000) CHECK (last_cleanup_error IS NULL OR (char_length(trim(last_cleanup_error)) IS NOT NULL AND char_length(trim(last_cleanup_error)) > 0)),
    UNIQUE (storage_key)
);
COMMENT ON TABLE files IS '文件元数据';

-- 会议与时间线
CREATE TABLE conferences (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(200 CHAR) NOT NULL CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    introduction TEXT CHECK (introduction IS NULL OR (char_length(trim(introduction)) IS NOT NULL AND char_length(trim(introduction)) > 0)),
    call_for_papers TEXT CHECK (call_for_papers IS NULL OR (char_length(trim(call_for_papers)) IS NOT NULL AND char_length(trim(call_for_papers)) > 0)),
    writing_requirements TEXT CHECK (writing_requirements IS NULL OR (char_length(trim(writing_requirements)) IS NOT NULL AND char_length(trim(writing_requirements)) > 0)),
    venue VARCHAR(500) CHECK (venue IS NULL OR (char_length(trim(venue)) IS NOT NULL AND char_length(trim(venue)) > 0)),
    accommodation_info TEXT CHECK (accommodation_info IS NULL OR (char_length(trim(accommodation_info)) IS NOT NULL AND char_length(trim(accommodation_info)) > 0)),
    transport_info TEXT CHECK (transport_info IS NULL OR (char_length(trim(transport_info)) IS NOT NULL AND char_length(trim(transport_info)) > 0)),
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai' CHECK (timezone IS NULL OR (char_length(trim(timezone)) IS NOT NULL AND char_length(trim(timezone)) > 0)),
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    published_at TIMESTAMP(6) WITH TIME ZONE,
    target_review_count INTEGER NOT NULL DEFAULT 3 CHECK (target_review_count >= 1),
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    submission_opens_at TIMESTAMP(6) WITH TIME ZONE,
    abstract_due_at TIMESTAMP(6) WITH TIME ZONE,
    paper_due_at TIMESTAMP(6) WITH TIME ZONE,
    review_starts_at TIMESTAMP(6) WITH TIME ZONE,
    initial_review_due_at TIMESTAMP(6) WITH TIME ZONE,
    rebuttal_starts_at TIMESTAMP(6) WITH TIME ZONE,
    rebuttal_due_at TIMESTAMP(6) WITH TIME ZONE,
    reassessment_due_at TIMESTAMP(6) WITH TIME ZONE,
    decision_publish_at TIMESTAMP(6) WITH TIME ZONE,
    final_due_at TIMESTAMP(6) WITH TIME ZONE,
    registration_opens_at TIMESTAMP(6) WITH TIME ZONE,
    registration_due_at TIMESTAMP(6) WITH TIME ZONE,
    starts_at TIMESTAMP(6) WITH TIME ZONE,
    ends_at TIMESTAMP(6) WITH TIME ZONE,
    CHECK (submission_opens_at < abstract_due_at AND abstract_due_at < paper_due_at AND paper_due_at < review_starts_at),
    CHECK (review_starts_at < initial_review_due_at AND initial_review_due_at <= rebuttal_starts_at AND rebuttal_starts_at < rebuttal_due_at),
    CHECK (rebuttal_due_at < reassessment_due_at AND reassessment_due_at <= decision_publish_at AND decision_publish_at < final_due_at),
    CHECK (registration_opens_at < registration_due_at AND starts_at < ends_at),
    CHECK (NOT is_published OR (published_at IS NOT NULL AND submission_opens_at IS NOT NULL AND abstract_due_at IS NOT NULL AND paper_due_at IS NOT NULL AND review_starts_at IS NOT NULL AND initial_review_due_at IS NOT NULL AND rebuttal_starts_at IS NOT NULL AND rebuttal_due_at IS NOT NULL AND reassessment_due_at IS NOT NULL AND decision_publish_at IS NOT NULL AND final_due_at IS NOT NULL AND registration_opens_at IS NOT NULL AND registration_due_at IS NOT NULL AND starts_at IS NOT NULL AND ends_at IS NOT NULL))
);
COMMENT ON TABLE conferences IS '会议与时间线';

-- 会议管理员
CREATE TABLE conference_admins (
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    joined_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (conference_id, user_id)
);
COMMENT ON TABLE conference_admins IS '会议管理员';

-- 会议审稿人
CREATE TABLE conference_reviewers (
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    review_capacity INTEGER NOT NULL DEFAULT 0 CHECK (review_capacity >= 0),
    joined_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (conference_id, user_id)
);
COMMENT ON TABLE conference_reviewers IS '会议审稿人';

-- 报告嘉宾
CREATE TABLE conference_guests (
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    joined_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (conference_id, user_id)
);
COMMENT ON TABLE conference_guests IS '报告嘉宾';

-- 论文
CREATE TABLE papers (
    id BIGSERIAL PRIMARY KEY,
    paper_number VARCHAR(32) NOT NULL CHECK (paper_number IS NULL OR (char_length(trim(paper_number)) IS NOT NULL AND char_length(trim(paper_number)) > 0)),
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    submitter_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    title_zh VARCHAR(500 CHAR) NOT NULL CHECK (title_zh IS NULL OR (char_length(trim(title_zh)) IS NOT NULL AND char_length(trim(title_zh)) > 0)),
    title_en VARCHAR(500 CHAR) NOT NULL CHECK (title_en IS NULL OR (char_length(trim(title_en)) IS NOT NULL AND char_length(trim(title_en)) > 0)),
    abstract_zh TEXT NOT NULL CHECK (abstract_zh IS NULL OR (char_length(trim(abstract_zh)) IS NOT NULL AND char_length(trim(abstract_zh)) > 0)),
    abstract_en TEXT NOT NULL CHECK (abstract_en IS NULL OR (char_length(trim(abstract_en)) IS NOT NULL AND char_length(trim(abstract_en)) > 0)),
    paper_type VARCHAR(32) NOT NULL CHECK (paper_type IN ('research', 'review', 'application')),
    body_file_id BIGINT REFERENCES files(id) ON DELETE RESTRICT,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    eligibility VARCHAR(32) NOT NULL DEFAULT 'pending' CHECK (eligibility IN ('pending', 'eligible', 'ineligible')),
    eligibility_checked_at TIMESTAMP(6) WITH TIME ZONE,
    deleted_at TIMESTAMP(6) WITH TIME ZONE,
    withdrawn_at TIMESTAMP(6) WITH TIME ZONE,
    withdrawal_reason VARCHAR(2000) CHECK (withdrawal_reason IS NULL OR (char_length(trim(withdrawal_reason)) IS NOT NULL AND char_length(trim(withdrawal_reason)) > 0)),
    exited_at TIMESTAMP(6) WITH TIME ZONE,
    exit_reason VARCHAR(2000) CHECK (exit_reason IS NULL OR (char_length(trim(exit_reason)) IS NOT NULL AND char_length(trim(exit_reason)) > 0)),
    exited_by BIGINT REFERENCES users(id) ON DELETE RESTRICT,
    special_rebuttal_due_at TIMESTAMP(6) WITH TIME ZONE,
    special_reassessment_due_at TIMESTAMP(6) WITH TIME ZONE,
    special_decision_publish_at TIMESTAMP(6) WITH TIME ZONE,
    special_final_due_at TIMESTAMP(6) WITH TIME ZONE,
    UNIQUE (paper_number),
    UNIQUE (conference_id, id),
    CHECK ((eligibility = 'pending' AND eligibility_checked_at IS NULL) OR (eligibility <> 'pending' AND eligibility_checked_at IS NOT NULL)),
    CHECK (eligibility <> 'eligible' OR body_file_id IS NOT NULL),
    CHECK ((withdrawn_at IS NULL AND withdrawal_reason IS NULL) OR (withdrawn_at IS NOT NULL AND withdrawal_reason IS NOT NULL)),
    CHECK ((exited_at IS NULL AND exit_reason IS NULL AND exited_by IS NULL) OR (exited_at IS NOT NULL AND exit_reason IS NOT NULL AND exited_by IS NOT NULL)),
    CHECK ((CASE WHEN deleted_at IS NULL THEN 0 ELSE 1 END + CASE WHEN withdrawn_at IS NULL THEN 0 ELSE 1 END + CASE WHEN exited_at IS NULL THEN 0 ELSE 1 END) <= 1)
);
COMMENT ON TABLE papers IS '论文';

-- 论文署名作者
CREATE TABLE paper_authors (
    id BIGSERIAL PRIMARY KEY,
    paper_id BIGINT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT,
    user_id BIGINT REFERENCES users(id) ON DELETE RESTRICT,
    name VARCHAR(100 CHAR) NOT NULL CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    pinyin VARCHAR(200 CHAR) NOT NULL CHECK (pinyin IS NULL OR (char_length(trim(pinyin)) IS NOT NULL AND char_length(trim(pinyin)) > 0)),
    email VARCHAR(254 CHAR) NOT NULL CHECK (email IS NULL OR (char_length(trim(email)) IS NOT NULL AND char_length(trim(email)) > 0)),
    author_order INTEGER NOT NULL CHECK (author_order > 0),
    is_co_first BOOLEAN NOT NULL DEFAULT FALSE,
    corresponding_order INTEGER CHECK (corresponding_order > 0),
    UNIQUE (paper_id, id),
    UNIQUE (paper_id, email),
    UNIQUE (paper_id, user_id),
    UNIQUE (paper_id, author_order),
    UNIQUE (paper_id, corresponding_order),
    CHECK (email = lower(trim(email)))
);
COMMENT ON TABLE paper_authors IS '论文署名作者';

-- 署名单位
CREATE TABLE paper_affiliations (
    id BIGSERIAL PRIMARY KEY,
    paper_id BIGINT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT,
    institution VARCHAR(200 CHAR) NOT NULL CHECK (institution IS NULL OR (char_length(trim(institution)) IS NOT NULL AND char_length(trim(institution)) > 0)),
    department VARCHAR(200 CHAR) NOT NULL CHECK (department IS NULL OR (char_length(trim(department)) IS NOT NULL AND char_length(trim(department)) > 0)),
    postal_code VARCHAR(20 CHAR) NOT NULL CHECK (postal_code IS NULL OR (char_length(trim(postal_code)) IS NOT NULL AND char_length(trim(postal_code)) > 0)),
    UNIQUE (paper_id, id)
);
COMMENT ON TABLE paper_affiliations IS '署名单位';

-- 作者与单位关联
CREATE TABLE paper_author_affiliations (
    paper_id BIGINT NOT NULL,
    author_id BIGINT NOT NULL,
    affiliation_id BIGINT NOT NULL,
    PRIMARY KEY (author_id, affiliation_id),
    FOREIGN KEY (paper_id, author_id) REFERENCES paper_authors(paper_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (paper_id, affiliation_id) REFERENCES paper_affiliations(paper_id, id) ON DELETE RESTRICT
);
COMMENT ON TABLE paper_author_affiliations IS '作者与单位关联';

-- 论文关键词
CREATE TABLE paper_keywords (
    paper_id BIGINT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT,
    keyword_zh VARCHAR(100 CHAR) NOT NULL CHECK (keyword_zh IS NULL OR (char_length(trim(keyword_zh)) IS NOT NULL AND char_length(trim(keyword_zh)) > 0)),
    keyword_en VARCHAR(100 CHAR) NOT NULL CHECK (keyword_en IS NULL OR (char_length(trim(keyword_en)) IS NOT NULL AND char_length(trim(keyword_en)) > 0)),
    normalized_en VARCHAR(100 CHAR) NOT NULL CHECK (normalized_en IS NULL OR (char_length(trim(normalized_en)) IS NOT NULL AND char_length(trim(normalized_en)) > 0)),
    CHECK (normalized_en = lower(trim(keyword_en))),
    PRIMARY KEY (paper_id, normalized_en)
);
COMMENT ON TABLE paper_keywords IS '论文关键词';

-- 审稿人关键词
CREATE TABLE reviewer_keywords (
    conference_id BIGINT NOT NULL,
    reviewer_id BIGINT NOT NULL,
    keyword_zh VARCHAR(100) NOT NULL CHECK (keyword_zh IS NULL OR (char_length(trim(keyword_zh)) IS NOT NULL AND char_length(trim(keyword_zh)) > 0)),
    keyword_en VARCHAR(100) NOT NULL CHECK (keyword_en IS NULL OR (char_length(trim(keyword_en)) IS NOT NULL AND char_length(trim(keyword_en)) > 0)),
    normalized_en VARCHAR(100) NOT NULL CHECK (normalized_en IS NULL OR (char_length(trim(normalized_en)) IS NOT NULL AND char_length(trim(normalized_en)) > 0)),
    CHECK (normalized_en = lower(trim(keyword_en))),
    PRIMARY KEY (conference_id, reviewer_id, normalized_en),
    FOREIGN KEY (conference_id, reviewer_id) REFERENCES conference_reviewers(conference_id, user_id) ON DELETE RESTRICT
);
COMMENT ON TABLE reviewer_keywords IS '审稿人关键词';

-- 额外回避
CREATE TABLE paper_reviewer_conflicts (
    paper_id BIGINT NOT NULL,
    conference_id BIGINT NOT NULL,
    reviewer_id BIGINT NOT NULL,
    reason VARCHAR(2000) NOT NULL CHECK (reason IS NULL OR (char_length(trim(reason)) IS NOT NULL AND char_length(trim(reason)) > 0)),
    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (paper_id, reviewer_id),
    FOREIGN KEY (conference_id, paper_id) REFERENCES papers(conference_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (conference_id, reviewer_id) REFERENCES conference_reviewers(conference_id, user_id) ON DELETE RESTRICT
);
COMMENT ON TABLE paper_reviewer_conflicts IS '额外回避';

-- 评审分配方案
CREATE TABLE review_assignment_plans (
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT PRIMARY KEY,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    first_published_at TIMESTAMP(6) WITH TIME ZONE,
    published_by BIGINT REFERENCES users(id) ON DELETE RESTRICT,
    CHECK ((first_published_at IS NULL) = (published_by IS NULL))
);
COMMENT ON TABLE review_assignment_plans IS '评审分配方案';

-- 评审任务
CREATE TABLE review_tasks (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES review_assignment_plans(conference_id) ON DELETE RESTRICT,
    paper_id BIGINT NOT NULL,
    reviewer_id BIGINT NOT NULL,
    anonymous_code VARCHAR(32) NOT NULL CHECK (anonymous_code IS NULL OR (char_length(trim(anonymous_code)) IS NOT NULL AND char_length(trim(anonymous_code)) > 0)),
    assignment_source VARCHAR(32) NOT NULL CHECK (assignment_source IN ('auto', 'manual')),
    assignment_note VARCHAR(2000) CHECK (assignment_note IS NULL OR (char_length(trim(assignment_note)) IS NOT NULL AND char_length(trim(assignment_note)) > 0)),
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at TIMESTAMP(6) WITH TIME ZONE,
    initial_review_due_at TIMESTAMP(6) WITH TIME ZONE,
    UNIQUE (paper_id, reviewer_id),
    UNIQUE (paper_id, anonymous_code),
    FOREIGN KEY (conference_id, paper_id) REFERENCES papers(conference_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (conference_id, reviewer_id) REFERENCES conference_reviewers(conference_id, user_id) ON DELETE RESTRICT,
    CHECK (assignment_source <> 'manual' OR assignment_note IS NOT NULL)
);
COMMENT ON TABLE review_tasks IS '评审任务';

-- 初审记录
CREATE TABLE initial_reviews (
    task_id BIGINT NOT NULL REFERENCES review_tasks(id) ON DELETE RESTRICT PRIMARY KEY,
    topic_conformity SMALLINT CHECK (topic_conformity BETWEEN 1 AND 3),
    topic_coverage SMALLINT CHECK (topic_coverage BETWEEN 1 AND 3),
    innovation SMALLINT CHECK (innovation BETWEEN 1 AND 4),
    integrality SMALLINT CHECK (integrality BETWEEN 1 AND 4),
    literary_presentation SMALLINT CHECK (literary_presentation BETWEEN 1 AND 4),
    technical_depth SMALLINT CHECK (technical_depth BETWEEN 1 AND 4),
    presentation_english SMALLINT CHECK (presentation_english BETWEEN 1 AND 3),
    overall_organization SMALLINT CHECK (overall_organization BETWEEN 1 AND 3),
    recommendation VARCHAR(32) CHECK (recommendation IN ('strong_accept', 'accept', 'weak_accept', 'weak_reject', 'reject', 'strong_reject')),
    comments TEXT CHECK (comments IS NULL OR (char_length(trim(comments)) IS NOT NULL AND char_length(trim(comments)) > 0)),
    reject_quality BOOLEAN NOT NULL DEFAULT FALSE,
    reject_rewrite BOOLEAN NOT NULL DEFAULT FALSE,
    reject_topic BOOLEAN NOT NULL DEFAULT FALSE,
    submitted_at TIMESTAMP(6) WITH TIME ZONE,
    published_at TIMESTAMP(6) WITH TIME ZONE,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (published_at IS NULL OR (submitted_at IS NOT NULL AND published_at >= submitted_at)),
    CHECK (submitted_at IS NULL OR (topic_conformity IS NOT NULL AND topic_coverage IS NOT NULL AND innovation IS NOT NULL AND integrality IS NOT NULL AND literary_presentation IS NOT NULL AND technical_depth IS NOT NULL AND presentation_english IS NOT NULL AND overall_organization IS NOT NULL AND recommendation IS NOT NULL AND comments IS NOT NULL)),
    CHECK (submitted_at IS NULL OR (recommendation IN ('weak_reject','reject','strong_reject') AND (reject_quality OR reject_rewrite OR reject_topic)) OR (recommendation IN ('weak_accept','accept','strong_accept') AND NOT (reject_quality OR reject_rewrite OR reject_topic)))
);
COMMENT ON TABLE initial_reviews IS '初审记录';

-- 讨论回复
CREATE TABLE review_replies (
    id BIGSERIAL PRIMARY KEY,
    task_id BIGINT NOT NULL REFERENCES initial_reviews(task_id) ON DELETE RESTRICT,
    sender_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    content TEXT NOT NULL CHECK (content IS NULL OR (char_length(trim(content)) IS NOT NULL AND char_length(trim(content)) > 0)),
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE review_replies IS '讨论回复';

-- 复评记录
CREATE TABLE review_reassessments (
    task_id BIGINT NOT NULL REFERENCES review_tasks(id) ON DELETE RESTRICT PRIMARY KEY,
    recommendation VARCHAR(32) NOT NULL CHECK (recommendation IN ('strong_accept', 'accept', 'weak_accept', 'weak_reject', 'reject', 'strong_reject')),
    reason TEXT NOT NULL CHECK (reason IS NULL OR (char_length(trim(reason)) IS NOT NULL AND char_length(trim(reason)) > 0)),
    submitted_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE review_reassessments IS '复评记录';

-- 录用决定
CREATE TABLE paper_decisions (
    paper_id BIGINT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT PRIMARY KEY,
    decision VARCHAR(32) NOT NULL CHECK (decision IN ('accept', 'reject')),
    reason TEXT NOT NULL CHECK (reason IS NULL OR (char_length(trim(reason)) IS NOT NULL AND char_length(trim(reason)) > 0)),
    confirmed_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    confirmed_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at TIMESTAMP(6) WITH TIME ZONE,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (published_at IS NULL OR published_at >= confirmed_at)
);
COMMENT ON TABLE paper_decisions IS '录用决定';

-- 定稿
CREATE TABLE final_submissions (
    paper_id BIGINT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT PRIMARY KEY,
    title_zh VARCHAR(500) NOT NULL CHECK (title_zh IS NULL OR (char_length(trim(title_zh)) IS NOT NULL AND char_length(trim(title_zh)) > 0)),
    title_en VARCHAR(500) NOT NULL CHECK (title_en IS NULL OR (char_length(trim(title_en)) IS NOT NULL AND char_length(trim(title_en)) > 0)),
    abstract_zh TEXT NOT NULL CHECK (abstract_zh IS NULL OR (char_length(trim(abstract_zh)) IS NOT NULL AND char_length(trim(abstract_zh)) > 0)),
    abstract_en TEXT NOT NULL CHECK (abstract_en IS NULL OR (char_length(trim(abstract_en)) IS NOT NULL AND char_length(trim(abstract_en)) > 0)),
    body_file_id BIGINT NOT NULL REFERENCES files(id) ON DELETE RESTRICT,
    content_version INTEGER NOT NULL DEFAULT 1 CHECK (content_version >= 1),
    submitted_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    special_revision_due_at TIMESTAMP(6) WITH TIME ZONE
);
COMMENT ON TABLE final_submissions IS '定稿';

-- 定稿检查
CREATE TABLE final_checks (
    id BIGSERIAL PRIMARY KEY,
    paper_id BIGINT NOT NULL REFERENCES final_submissions(paper_id) ON DELETE RESTRICT,
    checked_version INTEGER NOT NULL CHECK (checked_version > 0),
    result VARCHAR(32) NOT NULL CHECK (result IN ('pass', 'return')),
    comment TEXT CHECK (comment IS NULL OR (char_length(trim(comment)) IS NOT NULL AND char_length(trim(comment)) > 0)),
    checked_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    checked_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (result <> 'return' OR comment IS NOT NULL)
);
COMMENT ON TABLE final_checks IS '定稿检查';

-- 原稿附件
CREATE TABLE paper_attachments (
    paper_id BIGINT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT,
    file_id BIGINT NOT NULL REFERENCES files(id) ON DELETE RESTRICT,
    PRIMARY KEY (paper_id, file_id),
    UNIQUE (file_id)
);
COMMENT ON TABLE paper_attachments IS '原稿附件';

-- 定稿附件
CREATE TABLE final_attachments (
    paper_id BIGINT NOT NULL REFERENCES final_submissions(paper_id) ON DELETE RESTRICT,
    file_id BIGINT NOT NULL REFERENCES files(id) ON DELETE RESTRICT,
    PRIMARY KEY (paper_id, file_id),
    UNIQUE (file_id)
);
COMMENT ON TABLE final_attachments IS '定稿附件';

-- 会议专题
CREATE TABLE conference_topics (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    name VARCHAR(200 CHAR) NOT NULL CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    description TEXT CHECK (description IS NULL OR (char_length(trim(description)) IS NOT NULL AND char_length(trim(description)) > 0)),
    planned_talk_count INTEGER NOT NULL DEFAULT 0 CHECK (planned_talk_count >= 0),
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (conference_id, id)
);
COMMENT ON TABLE conference_topics IS '会议专题';

-- 主题报告
CREATE TABLE conference_talks (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    topic_id BIGINT NOT NULL,
    speaker_id BIGINT NOT NULL,
    title VARCHAR(500 CHAR) NOT NULL CHECK (title IS NULL OR (char_length(trim(title)) IS NOT NULL AND char_length(trim(title)) > 0)),
    description TEXT CHECK (description IS NULL OR (char_length(trim(description)) IS NOT NULL AND char_length(trim(description)) > 0)),
    slides_file_id BIGINT REFERENCES files(id) ON DELETE RESTRICT,
    slides_public BOOLEAN NOT NULL DEFAULT FALSE,
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (conference_id, id),
    FOREIGN KEY (conference_id, topic_id) REFERENCES conference_topics(conference_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (conference_id, speaker_id) REFERENCES conference_guests(conference_id, user_id) ON DELETE RESTRICT,
    CHECK (NOT slides_public OR slides_file_id IS NOT NULL)
);
COMMENT ON TABLE conference_talks IS '主题报告';

-- 会议日程
CREATE TABLE schedule_events (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    event_type VARCHAR(32) NOT NULL CHECK (event_type IN ('talk', 'activity')),
    talk_id BIGINT UNIQUE,
    name VARCHAR(200 CHAR) CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    starts_at TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    ends_at TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    location VARCHAR(200 CHAR) NOT NULL CHECK (location IS NULL OR (char_length(trim(location)) IS NOT NULL AND char_length(trim(location)) > 0)),
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (conference_id, talk_id) REFERENCES conference_talks(conference_id, id) ON DELETE RESTRICT,
    CHECK (starts_at < ends_at),
    CHECK ((event_type = 'talk' AND talk_id IS NOT NULL AND name IS NULL) OR (event_type = 'activity' AND talk_id IS NULL AND name IS NOT NULL))
);
COMMENT ON TABLE schedule_events IS '会议日程';

-- 会议公告
CREATE TABLE conference_announcements (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    title VARCHAR(200 CHAR) NOT NULL CHECK (title IS NULL OR (char_length(trim(title)) IS NOT NULL AND char_length(trim(title)) > 0)),
    content TEXT CHECK (content IS NULL OR (char_length(trim(content)) IS NOT NULL AND char_length(trim(content)) > 0)),
    publisher_name VARCHAR(200 CHAR) CHECK (publisher_name IS NULL OR (char_length(trim(publisher_name)) IS NOT NULL AND char_length(trim(publisher_name)) > 0)),
    valid_from TIMESTAMP(6) WITH TIME ZONE,
    valid_until TIMESTAMP(6) WITH TIME ZONE,
    is_urgent BOOLEAN NOT NULL DEFAULT FALSE,
    pdf_file_id BIGINT REFERENCES files(id) ON DELETE RESTRICT,
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    published_at TIMESTAMP(6) WITH TIME ZONE,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (valid_from < valid_until),
    CHECK (NOT is_published OR (published_at IS NOT NULL AND content IS NOT NULL AND publisher_name IS NOT NULL AND valid_from IS NOT NULL AND valid_until IS NOT NULL))
);
COMMENT ON TABLE conference_announcements IS '会议公告';

-- 下载资料
CREATE TABLE conference_resources (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    title VARCHAR(200 CHAR) NOT NULL CHECK (title IS NULL OR (char_length(trim(title)) IS NOT NULL AND char_length(trim(title)) > 0)),
    description TEXT CHECK (description IS NULL OR (char_length(trim(description)) IS NOT NULL AND char_length(trim(description)) > 0)),
    file_id BIGINT REFERENCES files(id) ON DELETE RESTRICT,
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0),
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    published_at TIMESTAMP(6) WITH TIME ZONE,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (NOT is_published OR (file_id IS NOT NULL AND published_at IS NOT NULL))
);
COMMENT ON TABLE conference_resources IS '下载资料';

-- 参会报名
CREATE TABLE conference_registrations (
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    name VARCHAR(100) NOT NULL CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    email VARCHAR(254) NOT NULL CHECK (email IS NULL OR (char_length(trim(email)) IS NOT NULL AND char_length(trim(email)) > 0)),
    phone VARCHAR(32) NOT NULL CHECK (phone IS NULL OR (char_length(trim(phone)) IS NOT NULL AND char_length(trim(phone)) > 0)),
    institution VARCHAR(200) NOT NULL CHECK (institution IS NULL OR (char_length(trim(institution)) IS NOT NULL AND char_length(trim(institution)) > 0)),
    department VARCHAR(200) NOT NULL CHECK (department IS NULL OR (char_length(trim(department)) IS NOT NULL AND char_length(trim(department)) > 0)),
    attendance_start_date DATE NOT NULL,
    attendance_end_date DATE NOT NULL,
    remarks VARCHAR(2000) CHECK (remarks IS NULL OR (char_length(trim(remarks)) IS NOT NULL AND char_length(trim(remarks)) > 0)),
    status VARCHAR(32) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cancelled_at TIMESTAMP(6) WITH TIME ZONE,
    PRIMARY KEY (conference_id, user_id),
    CHECK (attendance_start_date <= attendance_end_date),
    CHECK ((status = 'active' AND cancelled_at IS NULL) OR (status = 'cancelled' AND cancelled_at IS NOT NULL))
);
COMMENT ON TABLE conference_registrations IS '参会报名';

-- 组织单位
CREATE TABLE conference_organizations (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    name VARCHAR(200) NOT NULL CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    organization_type VARCHAR(32) NOT NULL CHECK (organization_type IN ('host', 'co_host')),
    website_url VARCHAR(2048) CHECK (website_url IS NULL OR (char_length(trim(website_url)) IS NOT NULL AND char_length(trim(website_url)) > 0)),
    logo_file_id BIGINT REFERENCES files(id) ON DELETE RESTRICT,
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0)
);
COMMENT ON TABLE conference_organizations IS '组织单位';

-- 会议成员展示
CREATE TABLE conference_members (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    user_id BIGINT REFERENCES users(id) ON DELETE RESTRICT,
    name VARCHAR(100 CHAR) NOT NULL CHECK (name IS NULL OR (char_length(trim(name)) IS NOT NULL AND char_length(trim(name)) > 0)),
    homepage_url VARCHAR(2048 CHAR) CHECK (homepage_url IS NULL OR (char_length(trim(homepage_url)) IS NOT NULL AND char_length(trim(homepage_url)) > 0)),
    biography TEXT CHECK (biography IS NULL OR (char_length(trim(biography)) IS NOT NULL AND char_length(trim(biography)) > 0)),
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0),
    UNIQUE (conference_id, user_id)
);
COMMENT ON TABLE conference_members IS '会议成员展示';

-- 成员职务
CREATE TABLE conference_member_positions (
    member_id BIGINT NOT NULL REFERENCES conference_members(id) ON DELETE CASCADE,
    position_name VARCHAR(100 CHAR) NOT NULL CHECK (position_name IS NULL OR (char_length(trim(position_name)) IS NOT NULL AND char_length(trim(position_name)) > 0)),
    PRIMARY KEY (member_id, position_name),
    CHECK (position_name = trim(position_name))
);
COMMENT ON TABLE conference_member_positions IS '成员职务';

-- 站内消息
CREATE TABLE notifications (
    id BIGSERIAL PRIMARY KEY,
    conference_id BIGINT NOT NULL REFERENCES conferences(id) ON DELETE RESTRICT,
    recipient_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    event_key VARCHAR(200) NOT NULL CHECK (event_key IS NULL OR (char_length(trim(event_key)) IS NOT NULL AND char_length(trim(event_key)) > 0)),
    message_type VARCHAR(32) NOT NULL CHECK (message_type IN ('task_open', 'rebuttal_open', 'decision_published', 'final_returned', 'registration_confirmed', 'admin_reminder')),
    title VARCHAR(200) NOT NULL CHECK (title IS NULL OR (char_length(trim(title)) IS NOT NULL AND char_length(trim(title)) > 0)),
    content TEXT NOT NULL CHECK (content IS NULL OR (char_length(trim(content)) IS NOT NULL AND char_length(trim(content)) > 0)),
    task_id BIGINT REFERENCES review_tasks(id) ON DELETE RESTRICT,
    paper_id BIGINT REFERENCES papers(id) ON DELETE RESTRICT,
    decision_paper_id BIGINT REFERENCES paper_decisions(paper_id) ON DELETE RESTRICT,
    final_check_id BIGINT REFERENCES final_checks(id) ON DELETE RESTRICT,
    registration_user_id BIGINT,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at TIMESTAMP(6) WITH TIME ZONE,
    UNIQUE (recipient_id, event_key),
    FOREIGN KEY (conference_id, registration_user_id) REFERENCES conference_registrations(conference_id, user_id) ON DELETE RESTRICT,
    CHECK (CASE WHEN task_id IS NULL THEN 0 ELSE 1 END + CASE WHEN paper_id IS NULL THEN 0 ELSE 1 END + CASE WHEN decision_paper_id IS NULL THEN 0 ELSE 1 END + CASE WHEN final_check_id IS NULL THEN 0 ELSE 1 END + CASE WHEN registration_user_id IS NULL THEN 0 ELSE 1 END = 1),
    CHECK ((message_type = 'task_open' AND task_id IS NOT NULL) OR (message_type = 'rebuttal_open' AND paper_id IS NOT NULL) OR (message_type = 'decision_published' AND decision_paper_id IS NOT NULL) OR (message_type = 'final_returned' AND final_check_id IS NOT NULL) OR (message_type = 'registration_confirmed' AND registration_user_id IS NOT NULL) OR (message_type = 'admin_reminder' AND paper_id IS NOT NULL)),
    CHECK (registration_user_id IS NULL OR registration_user_id = recipient_id),
    CHECK (read_at IS NULL OR read_at >= created_at)
);
COMMENT ON TABLE notifications IS '站内消息';

-- 邮件投递任务
CREATE TABLE email_tasks (
    id BIGSERIAL PRIMARY KEY,
    event_key VARCHAR(254) NOT NULL CHECK (event_key IS NULL OR (char_length(trim(event_key)) IS NOT NULL AND char_length(trim(event_key)) > 0)),
    notification_id BIGINT REFERENCES notifications(id) ON DELETE RESTRICT,
    recipient_email VARCHAR(254) NOT NULL CHECK (recipient_email IS NULL OR (char_length(trim(recipient_email)) IS NOT NULL AND char_length(trim(recipient_email)) > 0)),
    subject VARCHAR(200) NOT NULL CHECK (subject IS NULL OR (char_length(trim(subject)) IS NOT NULL AND char_length(trim(subject)) > 0)),
    payload_ciphertext BYTEA,
    payload_expires_at TIMESTAMP(6) WITH TIME ZONE,
    status VARCHAR(32) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    next_attempt_at TIMESTAMP(6) WITH TIME ZONE,
    locked_until TIMESTAMP(6) WITH TIME ZONE,
    last_error VARCHAR(2000) CHECK (last_error IS NULL OR (char_length(trim(last_error)) IS NOT NULL AND char_length(trim(last_error)) > 0)),
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMP(6) WITH TIME ZONE,
    UNIQUE (event_key),
    UNIQUE (notification_id),
    CHECK ((status = 'sent') = (sent_at IS NOT NULL)),
    CHECK (status <> 'sending' OR locked_until IS NOT NULL),
    CHECK (status IN ('sent','cancelled') OR payload_ciphertext IS NOT NULL)
);
COMMENT ON TABLE email_tasks IS '邮件投递任务';

-- 登录会话
CREATE TABLE user_sessions (
    token_hash VARCHAR(64) PRIMARY KEY CHECK (char_length(token_hash) = 64),
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP(6) WITH TIME ZONE,
    CHECK (expires_at > created_at)
);
COMMENT ON TABLE user_sessions IS '登录会话';

-- 密码重置令牌
CREATE TABLE password_reset_tokens (
    token_hash VARCHAR(64) PRIMARY KEY CHECK (char_length(token_hash) = 64),
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP(6) WITH TIME ZONE,
    used_at TIMESTAMP(6) WITH TIME ZONE,
    CHECK (expires_at > created_at)
);
COMMENT ON TABLE password_reset_tokens IS '密码重置令牌';

-- 补充用户照片外键，解决用户与文件的创建顺序
ALTER TABLE users ADD CONSTRAINT fk_users_photo FOREIGN KEY (photo_file_id) REFERENCES files(id) ON DELETE RESTRICT;
