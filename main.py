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
from infrastructure.http.orchestrator_client import HttpOrchestratorClient

logger = logging.getLogger(__name__)


def main() -> int:
    settings = Settings()
    configure_logging(Path(settings.log_dir), settings.log_level)

    logger.info("Arranque email-albaranes-ingestor (modo orquestador sv7)")
    logger.info(
        "mailbox=%s poll=%ss source_folder=%s",
        settings.mailbox_address,
        settings.poll_interval_s,
        settings.source_folder,
    )
    logger.info(
        "timeouts graph=%ss sv7=%ss",
        settings.graph_timeout_s,
        settings.sv7_timeout_s,
    )
    logger.info("orchestrator=%s%s", settings.sv7_base_url, settings.sv7_path_email_received)

    # ----------------------------------------------------------- #
    # Microsoft Graph (lectura del buzón).
    # ----------------------------------------------------------- #
    token_provider = GraphTokenProvider(
        settings.graph_key,
        timeout_s=settings.graph_timeout_s,
    )
    mailbox = GraphMailClient(
        token_provider=token_provider,
        timeout_s=settings.graph_timeout_s,
    )

    # ----------------------------------------------------------- #
    # Orquestador (sv7) — ÚNICO downstream que conoce sv1.
    # Reemplaza los antiguos Service2HttpClient + Service3HttpClient.
    # ----------------------------------------------------------- #
    orchestrator = HttpOrchestratorClient(
        base_url=settings.sv7_base_url,
        path_email_received=settings.sv7_path_email_received,
        timeout_s=settings.sv7_timeout_s,
    )

    PollingPipeline(
        mailbox=mailbox,
        orchestrator=orchestrator,
        pdf_splitter=PdfPageSplitter(),
    ).run_forever(settings)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
