from fastapi import APIRouter, Depends

from app.core.deps import get_query_service
from app.schemas.query_schema import QueryRequest, QueryResponse
from app.services.query_service import QueryService


router = APIRouter(prefix="/api/query", tags=["query"])


@router.post("/ask", response_model=QueryResponse)
def ask_question(
    request: QueryRequest,
    service: QueryService = Depends(get_query_service),
) -> QueryResponse:
    return service.ask(request)
