"""华为云 MaaS 客户端（OpenAI 兼容接口）。"""
from __future__ import annotations

from typing import Any, Optional

import httpx

from ..config import config
from .base import LLMError


class MaaSClient:
    """走华为云 MaaS 的 OpenAI 兼容接口。"""

    def __init__(self) -> None:
        self.base_url = config.MAAS_BASE_URL.rstrip("/")
        self.api_key = config.MAAS_API_KEY
        self.model = config.MAAS_MODEL
        self.timeout = 60.0

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def chat(
        self,
        messages: list[dict[str, str]],
        tools: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.3,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        url = f"{self.base_url}/v1/chat/completions"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise LLMError(f"LLM 请求超时（{self.timeout}s）：{exc}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM 网络异常：{exc}") from exc

        if resp.status_code == 401:
            raise LLMError("LLM 认证失败（401），请检查 MAAS_API_KEY")
        if resp.status_code >= 400:
            raise LLMError(f"LLM 返回错误 {resp.status_code}：{resp.text[:300]}")

        try:
            data = resp.json()
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"LLM 响应格式异常：{resp.text[:300]}") from exc

        return {
            "content": message.get("content") or "",
            "tool_calls": message.get("tool_calls"),
        }

    def embed(self, text: str) -> list[float]:
        url = f"{self.base_url}/v1/embeddings"
        payload = {"model": self.model, "input": text}
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
            resp.raise_for_status()
            return resp.json()["data"][0]["embedding"]
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"Embedding 失败：{exc}") from exc
