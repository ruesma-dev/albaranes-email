# config/settings.py
from __future__ import annotations

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    mailbox_address: str = Field("dev@ruesma.es", alias="MAILBOX_ADDRESS")
    graph_key: str = Field(..., alias="GRAPH_KEY")
    source_folder: str = Field("inbox", alias="SOURCE_FOLDER")
    folder_procesados: str = Field("Procesados", alias="FOLDER_PROCESADOS")
    folder_errores: str = Field("Errores", alias="FOLDER_ERRORES")
    poll_interval_s: int = Field(60, alias="POLL_INTERVAL_S")
    max_emails: int = Field(10, alias="MAX_EMAILS")
    max_attachment_mb: int = Field(25, alias="MAX_ATTACHMENT_MB")
    service2_base_url: str = Field(
        "http://127.0.0.1:8000",
        alias="SERVICE2_BASE_URL",
    )
    service2_extract_path: str = Field(
        "/v1/albaranes/extract",
        alias="SERVICE2_EXTRACT_PATH",
    )
    service3_base_url: str = Field(
        "http://127.0.0.1:8001",
        alias="SERVICE3_BASE_URL",
    )
    service3_persist_path: str = Field(
        "/v1/albaranes/persist",
        alias="SERVICE3_PERSIST_PATH",
    )

    graph_timeout_s: int = Field(
        60,
        validation_alias=AliasChoices("GRAPH_TIMEOUT_S", "HTTP_TIMEOUT_S"),
    )
    service2_timeout_s: int = Field(300, alias="SERVICE2_TIMEOUT_S")
    service3_timeout_s: int = Field(
        120,
        validation_alias=AliasChoices("SERVICE3_TIMEOUT_S", "HTTP_TIMEOUT_S"),
    )

    log_level: str = Field("INFO", alias="LOG_LEVEL")
    log_dir: str = Field("logs", alias="LOG_DIR")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
