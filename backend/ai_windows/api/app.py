from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, Optional

import psutil
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from ai_windows.automation.executor import WindowsExecutor
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.desktop_intelligence import DesktopIntelligenceService
from ai_windows.mcp.server import build_mcp_router, get_mcp_token
from ai_windows.planner.engine import PlannerEngine
from ai_windows.providers.adapters import ProviderAdapter, resolve_api_key
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.vision.observer import ScreenObserver
from ai_windows.voice.subsystem import VoiceSubsystem
from ai_windows.tasks.manager import TaskOrchestrator


class RunInstructionReq(BaseModel):
    instruction: str
    mode: Optional[str] = None
    priority: int = 1
    active_window: str = ""
    elements: list[dict[str, Any]] = []
    source: str = "text"
    idempotency_key: Optional[str] = None
    is_partial: bool = False


class ProviderUpsertReq(BaseModel):
    id: str
    name: str
    kind: str
    base_url: str
    enabled: bool = True
    is_local: bool = False
    has_credential: bool = False
    capabilities: dict[str, Any] = {}


class ModelConfigReq(BaseModel):
    role: str
    provider_id: str
    model_name: str
    temperature: float = 0.2
    max_requests_per_min: int = 60
    fallback_provider_id: Optional[str] = None
    fallback_model_name: Optional[str] = None


class ConfirmReplyReq(BaseModel):
    step_id: str
    approved: bool


class ResumeReq(BaseModel):
    approved: bool = False
    preview_token: Optional[str] = None
    mode: str = "dry-run"


class SettingReq(BaseModel):
    key: str
    value: str


class SpeakReq(BaseModel):
    text: str


class ConversationReq(BaseModel):
    title: str = "New Session"


class PreferenceReq(BaseModel):
    key: str
    notes: str


