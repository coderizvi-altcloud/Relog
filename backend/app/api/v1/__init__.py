from fastapi import APIRouter

from .endpoints import auth, keys, logs

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/api/v1")
api_router.include_router(keys.router, prefix="/api/v1")
api_router.include_router(logs.router, prefix="/api/v1")