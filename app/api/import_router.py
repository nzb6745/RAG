from fastapi import APIRouter, Depends, File, UploadFile

from app.core.deps import get_import_service
from app.schemas.import_schema import ImportResponse
from app.services.import_service import ImportService


router = APIRouter(prefix="/api/import", tags=["import"])


@router.post("/upload", response_model=ImportResponse)
async def upload_pdf(
    file: UploadFile = File(...),
    service: ImportService = Depends(get_import_service),
) -> ImportResponse:
    return service.import_pdf(file)
