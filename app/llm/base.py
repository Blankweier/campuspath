"""LLM 抽象接口。"""
from __future__ import annotations

from typing import Any, Optional, Protocol


class LLMError(Exception):
    """LLM 调用失败。"""


class LLMClient(Protocol):
    def chat(
        self,
        messages: list[dict[str, str]],
        tools: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        """返回 {"content": str, "tool_calls": list | None}"""
        ...

    def embed(self, text: str) -> list[float]:
        ...
