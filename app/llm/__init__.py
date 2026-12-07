"""LLM 工厂：有 key 走真实模型，无 key 自动降级。"""
from __future__ import annotations

import logging
from functools import lru_cache

from ..config import config
from .base import LLMClient, LLMError
from .maas import MaaSClient
from .rule_engine import RuleEngineClient

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_llm() -> LLMClient:
    if config.LLM_MODE == "llm":
        logger.info("LLM 模式：华为云 MaaS（%s）", config.MAAS_MODEL)
        return MaaSClient()
    logger.warning("未检测到 MAAS_API_KEY，已启用本地规则引擎降级模式")
    return RuleEngineClient()


def llm_mode() -> str:
    return config.LLM_MODE


__all__ = ["get_llm", "llm_mode", "LLMClient", "LLMError"]
