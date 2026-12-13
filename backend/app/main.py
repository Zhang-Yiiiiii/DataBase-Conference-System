"""组装会议系统的服务、路由和应用生命周期。"""

import secrets

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

# 核心配置、数据库与统一异常处理
from app.core.config import Settings
from app.core.database import Database
from app.core.errors import BusinessError, handle_business_error, handle_validation_error

# 健康检查
from app.modules.health.routes import router
from app.modules.health.service import HealthService

# 认证、限流与密码找回
from app.modules.auth.limits import LoginLimiter, RegistrationLimiter
from app.modules.auth.passwords import PasswordService
from app.modules.auth.recovery import RecoveryRepository, RecoveryService
from app.modules.auth.recovery_routes import router as recovery_router
from app.modules.auth.repository import AuthRepository
from app.modules.auth.routes import router as auth_router
from app.modules.auth.service import AuthService

# 用户资料与文件存储
from app.modules.users.repository import UserRepository
from app.modules.users.routes import router as users_router
from app.modules.users.service import ProfileService
from app.modules.files.repository import FileRepository
from app.modules.files.routes import router as files_router
from app.modules.files.service import FileService
from app.modules.files.storage import LocalFileStorage

# 会议、平台管理、概览、日程、议程与门户内容
from app.modules.conferences.overview import OverviewService, router as overview_router
from app.modules.conferences.platform import PlatformRepository, PlatformService
from app.modules.conferences.platform_routes import router as platform_router
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.routes import router as conferences_router
from app.modules.conferences.service import ConferenceService
from app.modules.schedule.repository import ScheduleRepository
from app.modules.schedule.routes import router as schedule_router
from app.modules.schedule.service import ScheduleService
from app.modules.program.repository import ProgramRepository
from app.modules.program.routes import router as program_router
from app.modules.program.service import ProgramService
from app.modules.portal.content_repository import ContentRepository
from app.modules.portal.content_routes import router as content_router
from app.modules.portal.content_service import ContentService
from app.modules.portal.repository import PortalRepository
from app.modules.portal.routes import router as portal_router
from app.modules.portal.service import PortalService

# 论文投稿、审稿人与分配
from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.papers.repository import PaperRepository
from app.modules.papers.routes import router as papers_router
from app.modules.papers.scheduler import paper_lifespan
from app.modules.papers.service import PaperService
from app.modules.reviewers.expert_profiles import router as expert_profiles_router
from app.modules.reviewers.import_routes import router as expert_import_router
from app.modules.reviewers.import_service import ExpertImportService
from app.modules.reviewers.profile_routes import router as reviewer_profiles_router
from app.modules.reviewers.repository import ReviewerRepository
from app.modules.reviewers.routes import router as reviewers_router
from app.modules.reviewers.service import ReviewerService
from app.modules.assignments.repository import AssignmentRepository
from app.modules.assignments.routes import router as assignments_router
from app.modules.assignments.service import AssignmentService

# 评审、讨论、复评、录用、定稿与参会报名
from app.modules.reviews.deadline_repository import PaperDeadlineRepository
from app.modules.reviews.deadline_routes import router as paper_deadlines_router
from app.modules.reviews.deadline_service import PaperDeadlineService
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_routes import router as discussions_router
from app.modules.reviews.discussion_service import DiscussionService
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_routes import router as initial_reviews_router
from app.modules.reviews.initial_service import InitialReviewService
from app.modules.reviews.initial_publication import (
    ReviewPublicationRepository,
    ReviewPublicationService,
)
from app.modules.reviews.reassessment import ReassessmentRepository, ReassessmentService
from app.modules.reviews.reassessment_routes import router as reassessment_router
from app.modules.reviews.task_repository import ReviewTaskRepository
from app.modules.reviews.task_routes import router as reviews_router
from app.modules.reviews.task_service import ReviewTaskService
from app.modules.decisions.repository import DecisionRepository
from app.modules.decisions.routes import router as decisions_router
from app.modules.decisions.service import DecisionService
from app.modules.finals.repository import FinalRepository
from app.modules.finals.routes import router as finals_router
from app.modules.finals.service import FinalService
from app.modules.registrations.repository import RegistrationRepository
from app.modules.registrations.routes import router as registrations_router
from app.modules.registrations.service import RegistrationService

# 站内消息与邮件通知
from app.modules.notifications.inbox import InboxRepository, InboxService
from app.modules.notifications.mail_management import (
    MailManagementRepository,
    MailManagementService,
)
from app.modules.notifications.mail_management_routes import router as mail_management_router
from app.modules.notifications.mail_repository import EmailTaskRepository
from app.modules.notifications.inbox_routes import router as notifications_router
from app.modules.notifications.mail_service import NotificationService
from app.modules.notifications.task_open import TaskOpenRepository, TaskOpenService


