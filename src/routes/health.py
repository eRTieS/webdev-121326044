from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from src.services.factories import get_health_service
from src.services.health import HealthService

router = APIRouter(tags=["health"])


@router.get("/health")
def health(service: HealthService = Depends(get_health_service)):
    if service.database_is_up():
        return {"status": "ok", "db": "ok"}
    return JSONResponse({"status": "error", "db": "down"}, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
