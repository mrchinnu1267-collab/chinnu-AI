from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Optional

from ai_windows.providers.adapters import ProviderAdapter


QuestionKind = Literal["addressed_to_agent", "step_done", "needs_replan", "risk", "clarification"]


@dataclass
class DecisionResult:
    question: QuestionKind
    answer: bool | str | float
    reason: str
    backend: str


class DecisionEngine:
    """Separate decision subsystem with deterministic local fallback and AI structured output."""

    STOP_WORDS = re.compile(r"\b(stop|cancel|abort|halt|never\s*mind|pause)\b", re.I)
    RISKY_VERBS = re.compile(r"\b(delete|remove|pay|purchase|buy|send|publish|uninstall|format|shutdown)\b", re.I)

    async def decide(
        self,
        question: QuestionKind,
        context: dict[str, Any],
        adapter: Optional[ProviderAdapter] = None,
        model: Optional[str] = None,
    ) -> DecisionResult:
        # Local deterministic fallback always available
        if adapter is None or not model:
            return self._local_decide(question, context)

        prompt = (
            "You are the Decision Engine for AI WINDOWS. Return ONLY valid JSON with keys: "
            '{"answer": <boolean|string|number>, "reason": "<short reason>"}.\n'
            f"Question: {question}\n"
            f"Context: {json.dumps(context, default=str)}"
        )
        try:
            raw = await adapter.chat_completion(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                json_mode=True,
            )
            parsed = json.loads(raw)
            return DecisionResult(
                question=question,
                answer=parsed.get("answer", False),
                reason=str(parsed.get("reason", "Model decision")),
                backend=f"{adapter.provider_id}:{model}",
            )
        except Exception:
            return self._local_decide(question, context)

    def _local_decide(self, question: QuestionKind, context: dict[str, Any]) -> DecisionResult:
        text = str(context.get("instruction", "") or context.get("transcript", ""))
        if question == "addressed_to_agent":
            if self.STOP_WORDS.search(text):
                return DecisionResult(question, True, "Stop/control phrase detected", "local")
            return DecisionResult(question, len(text.strip()) > 1, "Non-empty instruction", "local")

        if question == "risk":
            if self.RISKY_VERBS.search(text):
                return DecisionResult(question, 0.9, "High-impact verb detected", "local")
            return DecisionResult(question, 0.1, "Low-risk local heuristic", "local")

        if question == "step_done":
            changed = bool(context.get("screen_changed", False))
            return DecisionResult(question, changed, "Screen state changed" if changed else "Screen unchanged", "local")

        if question == "needs_replan":
            err = bool(context.get("last_error"))
            return DecisionResult(question, err, "Replanning due to error" if err else "Plan still valid", "local")

        if question == "clarification":
            ambiguous = len(text.strip().split()) <= 1
            return DecisionResult(question, ambiguous, "Single-word instruction may need clarification" if ambiguous else "Clear instruction", "local")

        return DecisionResult(question, False, "Default fallback", "local")
