-- Apply after 0002 as database owner. This migration stores only private extraction metadata.
BEGIN;

CREATE TABLE public.contract_extractions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_id uuid NOT NULL REFERENCES public.contracts(id) ON DELETE CASCADE,
    review_id uuid NULL,
    extractor_type text NOT NULL,
    status text NOT NULL,
    page_count integer NULL CHECK (page_count IS NULL OR page_count > 0),
    quality_score numeric NULL,
    extracted_text_path text NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX contract_extractions_contract_created_idx
    ON public.contract_extractions (contract_id, created_at DESC);

ALTER TABLE public.contract_extractions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.contract_extractions FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, DELETE ON public.contract_extractions TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
