from fastapi import APIRouter

from api.v1.endpoints.batches import router as batches_router
from api.v1.endpoints.clinical_ingest_batches import router as clinical_router

router = APIRouter()

for r in [
    batches_router,
    clinical_router,
]:
    router.include_router(r)
