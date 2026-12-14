from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "DB-GradeX"
    app_env: str = "dev"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"

    llm_provider: str = "qwen"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen3.6-plus"
    llm_analysis_model: str = "qwen-plus-latest"
    llm_grading_model: str = "qwen3.6-plus"
    llm_fast_model: str = "qwen-flash"
    llm_fallback_model: str = "qwen-flash"
    llm_timeout_seconds: float = 35.0
    llm_analysis_workers: int = 2
    llm_api_key: str = ""
    llm_api_keys: str = ""                                                
    deepseek_api_key: str = ""
    openai_api_key: str = ""
    qwen_api_key: str = ""

                                     
    mysql_enabled: bool = False
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "mygrades"

    data_dir: Path = Path("./data")
    artifacts_dir: Path = Path("./artifacts")

                                                                                     
                                                                        
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
