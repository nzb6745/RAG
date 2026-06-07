from functools import lru_cache

from app.services.import_service import ImportService
from app.services.query_service import QueryService


@lru_cache(maxsize=1)
def get_import_service() -> ImportService:
    return ImportService()


@lru_cache(maxsize=1)
def get_query_service() -> QueryService:
    return QueryService()
