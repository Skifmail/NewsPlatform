"""Celery-задачи синхронизации комментариев MAX и автоматических ответов ИИ."""

from loguru import logger

from app.infrastructure.database import async_session_factory
from app.services.max_comments_service import MaxCommentsService
from app.tasks.async_runner import run_async
from app.tasks.celery_app import celery_app


@celery_app.task(name="app.tasks.max_comment_tasks.auto_reply_comment")  # type: ignore[untyped-decorator]
def auto_reply_max_comment_task(comment_id: int, force: bool = False) -> None:
    """Генерирует и отправляет автоматический ИИ-ответ на комментарий в очереди ai."""

    async def work() -> None:
        async with async_session_factory() as session:
            service = MaxCommentsService(session)
            try:
                await service.run_auto_reply_for_comment(
                    comment_id, force_even_if_disabled=force
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "Сбой задачи автоответа на комментарий MAX",
                    comment_id=comment_id,
                    error=str(exc),
                )

    run_async(work())


@celery_app.task(name="app.tasks.max_comment_tasks.sync_recent")  # type: ignore[untyped-decorator]
def sync_recent_max_comments_task() -> None:
    """Фоновая сверка комментариев последних постов MAX (резерв к webhook)."""

    async def work() -> None:
        async with async_session_factory() as session:
            service = MaxCommentsService(session)
            try:
                await service.sync_recent_comments(
                    post_limit=15, trigger_auto_for_fresh=True
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Периодическая сверка комментариев MAX завершилась ошибкой",
                    error=str(exc),
                )

    run_async(work())
