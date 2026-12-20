from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Optional


DEFAULT_DB_PATH = Path.home() / ".ai-windows" / "ai_windows.db"

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS providers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            base_url TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            is_local INTEGER NOT NULL DEFAULT 0,
            has_credential INTEGER NOT NULL DEFAULT 0,
            capabilities TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS model_configs (
            role TEXT PRIMARY KEY,
            provider_id TEXT NOT NULL,
            model_name TEXT NOT NULL,
            temperature REAL NOT NULL DEFAULT 0.2,
            max_requests_per_min INTEGER NOT NULL DEFAULT 60,
            fallback_provider_id TEXT,
            fallback_model_name TEXT,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            instruction TEXT NOT NULL,
            mode TEXT NOT NULL,
            status TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 1,
            provider_id TEXT,
            model_name TEXT,
            result_summary TEXT,
            error TEXT,
            created_at REAL NOT NULL,
            started_at REAL,
            finished_at REAL
        );

        CREATE TABLE IF NOT EXISTS task_steps (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            step_index INTEGER NOT NULL,
            action TEXT NOT NULL,
            target TEXT,
            params TEXT NOT NULL DEFAULT '{}',
            safety_verdict TEXT NOT NULL,
            status TEXT NOT NULL,
            result TEXT,
            latency_ms REAL DEFAULT 0.0,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS execution_logs (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            event_type TEXT NOT NULL,
            message TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS app_notes (
            app_name TEXT PRIMARY KEY,
            notes TEXT NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mcp_connections (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            last_seen REAL
        );

        CREATE TABLE IF NOT EXISTS safety_policies (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        """,
    ),
    (
        2,
        """
        CREATE TABLE IF NOT EXISTS memory_notes (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS memory_notes_fts
        USING fts5(note_id UNINDEXED, kind UNINDEXED, content);
        """,
    ),
]


class Database:
    """Versioned SQLite persistence for AI WINDOWS."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._migrate()
        self._seed_defaults()

    def _migrate(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at REAL NOT NULL)"
        )
        row = cur.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        current = row["v"] if row and row["v"] is not None else 0
        for version, sql in MIGRATIONS:
            if version > current:
                cur.executescript(sql)
                cur.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (version, time.time()),
                )
        self._conn.commit()

    def _seed_defaults(self) -> None:
        now = time.time()
        default_providers = [
            ("ollama", "Ollama (Local)", "ollama", os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"), 1, 1, 0, '{"vision": true, "tools": true, "local": true}'),
            ("lmstudio", "LM Studio (Local)", "lmstudio", os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234/v1"), 1, 1, 0, '{"vision": true, "tools": true, "local": true}'),
            ("vllm", "vLLM (Local)", "vllm", os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8000/v1"), 0, 1, 0, '{"vision": true, "tools": true, "local": true}'),
            ("openai", "OpenAI", "openai", "https://api.openai.com/v1", 1, 0, 0, '{"vision": true, "tools": true, "live": true}'),
            ("anthropic", "Anthropic", "anthropic", "https://api.anthropic.com/v1", 1, 0, 0, '{"vision": true, "tools": true}'),
            ("gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta", 1, 0, 0, '{"vision": true, "tools": true, "live": true}'),
            ("openrouter", "OpenRouter", "openrouter", "https://openrouter.ai/api/v1", 1, 0, 0, '{"vision": true, "tools": true}'),
            ("deepseek", "DeepSeek", "deepseek", "https://api.deepseek.com/v1", 1, 0, 0, '{"vision": false, "tools": true}'),
        ]
        for pid, name, kind, url, en, is_loc, has_cred, caps in default_providers:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO providers
                (id, name, kind, base_url, enabled, is_local, has_credential, capabilities, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, name, kind, url, en, is_loc, has_cred, caps, now),
            )
        default_settings = {
            "theme": "light",
            "mode": "dry-run",
            "no_cloud": "false",
            "cloud_consent": "false",
            "private_mode": "false",
            "capture_fps": "4",
            "capture_max_edge": "1280",
            "capture_quality": "70",
            "ptt_shortcut": "Ctrl+Space",
            "emergency_shortcut": "Esc+Esc",
        }
        for k, v in default_settings.items():
            self._conn.execute(
                "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (k, v, now),
            )
        default_models = [
            ("planner", "ollama", "llama3.2-vision", 0.2),
            ("decision", "ollama", "llama3.2", 0.1),
            ("vision", "ollama", "llama3.2-vision", 0.2),
            ("transcription", "ollama", "whisper-local", 0.0),
            ("live", "gemini", "gemini-2.5-flash", 0.3),
        ]
        for role, pid, mname, temp in default_models:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO model_configs
                (role, provider_id, model_name, temperature, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (role, pid, mname, temp, now),
            )
        self._conn.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, time.time()),
        )
        self._conn.commit()

    def get_all_settings(self) -> dict[str, str]:
        rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def list_providers(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM providers ORDER BY is_local DESC, name ASC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["capabilities"] = json.loads(d["capabilities"] or "{}")
            d["enabled"] = bool(d["enabled"])
            d["is_local"] = bool(d["is_local"])
            d["has_credential"] = bool(d["has_credential"])
            out.append(d)
        return out

    def upsert_provider(self, data: dict[str, Any]) -> None:
        self._conn.execute(
            """
            INSERT INTO providers (id, name, kind, base_url, enabled, is_local, has_credential, capabilities, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                kind=excluded.kind,
                base_url=excluded.base_url,
                enabled=excluded.enabled,
                is_local=excluded.is_local,
                has_credential=excluded.has_credential,
                capabilities=excluded.capabilities
            """,
            (
                data["id"],
                data["name"],
                data["kind"],
                data["base_url"],
                int(data.get("enabled", True)),
                int(data.get("is_local", False)),
                int(data.get("has_credential", False)),
                json.dumps(data.get("capabilities", {})),
                time.time(),
            ),
        )
        self._conn.commit()

    def delete_provider(self, provider_id: str) -> None:
        self._conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
        self._conn.commit()

    def get_model_configs(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM model_configs").fetchall()
        return [dict(r) for r in rows]

    def set_model_config(
        self,
        role: str,
        provider_id: str,
        model_name: str,
        temperature: float = 0.2,
        max_rpm: int = 60,
        fallback_provider_id: Optional[str] = None,
        fallback_model_name: Optional[str] = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO model_configs (role, provider_id, model_name, temperature, max_requests_per_min, fallback_provider_id, fallback_model_name, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(role) DO UPDATE SET
                provider_id=excluded.provider_id,
                model_name=excluded.model_name,
                temperature=excluded.temperature,
                max_requests_per_min=excluded.max_requests_per_min,
                fallback_provider_id=excluded.fallback_provider_id,
                fallback_model_name=excluded.fallback_model_name,
                updated_at=excluded.updated_at
            """,
            (role, provider_id, model_name, temperature, max_rpm, fallback_provider_id, fallback_model_name, time.time()),
        )
        self._conn.commit()

    def create_task(self, instruction: str, mode: str, priority: int = 1, provider_id: str = "", model_name: str = "") -> dict[str, Any]:
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        now = time.time()
        self._conn.execute(
            """
            INSERT INTO tasks (id, instruction, mode, status, priority, provider_id, model_name, created_at)
            VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)
            """,
            (task_id, instruction, mode, priority, provider_id, model_name, now),
        )
        self._conn.commit()
        return self.get_task(task_id)  # type: ignore

    def update_task(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [task_id]
        self._conn.execute(f"UPDATE tasks SET {cols} WHERE id = ?", vals)
        self._conn.commit()

    def get_task(self, task_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        steps = self._conn.execute(
            "SELECT * FROM task_steps WHERE task_id = ? ORDER BY step_index ASC", (task_id,)
        ).fetchall()
        d["steps"] = [dict(s) for s in steps]
        return d

    def list_tasks(self, status: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?", (status, limit)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def recover_incomplete_tasks(self, reason: str = "backend_restart") -> int:
        """Mark unfinished tasks from a previous process as 'interrupted' without replaying them."""
        now = time.time()
        cur = self._conn.execute(
            """
            UPDATE tasks
               SET status = 'interrupted',
                   result_summary = COALESCE(NULLIF(result_summary, ''), ?),
                   finished_at = COALESCE(finished_at, ?)
             WHERE status IN ('pending', 'active', 'queued', 'running', 'cancelling', 'awaiting_confirm')
            """,
            (f"Interrupted ({reason})", now),
        )
        self._conn.commit()
        return int(cur.rowcount or 0)

    def discard_task(self, task_id: str) -> dict[str, Any]:
        """Mark an interrupted task as discarded (rejected if already completed/discarded)."""
        t = self.get_task(task_id)
        if not t:
            return {"ok": False, "status": "not_found"}
        if t["status"] == "discarded":
            return {"ok": False, "status": "already_discarded"}
        if t["status"] in ("completed", "failed"):
            return {"ok": False, "status": "already_completed"}
        self.update_task(task_id, status="discarded", result_summary="Discarded by user", finished_at=time.time())
        return {"ok": True, "task_id": task_id, "status": "discarded"}

    def build_resume_preview(self, task_id: str, desktop_window: str = "") -> dict[str, Any]:
        """Inspect persisted task & step history to produce an approval-gated resume preview."""
        t = self.get_task(task_id)
        if not t:
            return {"ok": False, "resume_available": False, "status": "not_found"}
        if t["status"] != "interrupted":
            return {
                "ok": False,
                "task_id": task_id,
                "status": t["status"],
                "resume_available": False,
                "reason": f"Task status '{t['status']}' is not eligible for resume",
            }
        steps = t.get("steps") or []
        verified_steps = [
            f"{s.get('action')}: {s.get('target') or ''}".strip(": ")
            for s in steps
            if s.get("status") == "completed"
        ]
        remaining_steps = [
            f"{s.get('action')}: {s.get('target') or ''}".strip(": ")
            for s in steps
            if s.get("status") != "completed"
        ] or [f"Continue remaining work for: {t['instruction']}"]
        preview_token = f"{task_id}:{desktop_window}:{len(verified_steps)}"
        return {
            "ok": True,
            "task_id": task_id,
            "status": t["status"],
            "resume_available": True,
            "verified_steps": verified_steps,
            "remaining_steps": remaining_steps,
            "requires_approval": True,
            "preview_token": preview_token,
        }

    def add_task_step(
        self,
        task_id: str,
        step_index: int,
        action: str,
        target: Optional[str],
        params: dict[str, Any],
        safety_verdict: str,
        status: str,
        result: Optional[str] = None,
        latency_ms: float = 0.0,
    ) -> str:
        step_id = f"step_{uuid.uuid4().hex[:10]}"
        self._conn.execute(
            """
            INSERT INTO task_steps (id, task_id, step_index, action, target, params, safety_verdict, status, result, latency_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (step_id, task_id, step_index, action, target, json.dumps(params), safety_verdict, status, result, latency_ms, time.time()),
        )
        self._conn.commit()
        return step_id

    def log_event(self, event_type: str, message: str, task_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        self._conn.execute(
            "INSERT INTO execution_logs (id, task_id, event_type, message, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (f"log_{uuid.uuid4().hex[:10]}", task_id, event_type, message, json.dumps(details or {}), time.time()),
        )
        self._conn.commit()

    def list_logs(self, limit: int = 200, task_id: Optional[str] = None) -> list[dict[str, Any]]:
        if task_id:
            rows = self._conn.execute(
                "SELECT * FROM execution_logs WHERE task_id = ? ORDER BY created_at DESC LIMIT ?", (task_id, limit)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM execution_logs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["details"] = json.loads(d["details"] or "{}")
            out.append(d)
        return out

    def clear_history(self) -> None:
        self._conn.execute("DELETE FROM execution_logs")
        self._conn.execute("DELETE FROM task_steps")
        self._conn.execute("DELETE FROM tasks")
        self._conn.commit()

    def create_conversation(self, title: str = "New Session") -> dict[str, Any]:
        cid = f"conv_{uuid.uuid4().hex[:10]}"
        now = time.time()
        self._conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (cid, title, now, now),
        )
        self._conn.commit()
        return {"id": cid, "title": title, "created_at": now, "updated_at": now}

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def rename_conversation(self, cid: str, title: str) -> None:
        self._conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (title, time.time(), cid),
        )
        self._conn.commit()

    def delete_conversation(self, cid: str) -> None:
        self._conn.execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
        self._conn.execute("DELETE FROM conversations WHERE id = ?", (cid,))
        self._conn.commit()

    def add_message(self, cid: str, role: str, content: str, metadata: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        mid = f"msg_{uuid.uuid4().hex[:10]}"
        now = time.time()
        self._conn.execute(
            "INSERT INTO messages (id, conversation_id, role, content, metadata, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (mid, cid, role, content, json.dumps(metadata or {}), now),
        )
        self._conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, cid))
        self._conn.commit()
        return {"id": mid, "conversation_id": cid, "role": role, "content": content, "metadata": metadata or {}, "created_at": now}

    def list_messages(self, cid: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC", (cid,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metadata"] = json.loads(d["metadata"] or "{}")
            out.append(d)
        return out

    def list_preferences(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM app_notes ORDER BY updated_at DESC").fetchall()
        return [dict(r) for r in rows]

    def set_preference(self, key: str, notes: str) -> None:
        self._conn.execute(
            "INSERT INTO app_notes (app_name, notes, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(app_name) DO UPDATE SET notes=excluded.notes, updated_at=excluded.updated_at",
            (key, notes, time.time()),
        )
        self._conn.commit()

    def delete_preference(self, key: str) -> None:
        self._conn.execute("DELETE FROM app_notes WHERE app_name = ?", (key,))
        self._conn.commit()

    def backup(self, dest_path: str) -> str:
        self._conn.commit()
        shutil.copy2(self.path, dest_path)
        return dest_path

    def restore(self, src_path: str) -> None:
        self._conn.close()
        shutil.copy2(src_path, self.path)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._migrate()

    # --- FTS5 Memory Store (§11 MVP) ---

    def add_memory_note(
        self,
        kind: str,
        content: str,
        retention_days: Optional[int] = 30,
    ) -> dict[str, Any]:
        nid = f"mem_{uuid.uuid4().hex[:10]}"
        now = time.time()
        expires_at = (now + retention_days * 86400.0) if (kind == "summary" and retention_days is not None) else None
        self._conn.execute(
            "INSERT INTO memory_notes (id, kind, content, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (nid, kind, content, now, expires_at),
        )
        self._conn.execute(
            "INSERT INTO memory_notes_fts (note_id, kind, content) VALUES (?, ?, ?)",
            (nid, kind, content),
        )
        self._conn.commit()
        return {"id": nid, "kind": kind, "content": content, "created_at": now, "expires_at": expires_at}

    def search_memory_notes(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        now = time.time()
        rows = self._conn.execute(
            """
            SELECT m.id, m.kind, m.content, m.created_at, m.expires_at
            FROM memory_notes_fts f
            JOIN memory_notes m ON m.id = f.note_id
            WHERE memory_notes_fts MATCH ? AND (m.expires_at IS NULL OR m.expires_at > ?)
            ORDER BY rank
            LIMIT ?
            """,
            (query, now, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_memory_note(self, note_id: str) -> None:
        self._conn.execute("DELETE FROM memory_notes WHERE id = ?", (note_id,))
        self._conn.execute("DELETE FROM memory_notes_fts WHERE note_id = ?", (note_id,))
        self._conn.commit()

    def purge_expired_memories(self) -> int:
        now = time.time()
        expired = self._conn.execute(
            "SELECT id FROM memory_notes WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        ).fetchall()
        for row in expired:
            self.delete_memory_note(row["id"])
        return len(expired)