def create_app(settings: Settings | None = None) -> FastAPI:
    """创建应用，组装业务服务并注册路由。

    返回配置完成的 FastAPI 应用。

    Args:
        settings: 实例使用的配置，传入后应用按其设置初始化。

    Returns:
        本次应用启动与服务组装操作取得的 FastAPI 结果。
    """
    app = FastAPI(title="学术会议系统", version="0.1.0", lifespan=paper_lifespan)
    settings = settings or Settings.load()
    database = Database(settings)

    # 基础配置、健康检查与认证限流（存入 app.state 供路由依赖函数取用）
    app.state.settings = settings
    app.state.health_service = HealthService(database)
    app.state.auth_service = AuthService(
        database,
        AuthRepository(),
        PasswordService(),
        settings.csrf_secret or secrets.token_urlsafe(32),
        NotificationService(EmailTaskRepository(), settings.mail_key_file),
    )
    app.state.recovery_service = RecoveryService(
        app.state.auth_service,
        RecoveryRepository(),
        settings.public_url,
    )
    app.state.login_limiter = LoginLimiter()
    app.state.registration_limiter = RegistrationLimiter()

    # 平台管理、会议、审稿人、文件与个人资料
    app.state.platform_service = PlatformService(database, PlatformRepository())
    app.state.conference_service = ConferenceService(
        database, ConferenceRepository(), UserRepository()
    )
    app.state.reviewer_service = ReviewerService(
        database,
        ReviewerRepository(),
        app.state.conference_service,
        app.state.auth_service,
    )
    app.state.file_service = FileService(
        database,
        FileRepository(),
        LocalFileStorage(settings.file_storage_root),
        app.state.conference_service,
    )
    app.state.profile_service = ProfileService(
        database, UserRepository(), app.state.file_service
    )

    # 论文投稿、生命周期与审稿分配
    app.state.paper_service = PaperService(
        database,
        PaperRepository(),
        ConferenceRepository(),
        UserRepository(),
        app.state.file_service,
    )
    app.state.paper_lifecycle_service = PaperLifecycleService(app.state.paper_service)
    app.state.assignment_service = AssignmentService(
        database,
        AssignmentRepository(),
        app.state.conference_service,
        app.state.paper_lifecycle_service,
    )

    # 评审任务、初审、公开讨论、特批期限、复评、录用与定稿
    app.state.review_task_service = ReviewTaskService(
        database, ReviewTaskRepository(), app.state.file_service
    )
    app.state.initial_review_service = InitialReviewService(
        database, InitialReviewRepository()
    )
    app.state.review_publication_service = ReviewPublicationService(
        database,
        ReviewPublicationRepository(),
        DiscussionRepository(),
        app.state.auth_service.notifications,
    )
    app.state.discussion_service = DiscussionService(
        database, DiscussionRepository(), app.state.review_publication_service
    )
    app.state.paper_deadline_service = PaperDeadlineService(
        database, PaperDeadlineRepository()
    )
    app.state.reassessment_service = ReassessmentService(
        database, ReassessmentRepository()
    )
    app.state.decision_service = DecisionService(
        database, DecisionRepository(), app.state.auth_service.notifications
    )
    app.state.final_service = FinalService(
        database,
        FinalRepository(),
        app.state.file_service,
        app.state.auth_service.notifications,
    )

    # 报名、日程、概览、邮件管理、议程与专家导入
    app.state.registration_service = RegistrationService(
        database, RegistrationRepository()
    )
    app.state.schedule_service = ScheduleService(database, ScheduleRepository())
    app.state.overview_service = OverviewService(
        app.state.schedule_service, app.state.paper_lifecycle_service
    )
    app.state.mail_management_service = MailManagementService(
        app.state.schedule_service,
        MailManagementRepository(),
        EmailTaskRepository(),
    )
    app.state.program_service = ProgramService(
        database,
        ProgramRepository(),
        app.state.schedule_service,
        app.state.file_service,
        app.state.auth_service,
    )
    app.state.content_service = ContentService(
        app.state.program_service, ContentRepository()
    )
    app.state.expert_import_service = ExpertImportService(
        app.state.reviewer_service, app.state.program_service
    )

    # 站内通知、任务开放提醒与会议公开门户
    app.state.inbox_service = InboxService(database, InboxRepository())
    app.state.task_open_service = TaskOpenService(
        database, TaskOpenRepository(), app.state.auth_service.notifications
    )
    app.state.portal_service = PortalService(
        database,
        PortalRepository(),
        app.state.conference_service,
        app.state.file_service,
    )

    # 注册业务异常与参数校验异常处理器
    app.add_exception_handler(BusinessError, handle_business_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)

    # 健康检查、认证与用户路由
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(recovery_router)
    app.include_router(users_router)

    # 会议、平台、概览、门户与文件路由
    app.include_router(conferences_router)
    app.include_router(platform_router)
    app.include_router(overview_router)
    app.include_router(portal_router)
    app.include_router(content_router)
    app.include_router(files_router)

    # 论文、审稿人与分配路由
    app.include_router(papers_router)
    app.include_router(reviewers_router)
    app.include_router(reviewer_profiles_router)
    app.include_router(expert_import_router)
    app.include_router(assignments_router)

    # 评审、讨论、复评、录用与定稿路由
    app.include_router(reviews_router)
    app.include_router(initial_reviews_router)
    app.include_router(discussions_router)
    app.include_router(paper_deadlines_router)
    app.include_router(reassessment_router)
    app.include_router(decisions_router)
    app.include_router(finals_router)

    # 报名、日程、议程、专家主页与通知路由
    app.include_router(registrations_router)
    app.include_router(schedule_router)
    app.include_router(program_router)
    app.include_router(expert_profiles_router)
    app.include_router(notifications_router)
    app.include_router(mail_management_router)

    return app


app = create_app()
