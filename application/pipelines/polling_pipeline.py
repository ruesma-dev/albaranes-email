# application/pipelines/polling_pipeline.py
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

import httpx

from config.settings import Settings
from domain.models.email_models import EmailAttachment, EmailMessage
from domain.ports.extraction_client import ExtractionClient
from domain.ports.mailbox_client import MailboxClient
from domain.ports.persistence_client import PersistenceClient
from infrastructure.document.pdf_page_splitter import PdfPageSplitter, PreparedDocument
from infrastructure.graph.token_provider import GraphTokenTransientError

logger = logging.getLogger(__name__)

SUPPORTED_EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}


@dataclass(frozen=True)
class PollingPipeline:
    mailbox: MailboxClient
    extractor: ExtractionClient
    persistence: PersistenceClient
    pdf_splitter: PdfPageSplitter

    def run_forever(self, settings: Settings) -> None:
        processed_id, errors_id = self._bootstrap_with_retry(settings)
        while True:
            try:
                self._run_once(settings, processed_id, errors_id)
            except (httpx.HTTPError, GraphTokenTransientError) as exc:
                logger.warning(
                    "Fallo transitorio de red/Graph (se continuará): %s",
                    exc,
                )
            except Exception:
                logger.exception("Fallo en ciclo (se continuará).")
            time.sleep(settings.poll_interval_s)

    def _bootstrap_with_retry(self, settings: Settings) -> Tuple[str, str]:
        mailbox = settings.mailbox_address
        sleep_s = min(15, max(3, settings.poll_interval_s // 4))
        while True:
            try:
                self.mailbox.assert_folder_accessible(
                    mailbox,
                    settings.source_folder,
                )
                processed_id = self.mailbox.ensure_folder(
                    mailbox,
                    settings.folder_procesados,
                )
                errors_id = self.mailbox.ensure_folder(
                    mailbox,
                    settings.folder_errores,
                )
                logger.info(
                    "Folders OK. processed_id=%s errors_id=%s",
                    processed_id,
                    errors_id,
                )
                return processed_id, errors_id
            except (httpx.HTTPError, GraphTokenTransientError) as exc:
                logger.warning(
                    "Bootstrap Graph falló (transitorio). Reintentando: %s",
                    exc,
                )
                time.sleep(sleep_s)
            except Exception:
                logger.exception(
                    "Bootstrap Graph falló (no recuperable). Abortando."
                )
                raise

    @staticmethod
    def _is_supported_filename(filename: str) -> bool:
        lower = filename.lower().strip()
        return any(lower.endswith(ext) for ext in SUPPORTED_EXTS)

    @staticmethod
    def _is_file_attachment(attachment: EmailAttachment) -> bool:
        if not attachment.odata_type:
            return True
        return "fileAttachment" in attachment.odata_type

    @staticmethod
    def _build_context(
        message: EmailMessage,
        attachment: EmailAttachment,
        original_file_bytes: bytes,
        prepared_document: PreparedDocument,
    ) -> Dict[str, Any]:
        attachment_sha256 = hashlib.sha256(original_file_bytes).hexdigest()
        document_sha256 = hashlib.sha256(prepared_document.file_bytes).hexdigest()
        return {
            "email": {
                "id": message.id,
                "subject": message.subject,
                "sender": message.sender,
                "receivedDateTime": message.received_datetime,
            },
            "attachment": {
                "id": attachment.id,
                "name": attachment.name,
                "contentType": attachment.content_type,
                "size": attachment.size,
                "sha256": attachment_sha256,
                "page_number": prepared_document.page_number,
                "page_count": prepared_document.page_count,
                "was_split": prepared_document.was_split,
            },
            "document": {
                "filename": prepared_document.filename,
                "mime_type": prepared_document.mime_type,
                "sha256": document_sha256,
                "page_number": prepared_document.page_number,
                "page_count": prepared_document.page_count,
                "was_split": prepared_document.was_split,
                "source_attachment_filename": attachment.name,
                "source_attachment_mime_type": attachment.content_type,
                "source_attachment_sha256": attachment_sha256,
            },
        }

    def _run_once(
        self,
        settings: Settings,
        processed_id: str,
        errors_id: str,
    ) -> None:
        mailbox = settings.mailbox_address
        messages = self.mailbox.list_unread_with_attachments(
            mailbox=mailbox,
            folder=settings.source_folder,
            top=settings.max_emails,
        )
        logger.info("Ciclo: emails candidatos=%s", len(messages))

        for message in messages:
            ok_email = True
            list_attachments_failed = False
            logger.info(
                "Email id=%s subject=%s",
                message.id,
                message.subject,
            )

            try:
                attachments = self.mailbox.list_attachments(mailbox, message.id)
            except Exception as exc:
                logger.exception(
                    "No se pudieron listar adjuntos. id=%s err=%s",
                    message.id,
                    exc,
                )
                attachments = []
                ok_email = False
                list_attachments_failed = True

            relevant: List[EmailAttachment] = []
            for attachment in attachments:
                if attachment.is_inline:
                    continue
                if not self._is_file_attachment(attachment):
                    continue
                if not self._is_supported_filename(attachment.name):
                    continue

                size_mb = attachment.size / (1024 * 1024)
                if size_mb > settings.max_attachment_mb:
                    logger.warning(
                        "Adjunto demasiado grande, email irá a errores. %s "
                        "(%.2f MB)",
                        attachment.name,
                        size_mb,
                    )
                    ok_email = False
                    continue

                relevant.append(attachment)

            if not relevant and ok_email:
                logger.warning(
                    "Email sin adjuntos relevantes. id=%s",
                    message.id,
                )
                ok_email = False

            for attachment in relevant:
                if not ok_email:
                    break

                try:
                    attachment_bytes = self.mailbox.download_attachment_value(
                        mailbox,
                        message.id,
                        attachment.id,
                    )
                    prepared_documents = self.pdf_splitter.split(
                        filename=attachment.name,
                        mime_type=attachment.content_type,
                        file_bytes=attachment_bytes,
                    )
                    logger.info(
                        "Adjunto preparado. file=%s documentos=%s",
                        attachment.name,
                        len(prepared_documents),
                    )

                    for prepared in prepared_documents:
                        context = self._build_context(
                            message,
                            attachment,
                            attachment_bytes,
                            prepared,
                        )
                        logger.info(
                            "Procesando documento lógico. file=%s page=%s/%s split=%s",
                            prepared.filename,
                            prepared.page_number,
                            prepared.page_count,
                            prepared.was_split,
                        )

                        envelope = self.extractor.extract(
                            filename=prepared.filename,
                            mime_type=prepared.mime_type,
                            file_bytes=prepared.file_bytes,
                        )

                        result = self.persistence.persist(
                            filename=prepared.filename,
                            mime_type=prepared.mime_type,
                            file_bytes=prepared.file_bytes,
                            extraction_envelope=envelope,
                            context=context,
                        )
                        if not bool(result.get("ok")):
                            raise RuntimeError(
                                f"Servicio3 devolvió ok=false: {result}"
                            )

                        logger.info(
                            "Documento lógico OK -> persistido. file=%s | page=%s/%s | document_id=%s",
                            prepared.filename,
                            prepared.page_number,
                            prepared.page_count,
                            result.get("document_id"),
                        )
                except Exception as exc:
                    ok_email = False
                    logger.exception(
                        "Fallo adjunto. email=%s att=%s err=%s",
                        message.id,
                        attachment.name,
                        exc,
                    )

            try:
                if ok_email:
                    self.mailbox.move_message(
                        mailbox,
                        message.id,
                        processed_id,
                    )
                    logger.info(
                        "Email movido a PROCESADOS. id=%s",
                        message.id,
                    )
                else:
                    self.mailbox.move_message(
                        mailbox,
                        message.id,
                        errors_id,
                    )
                    if list_attachments_failed:
                        logger.info(
                            "Email movido a ERRORES "
                            "(fallo listando adjuntos). id=%s",
                            message.id,
                        )
                    else:
                        logger.info(
                            "Email movido a ERRORES. id=%s",
                            message.id,
                        )
            except Exception:
                logger.exception("No se pudo mover email. id=%s", message.id)