def create_app(db_path: Optional[str] = None) -> FastAPI:
    db = Database(db_path or os.getenv("AI_WINDOWS_DB_PATH") or None)
    db.recover_incomplete_tasks("backend_restart")
    safety = SafetyGate()
    observer = ScreenObserver(
        max_edge=int(db.get_setting("capture_max_edge", "1280")),
        quality=int(db.get_setting("capture_quality", "70")),
    )
    planner = PlannerEngine()
    decider = DecisionEngine()
    executor = WindowsExecutor()
    voice = VoiceSubsystem()
    desktop_intel = DesktopIntelligenceService()
    orchestrator = TaskOrchestrator(db, safety, observer, planner, decider, executor)

    app = FastAPI(title="AI WINDOWS Backend", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost", "http://tauri.localhost"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(build_mcp_router(orchestrator))

    @app.on_event("startup")
    async def _auto_start_wake() -> None:
        import asyncio
        loop = asyncio.get_running_loop()

        def _on_voice_cmd(cmd_text: str, lang: str) -> None:
            async def _run_and_reply() -> None:
                try:
                    task = await orchestrator.run_instruction(cmd_text, mode="drive")
                    if task.get("status") == "completed":
                        replies = {
                            "te": "పూర్తయింది. మీ పని అయిపోయింది.",
                            "hi": "हो गया, मैंने आपका काम पूरा कर दिया है।",
                            "ta": "முடிந்தது, உங்கள் வேலை நிறைவடைந்தது.",
                            "en": "Done. I completed that for you.",
                        }
                        voice.speak(replies.get(lang, replies["en"]), lang=lang)
                    elif task.get("status") == "awaiting_confirm":
                        pending = next(
                            (p for p in orchestrator.pending_confirmations.values() if p.get("task_id") == task.get("id")),
                            None,
                        )
                        if pending and voice.wake_listener is not None:
                            sid = str(pending["step_id"])
                            reason = str(pending.get("reason") or "this action")
                            prompt_msg = f"{reason}. Say yes to confirm, or no to cancel."
                            voice.speak(prompt_msg, lang="en")
                            voice.state = "awaiting_confirmation"

                            def _on_timeout(expired_sid: str) -> None:
                                orchestrator.resolve_confirmation(expired_sid, False)
                                voice.speak("Cancelled, timed out.", lang="en")

                            voice.wake_listener.set_pending_confirmation(sid, prompt_msg, timeout_s=20.0, on_timeout=_on_timeout)
                        else:
                            voice.speak("Please confirm this action on screen.", lang="en")
                    else:
                        summary = str(task.get("result_summary") or "I could not complete that task.")
                        voice.speak(summary, lang="en")
                finally:
                    if not voice.is_speaking and voice.state != "awaiting_confirmation":
                        voice.state = "idle"

            asyncio.run_coroutine_threadsafe(_run_and_reply(), loop)

        def _on_confirm_reply(step_id_or_reask: str, approved: bool, lang: str) -> None:
            if step_id_or_reask.startswith("REASK:"):
                voice.speak("Please say yes to confirm, or no to cancel.", lang="en")
                return
            res = orchestrator.resolve_confirmation(step_id_or_reask, approved)
            if approved and res.get("ok"):
                voice.speak("Confirmed and done.", lang=lang)
            else:
                voice.speak("Cancelled.", lang=lang)
            if not voice.is_speaking:
                voice.state = "idle"

        def _on_interrupt(replacement: Optional[str], lang: str) -> None:
            async def _handle_int() -> None:
                res = await orchestrator.interrupt_and_replan(replacement, mode="drive", source="voice")
                if not replacement:
                    voice.speak("Stopped.", lang=lang)
                elif res.get("status") == "completed":
                    voice.speak("Stopped previous task and completed the new one.", lang=lang)
                elif res.get("status") == "cancel_timeout":
                    voice.speak("Previous task did not stop in time.", lang=lang)

            asyncio.run_coroutine_threadsafe(_handle_int(), loop)

        voice.start_wake_listener(_on_voice_cmd)
        if voice.wake_listener is not None:
            voice.wake_listener.on_confirm_reply = _on_confirm_reply
            voice.wake_listener.on_interrupt = _on_interrupt

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "service": "ai-windows-brain",
            "version": "0.1.0",
            "mode": db.get_setting("mode", "dry-run"),
            "no_cloud": db.get_setting("no_cloud", "false") == "true",
            "emergency_stopped": safety.emergency_stopped,
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_percent": psutil.virtual_memory().percent,
            "mcp_token_configured": len(get_mcp_token()) >= 32,
        }

    @app.get("/api/settings")
    def get_settings() -> dict[str, str]:
        return db.get_all_settings()

    @app.post("/api/settings")
    def update_setting(req: SettingReq) -> dict[str, Any]:
        db.set_setting(req.key, req.value)
        if req.key == "capture_max_edge":
            observer.max_edge = int(req.value)
        elif req.key == "capture_quality":
            observer.quality = int(req.value)
        elif req.key == "private_mode":
            observer.private_mode = req.value == "true"
        return {"ok": True, "key": req.key, "value": req.value}

    @app.get("/api/providers")
    def list_providers() -> list[dict[str, Any]]:
        return db.list_providers()

    @app.post("/api/providers")
    def upsert_provider(req: ProviderUpsertReq) -> dict[str, Any]:
        db.upsert_provider(req.model_dump())
        return {"ok": True}

    @app.delete("/api/providers/{provider_id}")
    def delete_provider(provider_id: str) -> dict[str, Any]:
        db.delete_provider(provider_id)
        return {"ok": True}

    @app.post("/api/providers/{provider_id}/test")
    async def test_provider(provider_id: str) -> dict[str, Any]:
        providers = {p["id"]: p for p in db.list_providers()}
        p = providers.get(provider_id)
        if not p:
            raise HTTPException(status_code=404, detail="Provider not found")
        if db.get_setting("no_cloud", "false") == "true" and not p["is_local"]:
            return {"ok": False, "models": [], "message": "Blocked in No-Cloud mode"}
        adapter = ProviderAdapter(p["id"], p["kind"], p["base_url"], api_key=resolve_api_key(provider_id), is_local=p["is_local"])
        return await adapter.test_connection()

    @app.get("/api/models")
    def get_models() -> list[dict[str, Any]]:
        return db.get_model_configs()

    @app.post("/api/models")
    def set_model(req: ModelConfigReq) -> dict[str, Any]:
        db.set_model_config(
            req.role,
            req.provider_id,
            req.model_name,
            req.temperature,
            req.max_requests_per_min,
            req.fallback_provider_id,
            req.fallback_model_name,
        )
        return {"ok": True}

    @app.post("/api/tasks/run")
    async def run_task(req: RunInstructionReq) -> dict[str, Any]:
        return await orchestrator.run_instruction(
            instruction=req.instruction,
            mode=req.mode,
            priority=req.priority,
            elements=req.elements,
            active_window=req.active_window,
            source=req.source,  # type: ignore[arg-type]
            idempotency_key=req.idempotency_key,
            is_partial=req.is_partial,
        )

    @app.post("/api/tasks/enqueue")
    async def enqueue_task(req: RunInstructionReq) -> dict[str, Any]:
        return await orchestrator.enqueue_instruction(
            instruction=req.instruction,
            mode=req.mode,
            priority=req.priority,
            elements=req.elements,
            active_window=req.active_window,
        )

    @app.post("/api/tasks/steer")
    async def steer_task(req: RunInstructionReq) -> dict[str, Any]:
        """Live steering: cancel stale active task and adapt immediately to updated instruction."""
        orchestrator.cancel_active_tasks("Adapted to updated steering instruction")
        return await orchestrator.run_instruction(
            instruction=req.instruction,
            mode=req.mode,
            priority=req.priority,
            elements=req.elements,
            active_window=req.active_window,
            source="text",
            idempotency_key=req.idempotency_key,
        )

    @app.get("/api/tasks")
    def list_tasks(status: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        return db.list_tasks(status=status, limit=limit)

    @app.get("/api/tasks/history")
    def task_history(limit: int = 100) -> list[dict[str, Any]]:
        return db.list_tasks(limit=limit)

    @app.get("/api/desktop/apps")
    def desktop_apps(refresh: bool = False) -> list[dict[str, Any]]:
        return desktop_intel.discover_installed_apps(force_refresh=refresh)

    @app.get("/api/desktop/apps/running")
    def desktop_running_apps() -> list[dict[str, Any]]:
        return desktop_intel.list_running_apps()

    @app.get("/api/desktop/windows")
    def desktop_windows() -> list[dict[str, Any]]:
        return desktop_intel.list_windows()

    @app.get("/api/desktop/apps/search")
    def desktop_app_search(q: str = "") -> dict[str, Any]:
        return desktop_intel.resolve_app(q)

    @app.post("/api/tasks/{task_id}/discard")
    def discard_task(task_id: str) -> dict[str, Any]:
        res = db.discard_task(task_id)
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Task not found")
        return res

    @app.get("/api/tasks/{task_id}/resume-preview")
    def resume_preview(task_id: str) -> dict[str, Any]:
        res = db.build_resume_preview(task_id, desktop_window=executor.get_active_window_title())
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Task not found")
        return res

    @app.post("/api/tasks/{task_id}/resume")
    async def resume_task(task_id: str, req: ResumeReq) -> dict[str, Any]:
        res = await orchestrator.resume_task(
            task_id,
            approved=req.approved,
            preview_token=req.preview_token,
            mode=req.mode,
        )
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Task not found")
        return res

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str) -> dict[str, Any]:
        t = db.get_task(task_id)
        if not t:
            raise HTTPException(status_code=404, detail="Task not found")
        return t

    @app.get("/api/tasks/{task_id}/status")
    def get_task_status(task_id: str) -> dict[str, Any]:
        t = db.get_task(task_id)
        if not t:
            raise HTTPException(status_code=404, detail="Task not found")
        prog = orchestrator.task_progress.get(task_id)
        if prog is None:
            steps = t.get("steps") or []
            done = [f"{s.get('action')}: {s.get('target') or ''}".strip(": ") for s in steps if s.get("status") == "completed"]
            total = max(1, len(steps))
            pct = 100 if t["status"] == "completed" else min(99, int((len(done) * 100) / total)) if done else 0
            prog = {
                "current_step": len(steps),
                "total_steps": total,
                "progress_percent": pct,
                "current_action": t.get("result_summary") or t["status"],
                "completed_steps": done,
                "verification_status": "verified" if t["status"] == "completed" else "unverified",
                "last_updated": t.get("finished_at") or t.get("started_at") or t.get("created_at"),
            }
        # Never show 100% for interrupted or cancelled tasks
        pct_val = prog["progress_percent"]
        if t["status"] in ("interrupted", "cancelled") and pct_val >= 100:
            pct_val = 99
        return {
            "task_id": t["id"],
            "status": t["status"],
            "current_step": prog["current_step"],
            "total_steps": prog["total_steps"],
            "progress_percent": pct_val,
            "current_action": prog["current_action"],
            "completed_steps": prog["completed_steps"],
            "verification_status": prog["verification_status"],
            "last_updated": prog["last_updated"],
            "result_summary": t.get("result_summary"),
            "error": t.get("error"),
            "finished_at": t.get("finished_at"),
        }

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel_task_by_id(task_id: str) -> dict[str, Any]:
        res = orchestrator.cancel_task(task_id)
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Task not found")
        return res

    @app.post("/api/confirm")
    def confirm_step(req: ConfirmReplyReq) -> dict[str, Any]:
        return orchestrator.resolve_confirmation(req.step_id, req.approved)

    @app.get("/api/confirm/pending")
    def pending_confirms() -> list[dict[str, Any]]:
        return list(orchestrator.pending_confirmations.values())

    @app.post("/api/emergency-stop")
    def emergency_stop() -> dict[str, Any]:
        safety.trigger_emergency_stop()
        orchestrator.cancel_active_tasks("Emergency stop activated")
        voice.interrupt_speech()
        db.log_event("safety.emergency_stop", "Global emergency stop activated")
        return {"ok": True, "emergency_stopped": True}

    @app.post("/api/emergency-stop/clear")
    def clear_emergency_stop() -> dict[str, Any]:
        safety.clear_emergency_stop()
        db.log_event("safety.emergency_cleared", "Emergency stop cleared")
        return {"ok": True, "emergency_stopped": False}

    @app.get("/api/screen/frame")
    def screen_frame(force: bool = True) -> dict[str, Any]:
        pkt = observer.capture_once(force=force)
        if not pkt:
            return {"ok": False}
        return {
            "ok": True,
            "seq": pkt.seq,
            "ts": pkt.ts,
            "width": pkt.width,
            "height": pkt.height,
            "changed": pkt.changed,
            "diff_score": pkt.diff_score,
            "jpeg_base64": pkt.jpeg_base64,
            "paused": observer.paused,
        }

    @app.post("/api/screen/pause")
    def toggle_screen_pause(paused: bool = True) -> dict[str, Any]:
        observer.paused = paused
        return {"ok": True, "paused": observer.paused}

    @app.get("/api/history/logs")
    def history_logs(limit: int = 200, task_id: Optional[str] = None) -> list[dict[str, Any]]:
        return db.list_logs(limit=limit, task_id=task_id)

    @app.delete("/api/history")
    def clear_history() -> dict[str, Any]:
        db.clear_history()
        return {"ok": True}

    @app.get("/api/telemetry")
    def telemetry() -> dict[str, Any]:
        tasks = db.list_tasks(limit=200)
        completed = sum(1 for t in tasks if t["status"] == "completed")
        failed = sum(1 for t in tasks if t["status"] in {"failed", "cancelled"})
        return {
            "capture_ms": round(orchestrator.metrics.capture_ms, 2),
            "inference_ms": round(orchestrator.metrics.inference_ms, 2),
            "safety_ms": round(orchestrator.metrics.safety_ms, 2),
            "dispatch_ms": round(orchestrator.metrics.dispatch_ms, 2),
            "total_ms": round(orchestrator.metrics.total_ms, 2),
            "history": orchestrator.metrics.history,
            "tasks_completed": completed,
            "tasks_failed": failed,
            "tasks_total": len(tasks),
        }

    @app.post("/api/voice/speak")
    def voice_speak(req: SpeakReq) -> dict[str, Any]:
        return voice.speak(req.text)

    @app.post("/api/voice/interrupt")
    def voice_interrupt() -> dict[str, Any]:
        voice.interrupt_speech()
        return {"ok": True}

    @app.get("/api/voice/status")
    def voice_status() -> dict[str, Any]:
        return voice.status()

    @app.post("/api/voice/wake/start")
    async def wake_start() -> dict[str, Any]:
        import asyncio
        loop = asyncio.get_running_loop()

        def _on_cmd(cmd_text: str, lang: str) -> None:
            async def _run() -> None:
                try:
                    await orchestrator.enqueue_instruction(cmd_text, mode="drive")
                finally:
                    if not voice.is_speaking:
                        voice.state = "idle"

            asyncio.run_coroutine_threadsafe(_run(), loop)

        ok = voice.start_wake_listener(_on_cmd)
        return {"ok": ok, "is_listening": voice.is_listening, "assistant_name": "Chinnu"}

    @app.post("/api/voice/wake/stop")
    def wake_stop() -> dict[str, Any]:
        voice.stop_wake_listener()
        return {"ok": True, "is_listening": False}

    @app.post("/api/voice/language")
    def set_voice_language(req: SettingReq) -> dict[str, Any]:
        voice.config.language = req.value
        db.set_setting("voice_language", req.value)
        return {"ok": True, "language": req.value}

    @app.get("/api/voice/enrollment")
    def get_enrollment() -> dict[str, Any]:
        return {
            "enrolled": voice.speaker_verifier.is_enrolled,
            "threshold": voice.speaker_verifier.threshold,
        }

    @app.post("/api/voice/enroll-live")
    def enroll_live_sample(duration_sec: float = 3.0) -> dict[str, Any]:
        """Record a short live microphone sample with user consent to enroll speaker."""
        import sounddevice as sd
        sr_rate = 16000
        dur = max(1.5, min(5.0, duration_sec))
        rec = sd.rec(int(dur * sr_rate), samplerate=sr_rate, channels=1, dtype="int16")
        sd.wait()
        raw = rec.tobytes()
        # Split into 2 overlapping chunks for enrollment quality check
        mid = len(raw) // 2
        res = voice.speaker_verifier.enroll_samples([raw[:mid], raw[mid:], raw], samplerate=sr_rate)
        return res

    @app.delete("/api/voice/enrollment")
    def delete_enrollment() -> dict[str, Any]:
        voice.speaker_verifier.delete_enrollment()
        return {"ok": True, "enrolled": False}

    @app.get("/api/mcp/info")
    def mcp_info() -> dict[str, Any]:
        return {
            "endpoint": "http://127.0.0.1:8765/mcp",
            "token": get_mcp_token(),
            "loopback_only": True,
        }

    @app.get("/api/sessions")
    def list_sessions() -> list[dict[str, Any]]:
        return db.list_conversations()

    @app.post("/api/sessions")
    def create_session(req: ConversationReq) -> dict[str, Any]:
        return db.create_conversation(req.title)

    @app.patch("/api/sessions/{session_id}")
    def rename_session(session_id: str, req: ConversationReq) -> dict[str, Any]:
        db.rename_conversation(session_id, req.title)
        return {"ok": True}

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict[str, Any]:
        db.delete_conversation(session_id)
        return {"ok": True}

    @app.get("/api/sessions/{session_id}/messages")
    def get_session_messages(session_id: str) -> list[dict[str, Any]]:
        return db.list_messages(session_id)

    @app.get("/api/preferences")
    def list_preferences() -> list[dict[str, Any]]:
        return db.list_preferences()

    @app.post("/api/preferences")
    def set_preference(req: PreferenceReq) -> dict[str, Any]:
        db.set_preference(req.key, req.notes)
        return {"ok": True}

    @app.delete("/api/preferences/{key}")
    def delete_preference(key: str) -> dict[str, Any]:
        db.delete_preference(key)
        return {"ok": True}

    @app.websocket("/v1/session")
    async def ws_session(ws: WebSocket) -> None:
        await ws.accept()
        session_id = f"sess_{uuid.uuid4().hex[:10]}"
        await ws.send_json({
            "id": uuid.uuid4().hex,
            "type": "session.created",
            "session_id": session_id,
            "ts": time.time(),
            "data": {"mode": db.get_setting("mode", "dry-run")},
        })
        try:
            while True:
                raw = await ws.receive_text()
                msg = json.loads(raw)
                mtype = msg.get("type", "")
                data = msg.get("data", {})
                if mtype == "input.text.append":
                    task = await orchestrator.run_instruction(
                        instruction=str(data.get("text", "")),
                        mode=data.get("mode"),
                        active_window=str(data.get("active_window", "")),
                        elements=data.get("elements", []),
                    )
                    await ws.send_json({
                        "id": uuid.uuid4().hex,
                        "type": "task.updated",
                        "session_id": session_id,
                        "task_id": task["id"],
                        "ts": time.time(),
                        "data": task,
                    })
                elif mtype == "session.stop":
                    safety.trigger_emergency_stop()
                    await ws.send_json({
                        "id": uuid.uuid4().hex,
                        "type": "safety.finished",
                        "session_id": session_id,
                        "ts": time.time(),
                        "data": {"emergency_stopped": True},
                    })
                elif mtype == "mode.set":
                    mode = str(data.get("mode", "dry-run"))
                    db.set_setting("mode", mode)
                    await ws.send_json({
                        "id": uuid.uuid4().hex,
                        "type": "mode.changed",
                        "session_id": session_id,
                        "ts": time.time(),
                        "data": {"mode": mode},
                    })
        except WebSocketDisconnect:
            return

    return app
