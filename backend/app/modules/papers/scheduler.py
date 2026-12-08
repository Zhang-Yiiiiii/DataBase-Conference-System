import asyncio
import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from threading import Event

from fastapi import FastAPI

from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.notifications.task_open import TaskOpenService
from app.modules.reviews.publication import ReviewPublicationService
from app.modules.decisions.service import DecisionService

logger = logging.getLogger(__name__)


def poll_deadlines(service: PaperLifecycleService, stop: Event, interval: float = 30,
                   task_open: TaskOpenService | None = None, reviews: ReviewPublicationService | None = None,
                   decisions: DecisionService | None = None) -> None:
    """每interval秒检查正文截止、任务开放和初审发布，stop由应用关闭时设置。

    失败后下一轮重试，不把连接信息写入日志；已完成的判定不会重复处理。
    """
    while not stop.wait(interval):
        try:
            service.check_due()
        except Exception as error:
            logger.error('论文截止检查失败，将在下一轮重试：%s', type(error).__name__)
        if task_open is not None:
            try:
                task_open.check_due()
            except Exception as error:
                logger.error('任务开放通知检查失败，将在下一轮重试：%s', type(error).__name__)
        if reviews is not None:
            try:
                reviews.check_due()
            except Exception as error:
                logger.error('初审发布检查失败，将在下一轮重试：%s', type(error).__name__)
        if decisions is not None:
            try:
                decisions.check_due()
            except Exception as error:
                logger.error('结果发布检查失败，将在下一轮重试：%s', type(error).__name__)


@asynccontextmanager
async def paper_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """随应用启动后台检查线程，关闭时等待当前检查结束。"""
    stop = Event()
    task = asyncio.create_task(asyncio.to_thread(poll_deadlines, app.state.paper_lifecycle_service, stop, 30,
                                                app.state.task_open_service, app.state.review_publication_service, app.state.decision_service))
    try:
        yield
    finally:
        stop.set()
        await task
