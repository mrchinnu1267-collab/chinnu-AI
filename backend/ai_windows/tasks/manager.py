from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ai_windows.automation.executor import WindowsExecutor
from ai_windows.brain.io_manager import InputProcessingManager, InputSource, OutputManager
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine, StructuredCommand
from ai_windows.providers.adapters import ProviderAdapter, resolve_api_key
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.vision.observer import ScreenObserver


@dataclass
class LatencyMetrics:
    capture_ms: float = 0.0
    inference_ms: float = 0.0
    safety_ms: float = 0.0
    dispatch_ms: float = 0.0
    total_ms: float = 0.0
    history: list[dict[str, float]] = field(default_factory=list)

    def record(self) -> None:
        self.history.append({
            "capture_ms": round(self.capture_ms, 2),
            "inference_ms": round(self.inference_ms, 2),
            "safety_ms": round(self.safety_ms, 2),
            "dispatch_ms": round(self.dispatch_ms, 2),
            "total_ms": round(self.total_ms, 2),
        })
        if len(self.history) > 100:
            self.history = self.history[-100:]


class TaskOrchestrator:
    """Coordinates ScreenObserver -> PlannerEngine -> SafetyGate -> WindowsExecutor -> SQLite."""

    def __init__(
        self,
        db: Database,
        safety: SafetyGate,
        observer: ScreenObserver,
        planner: PlannerEngine,
        decider: DecisionEngine,
        executor: WindowsExecutor,
    ) -> None:
        self.db = db
        self.safety = safety
        self.observer = observer
        self.planner = planner
        self.decider = decider
        self.executor = executor
        self.metrics = LatencyMetrics()
        self.input_mgr = InputProcessingManager()
        self.output_mgr = OutputManager()
        self.pending_confirmations: dict[str, dict[str, Any]] = {}
        self.active_task_id: Optional[str] = None
        self.active_tasks: set[str] = set()
        self._cancel_tokens: dict[str, asyncio.Event] = {}
        self._task_state_lock = threading.Lock()
        self._desktop_exec_lock = asyncio.Lock()
        self._replacement_generation: int = 0
        self._resuming_tasks: set[str] = set()
        self.task_progress: dict[str, dict[str, Any]] = {}
        self.instruction_version: int = 0
        self.bump_ts_ns: int = 0
        self.cancelled_versions: set[int] = set()
        self.queued_actions: list[dict[str, Any]] = []
        self.paused = False

    def preempt_for_new_task(self, new_task_id: str, reason: str = "Superseded by new task") -> dict[str, Any]:
        """Preempt any active task: bump instruction_version, record fence timestamp, cancel & release modifiers."""
        prev_version = self.instruction_version
        self.cancelled_versions.add(prev_version)
        self.instruction_version += 1
        self.bump_ts_ns = time.monotonic_ns()
        cancelled_ids = list(self._cancel_tokens.keys())
        self.queued_actions.clear()
        self.cancel_active_tasks(reason=reason)
        self.active_task_id = new_task_id
        self.active_tasks.add(new_task_id)
        return {
            "task_id": new_task_id,
            "instruction_version": self.instruction_version,
            "bump_ts_ns": self.bump_ts_ns,
            "cancelled_task_ids": cancelled_ids,
        }

    def cancel_task(self, task_id: str, reason: str = "Cancelled by user") -> dict[str, Any]:
        """Cancel a specific task by task_id atomically without racing completion or cancelling other tasks."""
        with self._task_state_lock:
            task = self.db.get_task(task_id)
            if not task:
                return {"ok": False, "task_id": task_id, "status": "not_found"}
            cur_status = task.get("status")
            if cur_status in ("completed", "failed"):
                return {"ok": False, "task_id": task_id, "status": "already_completed", "terminal_status": cur_status}
            if cur_status == "cancelled":
                return {"ok": True, "task_id": task_id, "status": "cancelled", "idempotent": True}

            ev = self._cancel_tokens.pop(task_id, None)
            if ev is not None:
                ev.set()
            self.active_tasks.discard(task_id)
            if self.active_task_id == task_id:
                self.active_task_id = None
            self.output_mgr.cancel_request(task_id)
            ts = time.time()
            self.db.update_task(task_id, status="cancelled", result_summary=reason, finished_at=ts)
        if ev is not None:
            self.executor.release_all_inputs_win32()
        return {"ok": True, "task_id": task_id, "status": "cancelled", "cancelled_at": ts}

    async def interrupt_and_replan(
        self,
        replacement: Optional[str] = None,
        mode: str = "drive",
        source: InputSource = "voice",
        timeout_s: float = 2.0,
    ) -> dict[str, Any]:
        """Cancel active task, wait for terminal state under desktop lock, then run only the latest replacement."""
        with self._task_state_lock:
            self._replacement_generation += 1
            generation = self._replacement_generation
            active_ids = list(self.active_tasks)

        for tid in active_ids:
            self.cancel_task(tid, reason="Interrupted by user")

        await asyncio.sleep(0)  # Yield once so same-tick newer replacement can supersede

        # Wait for old task(s) to reach a terminal state before starting replacement
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            if generation != self._replacement_generation:
                return {"ok": False, "status": "superseded", "result_summary": "Superseded by newer replacement"}
            still_running = any(
                (t := self.db.get_task(tid)) is not None and t.get("status") not in ("cancelled", "completed", "failed")
                for tid in active_ids
            )
            if not still_running:
                break
            await asyncio.sleep(0.02)
        else:
            return {"ok": False, "status": "cancel_timeout", "result_summary": "Previous task did not cancel in time"}

        if generation != self._replacement_generation:
            return {"ok": False, "status": "superseded", "result_summary": "Superseded by newer replacement"}

        if not replacement:
            return {"ok": True, "status": "cancelled", "cancelled_ids": active_ids}

        async with self._desktop_exec_lock:
            if generation != self._replacement_generation:
                return {"ok": False, "status": "superseded", "result_summary": "Superseded while waiting for desktop lock"}
            return await self.run_instruction(replacement, mode=mode, source=source)

    async def resume_task(
        self,
        task_id: str,
        approved: bool,
        preview_token: Optional[str] = None,
        mode: str = "dry-run",
    ) -> dict[str, Any]:
        """User-controlled resume: requires explicit approval, eligible interrupted state, and matching desktop state."""
        if not approved:
            return {"ok": False, "task_id": task_id, "status": "approval_required"}
        with self._task_state_lock:
            if task_id in self._resuming_tasks:
                return {"ok": False, "task_id": task_id, "status": "duplicate_resume_rejected"}
            cur_win = self.executor.get_active_window_title()
            preview = self.db.build_resume_preview(task_id, desktop_window=cur_win)
            if not preview.get("resume_available"):
                return preview
            if preview_token is not None and preview_token != preview.get("preview_token"):
                return {
                    "ok": False,
                    "task_id": task_id,
                    "status": "reinspection_required",
                    "reason": "Desktop state changed after preview",
                }
            self._resuming_tasks.add(task_id)

        try:
            import uuid
            resume_session_id = f"resume_{uuid.uuid4().hex[:10]}"
            orig = self.db.get_task(task_id) or {}
            self.db.update_task(task_id, status="resumed", result_summary=f"Resumed in {resume_session_id}")
            self.db.log_event(
                "task.resumed",
                f"Approved resume in {resume_session_id}",
                task_id=task_id,
                details={"resume_session_id": resume_session_id, "verified_steps": preview["verified_steps"]},
            )
            async with self._desktop_exec_lock:
                res = await self.run_instruction(str(orig.get("instruction") or ""), mode=mode, source="text")
                res["resume_session_id"] = resume_session_id
                res["original_task_id"] = task_id
                res["verified_steps"] = preview["verified_steps"]
                return res
        finally:
            self._resuming_tasks.discard(task_id)

    def cancel_active_tasks(self, reason: str = "Superseded by new instruction") -> None:
        had_active = bool(self._cancel_tokens)
        for tid, ev in list(self._cancel_tokens.items()):
            ev.set()
            self.output_mgr.cancel_request(tid)
            self.db.update_task(tid, status="cancelled", result_summary=reason, finished_at=time.time())
        self._cancel_tokens.clear()
        self.active_tasks.clear()
        self.active_task_id = None
        if had_active:
            self.executor.release_all_inputs_win32()

    async def enqueue_instruction(
        self,
        instruction: str,
        mode: Optional[str] = None,
        priority: int = 1,
        elements: Optional[list[dict[str, Any]]] = None,
        active_window: str = "",
        source: InputSource = "voice",
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Accepts one deduplicated instruction and replaces any stale active task."""
        return await self.run_instruction(
            instruction=instruction,
            mode=mode,
            priority=priority,
            elements=elements,
            active_window=active_window,
            source=source,
            idempotency_key=idempotency_key,
        )

    def _get_adapter(self, provider_id: str) -> Optional[ProviderAdapter]:
        no_cloud = self.db.get_setting("no_cloud", "false") == "true"
        providers = {p["id"]: p for p in self.db.list_providers()}
        p = providers.get(provider_id)
        if not p or not p["enabled"]:
            return None
        if no_cloud and not p["is_local"]:
            return None
        key = resolve_api_key(provider_id)
        if not p["is_local"] and not key:
            return None
        return ProviderAdapter(p["id"], p["kind"], p["base_url"], api_key=key, is_local=p["is_local"])

    async def run_instruction(
        self,
        instruction: str,
        mode: Optional[str] = None,
        priority: int = 1,
        elements: Optional[list[dict[str, Any]]] = None,
        active_window: str = "",
        source: InputSource = "text",
        idempotency_key: Optional[str] = None,
        is_partial: bool = False,
    ) -> dict[str, Any]:
        accepted = self.input_mgr.accept(
            text=instruction,
            source=source,
            idempotency_key=idempotency_key,
            is_partial=is_partial,
        )
        if accepted is None:
            return {"id": "", "status": "deduplicated", "result_summary": "Ignored duplicate or partial input"}

        # Single active task policy: preempt any stale active task before starting new one
        if self.active_tasks:
            self.preempt_for_new_task("pending-new-task", "Cancelled by new user instruction")

        t_start = time.perf_counter()
        active_mode = mode or self.db.get_setting("mode", "dry-run")

        models = {m["role"]: m for m in self.db.get_model_configs()}
        planner_cfg = models.get("planner", {"provider_id": "ollama", "model_name": "llama3.2-vision", "temperature": 0.2})
        adapter = self._get_adapter(planner_cfg["provider_id"])

        task = self.db.create_task(
            instruction=accepted.text,
            mode=active_mode,
            priority=priority,
            provider_id=planner_cfg["provider_id"],
            model_name=planner_cfg["model_name"],
        )
        task_id = task["id"]
        task_version = self.instruction_version
        cancel_ev = asyncio.Event()
        self._cancel_tokens[task_id] = cancel_ev
        self.active_task_id = task_id
        self.active_tasks.discard("pending-new-task")
        self.active_tasks.add(task_id)
        self.output_mgr.active_request_id = task_id
        self.db.update_task(task_id, status="active", started_at=time.time())
        self.db.log_event("task.started", f"[{source}] Started task in {active_mode} mode", task_id=task_id)

        # 1. OBSERVE screen & active Windows application
        t_cap = time.perf_counter()
        frame = self.observer.capture_once()
        observed_window = active_window or self.executor.get_active_window_title()
        self.metrics.capture_ms = (time.perf_counter() - t_cap) * 1000.0

        # 2. UNDERSTAND & PLAN (with graceful fallback to offline planner if provider is unreachable)
        t_inf = time.perf_counter()
        try:
            plan = await self.planner.plan(
                instruction=instruction,
                mode=active_mode,
                elements=elements or [],
                active_window=observed_window,
                image_base64=frame.jpeg_base64 if (frame and adapter) else None,
                adapter=adapter,
                model=planner_cfg["model_name"] if adapter else None,
                temperature=float(planner_cfg.get("temperature", 0.2)),
            )
        except Exception as exc:
            self.db.log_event("provider.fallback", f"Provider unreachable ({exc}); using offline planner", task_id=task_id)
            plan = await self.planner.plan(
                instruction=instruction,
                mode=active_mode,
                elements=elements or [],
                active_window=observed_window,
                adapter=None,
                model=None,
            )
        self.metrics.inference_ms = (time.perf_counter() - t_inf) * 1000.0

        # 3. ACT + VERIFY + USER TAKEOVER CHECK
        step_results: list[str] = []
        completed_steps_list: list[str] = []
        total_steps = max(1, len(plan.commands))
        self.task_progress[task_id] = {
            "current_step": 0,
            "total_steps": total_steps,
            "progress_percent": 0,
            "current_action": "Starting",
            "completed_steps": [],
            "verification_status": "unverified",
            "last_updated": time.time(),
        }
        awaiting_confirm = False
        last_agent_cursor: Optional[tuple[int, int]] = None
        last_verification: dict[str, str] = {"verification_status": "unverified", "verification_method": "none", "message": ""}
        for idx, cmd in enumerate(plan.commands):
            if (
                self.safety.emergency_stopped
                or cancel_ev.is_set()
                or task_version != self.instruction_version
                or task_version in self.cancelled_versions
            ):
                self.db.update_task(task_id, status="cancelled", result_summary="Stopped/cancelled", finished_at=time.time())
                self.db.log_event("task.cancelled", "Task stopped or cancelled", task_id=task_id)
                self._cancel_tokens.pop(task_id, None)
                self.active_tasks.discard(task_id)
                self.active_task_id = None
                return self.db.get_task(task_id)  # type: ignore

            # User takeover detection in drive mode
            if active_mode == "drive" and last_agent_cursor is not None:
                cur_x, cur_y = self.executor.get_cursor_pos()
                if abs(cur_x - last_agent_cursor[0]) > 45 or abs(cur_y - last_agent_cursor[1]) > 45:
                    self.db.update_task(
                        task_id,
                        status="paused",
                        result_summary="User took control of mouse; paused agent actions",
                        finished_at=time.time(),
                    )
                    self.db.log_event("task.user_takeover", "Detected user mouse movement; paused automation", task_id=task_id)
                    self._cancel_tokens.pop(task_id, None)
                    self.active_tasks.discard(task_id)
                    self.active_task_id = None
                    return self.db.get_task(task_id)  # type: ignore

            t_saf = time.perf_counter()
            verdict = self.safety.evaluate(
                action=cmd.action,
                target=cmd.target,
                text=cmd.text,
                keys=cmd.keys,
                active_window=observed_window,
                mode=active_mode,
            )
            self.metrics.safety_ms = (time.perf_counter() - t_saf) * 1000.0

            if verdict.verdict == "deny":
                self.db.add_task_step(
                    task_id, idx, cmd.action, cmd.target, cmd.model_dump(), "deny", "failed", verdict.reason
                )
                self.db.log_event("safety.denied", verdict.reason, task_id=task_id)
                step_results.append(f"DENIED: {verdict.reason}")
                continue

            if verdict.verdict == "confirm" and active_mode != "dry-run":
                step_id = self.db.add_task_step(
                    task_id, idx, cmd.action, cmd.target, cmd.model_dump(), "confirm", "awaiting_confirm", verdict.reason
                )
                self.pending_confirmations[step_id] = {
                    "step_id": step_id,
                    "task_id": task_id,
                    "command": cmd.model_dump(),
                    "reason": verdict.reason,
                    "mode": active_mode,
                }
                awaiting_confirm = True
                self.db.update_task(task_id, status="awaiting_confirm", result_summary=f"Awaiting confirmation: {verdict.reason}")
                break

            t_disp = time.perf_counter()
            outcome = self.executor.execute(cmd, mode=active_mode)
            self.metrics.dispatch_ms = (time.perf_counter() - t_disp) * 1000.0
            if active_mode == "drive" and cmd.action in {"move", "click", "double_click", "right_click", "drag"}:
                last_agent_cursor = self.executor.get_cursor_pos()

            # VERIFY post-action state for mutating drive/background actions
            verified_note = ""
            ver_res = self.executor.verify_action_outcome(cmd, active_mode)
            last_verification = ver_res
            if active_mode in {"drive", "background"} and cmd.action in {"launch_app", "open_url", "click", "hotkey", "close_window", "focus_window"}:
                if ver_res["verification_status"] == "verified":
                    verified_note = f" [verified: {ver_res['message']}]"
                elif ver_res["verification_status"] == "failed":
                    verified_note = f" [verification_failed: {ver_res['message']}]"
                else:
                    post_frame = self.observer.capture_once(force=True)
                    post_win = self.executor.get_active_window_title()
                    if post_frame and post_frame.changed:
                        verified_note = f" [verified: screen updated, window='{post_win or observed_window}']"
                    elif post_win and post_win != observed_window:
                        verified_note = f" [verified: switched to '{post_win}']"
                    observed_window = post_win or observed_window

            self.db.add_task_step(
                task_id,
                idx,
                cmd.action,
                cmd.target,
                cmd.model_dump(),
                verdict.verdict,
                "completed" if outcome.ok else "failed",
                outcome.message + verified_note,
                outcome.latency_ms,
            )
            step_results.append(outcome.message + verified_note)
            if outcome.ok:
                completed_steps_list.append(f"{cmd.action}: {cmd.target or ''}".strip(": "))
            done_n = len(completed_steps_list)
            pct = int((done_n * 100) / total_steps)
            self.task_progress[task_id] = {
                "current_step": idx + 1,
                "total_steps": total_steps,
                "progress_percent": pct,
                "current_action": cmd.reason or f"{cmd.action} {cmd.target or ''}".strip(),
                "completed_steps": list(completed_steps_list),
                "verification_status": ver_res["verification_status"],
                "last_updated": time.time(),
            }
            self.db.log_event("task.progress", f"Step {idx + 1}/{total_steps} ({pct}%)", task_id=task_id, details=self.task_progress[task_id])

        self.metrics.total_ms = (time.perf_counter() - t_start) * 1000.0
        self.metrics.record()

        if not awaiting_confirm:
            with self._task_state_lock:
                cur = self.db.get_task(task_id)
                if cancel_ev.is_set() or (cur and cur.get("status") == "cancelled"):
                    self.db.update_task(task_id, status="cancelled", result_summary="Stopped/cancelled", finished_at=time.time())
                else:
                    summary_text = " | ".join(step_results) if step_results else plan.summary
                    out = self.output_mgr.finalize(task_id, task_id, summary_text)
                    self.db.update_task(
                        task_id,
                        status="completed",
                        result_summary=out.text if out else summary_text,
                        finished_at=time.time(),
                    )
            self.db.log_event("task.completed", plan.summary, task_id=task_id)
            self._cancel_tokens.pop(task_id, None)
            self.active_tasks.discard(task_id)
            self.active_task_id = None

        res = self.db.get_task(task_id) or {}
        res["verification"] = last_verification
        res["trace"] = {
            "task_id": task_id,
            "source": source,
            "instruction": accepted.text,
            "verification_status": last_verification.get("verification_status", "unverified"),
            "final_status": res.get("status"),
            "total_ms": round(self.metrics.total_ms, 2),
        }
        return res

    def resolve_confirmation(self, step_id: str, approved: bool) -> dict[str, Any]:
        pending = self.pending_confirmations.pop(step_id, None)
        if not pending:
            return {"ok": False, "message": "Confirmation not found or already resolved"}
        task_id = pending["task_id"]
        if not approved:
            self.db.update_task(task_id, status="cancelled", result_summary="User rejected action", finished_at=time.time())
            self.db.log_event("confirm.rejected", pending["reason"], task_id=task_id)
            return {"ok": True, "approved": False, "task": self.db.get_task(task_id)}

        cmd = StructuredCommand.model_validate(pending["command"])
        outcome = self.executor.execute(cmd, mode=pending["mode"])
        self.db.update_task(
            task_id,
            status="completed" if outcome.ok else "failed",
            result_summary=outcome.message,
            finished_at=time.time(),
        )
        self.db.log_event("confirm.approved", outcome.message, task_id=task_id)
        return {"ok": True, "approved": True, "outcome": outcome.message, "task": self.db.get_task(task_id)}
