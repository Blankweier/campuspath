"""全局配置：从环境变量读取，无外部依赖。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


class Config:
    """运行配置。所有项都有安全默认值，保证开箱即用。"""

    # 华为云 MaaS（OpenAI 兼容接口）。留空则自动降级为本地规则引擎。
    MAAS_BASE_URL: str = _env("MAAS_BASE_URL", "")
    MAAS_API_KEY: str = _env("MAAS_API_KEY", "")
    MAAS_MODEL: str = _env("MAAS_MODEL", "deepseek-v3")

    # 数据库文件路径
    DB_PATH: str = _env("DB_PATH", str(BASE_DIR / "campuspath.db"))

    # 知识库原始文档目录
    KB_DIR: str = _env("KB_DIR", str(BASE_DIR / "kb_docs"))

    # 静态资源目录
    STATIC_DIR: str = str(BASE_DIR / "static")

    PORT: int = int(_env("PORT", "8000"))
    HOST: str = _env("HOST", "127.0.0.1")

    VERSION: str = "1.0.0"

    @property
    def LLM_MODE(self) -> str:
        """有 key 走真实模型，没有就降级。降级模式保证离线可完整演示。"""
        return "llm" if (self.MAAS_API_KEY and self.MAAS_BASE_URL) else "fallback"


config = Config()
