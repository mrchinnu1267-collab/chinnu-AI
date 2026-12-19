from __future__ import annotations

import os
import secrets
from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from ai_windows.tasks.manager import TaskOrchestrator


def get_mcp_token() -> str:
    token = os.getenv("AI_WINDOWS_MCP_TOKEN", "")
    if len(token) < 32:
        # Generate an ephemeral loopback token if not configured
        token = secrets.token_hex(24)
        os.environ["AI_WINDOWS_MCP_TOKEN"] = token
    return token


class McpRunTaskRequest(BaseModel):
    instruction: str
    mode: Optional[str] = "dry-run"


class McpActRequest(BaseModel):
    action: str
    target: Optional[str] = None
    text: Optional[str] = None
    x: Optional[float] = None
    y: Optional[float] = None
    mode: str = "dry-run"


def build_mcp_router(orchestrator: TaskOrchestrator) -> APIRouter:
    router = APIRouter(prefix="/mcp", tags=["mcp"])

    def _auth(authorization: Optional[str]) -> None:
        expected = get_mcp_token()
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        provided = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(provided, expected):
            raise HTTPException(status_code=403, detail="Invalid MCP token")

    @router.get("/tools")
    async def list_tools(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        _auth(authorization)
        return {
            "tools": [
                "ai_windows_observe",
                "ai_windows_run_task",
                "ai_windows_task_status",
                "ai_windows_stop",
                "ai_windows_guide",
            ]
        }

    @router.get("/observe")
    async def observe(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        _auth(authorization)
        frame = orchestrator.observer.capture_once()
        if not frame:
            return {"ok": False, "message": "Capture paused or unavailable"}
        return {
            "ok": True,
            "seq": frame.seq,
            "width": frame.width,
            "height": frame.height,
            "changed": frame.changed,
            "jpeg_base64": frame.jpeg_base64,
        }

    @router.post("/run_task")
    async def run_task(req: McpRunTaskRequest, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        _auth(authorization)
        task = await orchestrator.run_instruction(req.instruction, mode=req.mode or "dry-run")
        return {"ok": True, "task": task}

    @router.get("/task/{task_id}")
    async def task_status(task_id: str, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        _auth(authorization)
        task = orchestrator.db.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"ok": True, "task": task}

    @router.post("/stop")
    async def stop_all(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
        _auth(authorization)
        orchestrator.safety.trigger_emergency_stop()
        return {"ok": True, "message": "Emergency stop activated via MCP"}

    return router
