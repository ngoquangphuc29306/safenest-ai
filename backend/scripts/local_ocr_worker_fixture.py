"""Integration fixture: real merged PyMuPDF + explicit MOCK candidate, loopback stack only."""

from app.integrations.ai.adapter import MockAIAdapter
from app.integrations.ai.extraction_adapter import CandidateAssessment, ExtractionReviewAdapter
from app.schemas.reviews import OverallRiskLevelEnum
from app.services.extractions import DigitalPdfExtractor, ExtractionOrchestrator, ExtractionRouter


class NoRemoteOcr:
    def extract_page(self, *args):
        raise RuntimeError("Remote OCR forbidden in local fixture")


def local_pdf_extractor():
    return ExtractionOrchestrator(ExtractionRouter(DigitalPdfExtractor(40), NoRemoteOcr()))


def mock_candidate(extraction, context, *, regeneration):
    if extraction.metadata.provider != "pymupdf":
        raise ValueError("Unexpected local extraction provider")
    return CandidateAssessment(
        MockAIAdapter().analyze(context).candidate, False, OverallRiskLevelEnum.UNDETERMINED
    )


def main():
    try:
        from supabase import ClientOptions, create_client

        from app.core.review_config import ReviewSettings
        from app.integrations.supabase.contract_storage import ContractStorage
        from app.repositories.reviews import ReviewRepository
        from app.workers.contracts import ContractWorker
        from scripts.recover_pending_uploads import local_configuration

        url, key, _ = local_configuration(55321)
        client = create_client(
            url,
            key,
            options=ClientOptions(
                auto_refresh_token=False,
                persist_session=False,
                postgrest_client_timeout=10,
                storage_client_timeout=20,
            ),
        )
        worker = ContractWorker(
            ReviewRepository(client),
            ContractStorage(client),
            ExtractionReviewAdapter(local_pdf_extractor, mock_candidate),
            ReviewSettings.from_env(),
        )
        claimed = worker.review_once()
        print("Local OCR fixture: claimed=" + str(claimed).lower())
        return 0
    except Exception:
        print("Local OCR worker fixture failed; no provider details displayed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
