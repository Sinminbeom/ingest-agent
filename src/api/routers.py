from fastapi import APIRouter

from api.v1.routers import router as v1_router

API_ROOT_PREFIX = "/ingest-agent"
API_V1_PREFIX = f"{API_ROOT_PREFIX}/v1"

router = APIRouter()

for r in [v1_router]:
    router.include_router(r, prefix=API_V1_PREFIX)
