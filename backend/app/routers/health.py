from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthRead(BaseModel):
    status: str


@router.get("/health")
async def health() -> HealthRead:
    return HealthRead(status="ok")
