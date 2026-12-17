"""应用配置：从项目根目录 .env 读取，不打印密钥。"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen3.7-plus"
    llm_model_cheap: str = "qwen3.8-flash"
    embed_model: str = "qwen3.7-text-embedding"
    model_timeout_seconds: float = 60.0


def get_settings() -> Settings:
    return Settings()
