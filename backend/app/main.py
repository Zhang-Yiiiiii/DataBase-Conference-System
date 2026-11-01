from app.modules.reviewers.expert_profiles import router as expert_profiles_router
from app.modules.conferences.overview import OverviewService, router as overview_router
from app.modules.notifications.management import MailManagementRepository, MailManagementService
from app.modules.notifications.management_routes import router as mail_management_router
from app.modules.conferences.platform import PlatformService, PlatformRepository
from app.modules.conferences.platform_routes import router as platform_router
from app.modules.auth.recovery import RecoveryService, RecoveryRepository
from app.modules.auth.recovery_routes import router as recovery_router
from app.modules.portal.content_repository import ContentRepository
from app.modules.portal.content_service import ContentService
from app.modules.portal.content_routes import router as content_router
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
import secrets

from app.core.config import Settings
from app.core.database import Database
from app.modules.health.routes import router
from app.modules.health.service import HealthService
from app.core.errors import BusinessError, handle_business_error, handle_validation_error
from app.modules.auth.passwords import PasswordService
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService
from app.modules.auth.limits import LoginLimiter, RegistrationLimiter
from app.modules.notifications.repository import EmailTaskRepository
from app.modules.notifications.service import NotificationService
from app.modules.auth.routes import router as auth_router
from app.modules.users.repository import UserRepository
from app.modules.users.service import ProfileService
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.service import ConferenceService
from app.modules.users.routes import router as users_router
from app.modules.conferences.routes import router as conferences_router
from app.modules.portal.repository import PortalRepository
from app.modules.portal.service import PortalService
from app.modules.portal.routes import router as portal_router
from app.modules.files.repository import FileRepository
from app.modules.files.service import FileService
from app.modules.files.storage import LocalFileStorage
from app.modules.files.routes import router as files_router
from app.modules.papers.repository import PaperRepository
from app.modules.papers.service import PaperService
from app.modules.papers.routes import router as papers_router
from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.papers.scheduler import paper_lifespan
from app.modules.reviewers.repository import ReviewerRepository
from app.modules.reviewers.service import ReviewerService
from app.modules.reviewers.routes import router as reviewers_router
from app.modules.reviewers.profile_routes import router as reviewer_profiles_router
from app.modules.reviewers.import_service import ExpertImportService
from app.modules.reviewers.import_routes import router as expert_import_router
from app.modules.assignments.repository import AssignmentRepository
from app.modules.assignments.service import AssignmentService
from app.modules.assignments.routes import router as assignments_router
from app.modules.reviews.repository import ReviewTaskRepository
from app.modules.reviews.service import ReviewTaskService
from app.modules.reviews.routes import router as reviews_router
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_service import InitialReviewService
from app.modules.reviews.initial_routes import router as initial_reviews_router
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_service import DiscussionService
from app.modules.reviews.publication import ReviewPublicationRepository, ReviewPublicationService
from app.modules.reviews.discussion_routes import router as discussions_router
from app.modules.reviews.deadline_repository import PaperDeadlineRepository
from app.modules.reviews.deadline_service import PaperDeadlineService
from app.modules.reviews.deadline_routes import router as paper_deadlines_router
from app.modules.reviews.reassessment import ReassessmentRepository,ReassessmentService
from app.modules.reviews.reassessment_routes import router as reassessment_router
from app.modules.decisions.repository import DecisionRepository
from app.modules.decisions.service import DecisionService
from app.modules.decisions.routes import router as decisions_router
from app.modules.finals.repository import FinalRepository
from app.modules.finals.service import FinalService
from app.modules.finals.routes import router as finals_router
from app.modules.registrations.repository import RegistrationRepository
from app.modules.registrations.service import RegistrationService
from app.modules.registrations.routes import router as registrations_router
from app.modules.schedule.repository import ScheduleRepository
from app.modules.schedule.service import ScheduleService
from app.modules.schedule.routes import router as schedule_router
from app.modules.program.repository import ProgramRepository
from app.modules.program.service import ProgramService
from app.modules.program.routes import router as program_router
from app.modules.notifications.inbox import InboxRepository, InboxService
from app.modules.notifications.task_open import TaskOpenRepository, TaskOpenService
from app.modules.notifications.routes import router as notifications_router

