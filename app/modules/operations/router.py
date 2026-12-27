"""Aggregate School Operations router."""
from __future__ import annotations

from fastapi import APIRouter

from app.modules.operations.hostel.router import router as hostel_router
from app.modules.operations.inventory.router import router as inventory_router
from app.modules.operations.library.router import router as library_router
from app.modules.operations.transport.router import router as transport_router

router = APIRouter(prefix="/operations", tags=["operations"])
router.include_router(transport_router)
router.include_router(library_router)
router.include_router(inventory_router)
router.include_router(hostel_router)
