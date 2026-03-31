# main.py
from __future__ import annotations

import logging
from pathlib import Path

from application.pipelines.polling_pipeline import PollingPipeline
from config.logging_config import configure_logging
from config.settings import Settings
from infrastructure.document.pdf_page_splitter import PdfPageSplitter
from infrastructure.graph.mail_client import GraphMailClient
from infrastructure.graph.token_provider import GraphTokenProvider
from infrastructure.http.service2_http_client import Service2HttpClient
from infrastructure.http.service3_http_client import Service3HttpClient

logger = logging.getLogger(__name__)


def main() -> int:
    settings = Settings()
    configure_logging(Path(settings.log_dir), settings.log_level)

    logger.info("Arranque email-albaranes-ingestor")
    logger.info(
        "mailbox=%s poll=%ss source_folder=%s",
        settings.mailbox_address,
        settings.poll_interval_s,
        settings.source_folder,
    )
    logger.info(
        "timeouts graph=%ss service2=%ss service3=%ss",
        settings.graph_timeout_s,
        settings.service2_timeout_s,
        settings.service3_timeout_s,
    )

    token_provider = GraphTokenProvider(
        settings.graph_key,
        timeout_s=settings.graph_timeout_s,
    )
    mailbox = GraphMailClient(
        token_provider=token_provider,
        timeout_s=settings.graph_timeout_s,
    )
    extractor = Service2HttpClient(
        base_url=settings.service2_base_url,
        path=settings.service2_extract_path,
        timeout_s=settings.service2_timeout_s,
    )
    persistence = Service3HttpClient(
        base_url=settings.service3_base_url,
        path=settings.service3_persist_path,
        timeout_s=settings.service3_timeout_s,
    )

    PollingPipeline(
        mailbox=mailbox,
        extractor=extractor,
        persistence=persistence,
        pdf_splitter=PdfPageSplitter(),
    ).run_forever(settings)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