def create_app(settings: Settings | None = None) -> FastAPI:
    """创建应用，组装业务服务并注册路由。

    settings：应用配置；未传入时读取本地默认配置和环境变量。
    返回配置完成的 FastAPI 应用。
    """
    app = FastAPI(title="学术会议系统", version="0.1.0", lifespan=paper_lifespan)
    settings = settings or Settings.load()
    database = Database(settings)
    # 将共用的配置和服务对象放入 app.state，供路由依赖函数取用
    app.state.settings = settings
    app.state.health_service = HealthService(database)
    app.state.auth_service = AuthService(database, AuthRepository(), PasswordService(),
                                         settings.csrf_secret or secrets.token_urlsafe(32),
                                         NotificationService(EmailTaskRepository(), settings.mail_key_file))
    app.state.recovery_service = RecoveryService(app.state.auth_service, RecoveryRepository(), settings.public_url)
    app.state.login_limiter = LoginLimiter()
    app.state.registration_limiter = RegistrationLimiter()
    app.state.platform_service = PlatformService(database, PlatformRepository())
    app.state.conference_service = ConferenceService(database, ConferenceRepository(), UserRepository())
    app.state.reviewer_service = ReviewerService(database, ReviewerRepository(), app.state.conference_service, app.state.auth_service)
    app.state.file_service = FileService(database, FileRepository(), LocalFileStorage(settings.file_storage_root), app.state.conference_service)
    app.state.profile_service = ProfileService(database, UserRepository(), app.state.file_service)
    app.state.paper_service = PaperService(database, PaperRepository(), ConferenceRepository(), UserRepository(), app.state.file_service)
    app.state.paper_lifecycle_service = PaperLifecycleService(app.state.paper_service)
    app.state.assignment_service = AssignmentService(database, AssignmentRepository(), app.state.conference_service, app.state.paper_lifecycle_service)
    app.state.review_task_service = ReviewTaskService(database, ReviewTaskRepository(), app.state.file_service)
    app.state.initial_review_service = InitialReviewService(database, InitialReviewRepository())
    app.state.review_publication_service = ReviewPublicationService(database, ReviewPublicationRepository(), DiscussionRepository(), app.state.auth_service.notifications)
    app.state.discussion_service = DiscussionService(database, DiscussionRepository(), app.state.review_publication_service)
    app.state.paper_deadline_service = PaperDeadlineService(database,PaperDeadlineRepository())
    app.state.reassessment_service = ReassessmentService(database,ReassessmentRepository())
    app.state.decision_service = DecisionService(database,DecisionRepository(),app.state.auth_service.notifications)
    app.state.final_service = FinalService(database, FinalRepository(), app.state.file_service, app.state.auth_service.notifications)
    app.state.registration_service = RegistrationService(database, RegistrationRepository())
    app.state.schedule_service = ScheduleService(database, ScheduleRepository())
    app.state.overview_service = OverviewService(app.state.schedule_service, app.state.paper_lifecycle_service)
    app.state.mail_management_service = MailManagementService(app.state.schedule_service, MailManagementRepository(), EmailTaskRepository())
    app.state.program_service = ProgramService(database, ProgramRepository(), app.state.schedule_service, app.state.file_service, app.state.auth_service)
    app.state.content_service = ContentService(app.state.program_service, ContentRepository())
    app.state.expert_import_service = ExpertImportService(app.state.reviewer_service, app.state.program_service)
    app.state.inbox_service = InboxService(database, InboxRepository())
    app.state.task_open_service = TaskOpenService(database, TaskOpenRepository(), app.state.auth_service.notifications)
    app.state.portal_service = PortalService(database, PortalRepository(), app.state.conference_service, app.state.file_service)
    
    app.add_exception_handler(BusinessError, handle_business_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)

    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(recovery_router)
    app.include_router(users_router)
    app.include_router(conferences_router)
    app.include_router(platform_router)
    app.include_router(overview_router)
    app.include_router(portal_router)
    app.include_router(content_router)
    app.include_router(files_router)
    app.include_router(papers_router)
    app.include_router(reviewers_router)
    app.include_router(reviewer_profiles_router)
    app.include_router(expert_import_router)
    app.include_router(assignments_router)
    app.include_router(reviews_router)
    app.include_router(initial_reviews_router)
    app.include_router(discussions_router)
    app.include_router(paper_deadlines_router)
    app.include_router(reassessment_router)
    app.include_router(decisions_router)
    app.include_router(finals_router)
    app.include_router(registrations_router)
    app.include_router(schedule_router)
    app.include_router(program_router)
    app.include_router(expert_profiles_router)
    app.include_router(notifications_router)
    app.include_router(mail_management_router)
    return app


app = create_app()
