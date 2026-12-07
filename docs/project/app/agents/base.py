"""Agent 基类：统一记录执行耗时与状态，供前端链路图展示。"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any


class BaseAgent(ABC):
    name: str = "BaseAgent"
    description: str = ""

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = self._execute(context)
            elapsed = int((time.perf_counter() - started) * 1000)
            self._trace(context, "done", elapsed, result)
            return context
        except Exception as exc:  # noqa: BLE001
            elapsed = int((time.perf_counter() - started) * 1000)
            self._trace(context, "error", elapsed, {"error": str(exc)})
            context.setdefault("errors", []).append(
                {"agent": self.name, "error": str(exc)}
            )
            return context

    @abstractmethod
    def _execute(self, context: dict[str, Any]) -> dict[str, Any]:
        """子类实现。返回值用于生成 trace summary。"""

    def _trace(
        self,
        context: dict[str, Any],
        status: str,
        elapsed_ms: int,
        result: dict[str, Any],
    ) -> None:
        summary = result.get("summary", "") if isinstance(result, dict) else ""
        context.setdefault("_trace", []).append(
            {
                "agent": self.name,
                "status": status,
                "duration_ms": elapsed_ms,
                "summary": summary,
            }
        )

    def trace_retry(self, context: dict[str, Any], summary: str) -> None:
        """手动记录一次重试（编排器回退时调用）。"""
        context.setdefault("_trace", []).append(
            {
                "agent": self.name,
                "status": "retry",
                "duration_ms": 0,
                "summary": summary,
            }
        )
