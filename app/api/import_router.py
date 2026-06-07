from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile

from app.core.deps import get_import_service
from app.schemas.import_schema import ImportResponse, ImportTaskAcceptedResponse, ImportTaskStatusResponse
from app.services.import_service import ImportService


router = APIRouter(prefix="/api/import", tags=["import"])


@router.post("/upload", response_model=ImportTaskAcceptedResponse, status_code=202)
async def upload_pdf(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    service: ImportService = Depends(get_import_service),
) -> ImportTaskAcceptedResponse:
    task = service.create_import_task(file)
    background_tasks.add_task(service.run_import_task, task.task_id)
    return task


@router.get("/status/{task_id}", response_model=ImportTaskStatusResponse)
def get_upload_status(
    task_id: str,
    service: ImportService = Depends(get_import_service),
) -> ImportTaskStatusResponse:
    return service.get_task_status(task_id)


@router.post("/upload-sync", response_model=ImportResponse)
async def upload_pdf_sync(
    file: UploadFile = File(...),
    service: ImportService = Depends(get_import_service),
) -> ImportResponse:
    return service.import_pdf(file)
