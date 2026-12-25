"""Task CRUD and atomic idempotent bulk-create endpoints."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.api.deps import get_task_service
from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.models import (
    DataEnvelope,
    ListEnvelope,
    PaginationMeta,
    Task,
    TaskBulkCreateRequest,
    TaskCreate,
    TaskPatch,
    TaskStatus,
)
from app.services.task_service import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=ListEnvelope[Task])
async def list_tasks(
    exact_date: date | None = Query(default=None, alias="date"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    task_status: TaskStatus | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=160),
    overdue: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> ListEnvelope[Task]:
    tasks, total = await service.list_tasks(
        user,
        exact_date=exact_date,
        start_date=start_date,
        end_date=end_date,
        status=task_status,
        category=category,
        q=q,
        overdue=overdue,
        limit=limit,
        offset=offset,
    )
    return ListEnvelope(data=tasks, meta=PaginationMeta(limit=limit, offset=offset, total=total))


@router.post("", response_model=DataEnvelope[Task], status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    user: AuthenticatedUser = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> DataEnvelope[Task]:
    task = await service.create_task(user, payload)
    return DataEnvelope(data=task)


@router.post("/bulk", response_model=DataEnvelope[list[Task]], status_code=status.HTTP_201_CREATED)
async def create_tasks_bulk(
    payload: TaskBulkCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: AuthenticatedUser = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> DataEnvelope[list[Task]]:
    tasks = await service.create_tasks_bulk(user, idempotency_key, payload)
    return DataEnvelope(data=tasks)


@router.get("/{task_id}", response_model=DataEnvelope[Task])
async def get_task(
    task_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> DataEnvelope[Task]:
    task = await service.get_task(user, task_id)
    return DataEnvelope(data=task)


@router.patch("/{task_id}", response_model=DataEnvelope[Task])
async def update_task(
    task_id: UUID,
    payload: TaskPatch,
    user: AuthenticatedUser = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> DataEnvelope[Task]:
    task = await service.update_task(user, task_id, payload)
    return DataEnvelope(data=task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> Response:
    await service.delete_task(user, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
