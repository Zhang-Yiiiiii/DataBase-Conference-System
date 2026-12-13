"""提供论文投稿的到期状态推进。"""

import asyncio
import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from threading import Event

from fastapi import FastAPI

from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.notifications.task_open import TaskOpenService
from app.modules.reviews.initial_publication import ReviewPublicationService
from app.modules.decisions.service import DecisionService

logger = logging.getLogger(__name__)


def poll_deadlines(service: PaperLifecycleService, stop: Event, interval: float = 30,
                   task_open: TaskOpenService | None = None, reviews: ReviewPublicationService | None = None,
                   decisions: DecisionService | None = None) -> None:
    """定期推进到期投稿判定、审稿开放和意见发布。

    interval 指定检查间隔，单位为秒。应用关闭时通过 stop 停止检查。

    Args:
        service: 路由使用的业务服务。
        stop: 应用关闭时用于停止后台轮询的信号。
        interval: 相邻两次定期检查的等待秒数。
        task_open: 为已开放任务生成通知的业务服务。
        reviews: 论文当前可见的评审意见或管理员评审依据。
        decisions: 处理论文录用决定发布的业务服务。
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
    """随应用启动后台检查线程，关闭时等待当前检查结束。

    Args:
        app: 负责启动和停止后台任务的 FastAPI 应用。

    Returns:
        用于管理到期任务轮询启动与停止的异步上下文。
    """
    stop = Event()
    task = asyncio.create_task(asyncio.to_thread(poll_deadlines, app.state.paper_lifecycle_service, stop, 30,
                                                app.state.task_open_service, app.state.review_publication_service, app.state.decision_service))
    try:
        yield
    finally:
        stop.set()
        await task
