"""Snapshot-bound amendment mapping; resolution never consolidates or cites law."""

from __future__ import annotations

import re

from app.schemas.legal_activation import CorpusVerificationApproval, payload_hash
from app.schemas.legal_ingestion import IngestionItem
from app.schemas.legal_retrieval import AmendmentResolution


class AmendmentResolver:
    """Check amendment structure and provenance without assessing legal effect."""

    def __init__(self, approval: CorpusVerificationApproval, links: dict):
        if payload_hash(links) != approval.version_links_sha256 or links.get("policy") != "bundle_amendment_wins":
            raise ValueError("version link approval mismatch")
        self.approval = approval
        self.links = links

    def resolve(self, item: IngestionItem, document: dict,
                target_documents: dict[str, dict], *,
                requires_temporal_applicability: bool = False) -> AmendmentResolution:
        decision = item.request.activation_decision
        requirements = decision.amendment_bundle_requirements
        records = decision.amendment_resolution_records
        blockers = []
        bundle = []
        approved = {record.document_number: record for record in self.approval.documents}
        source_number = document.get("metadata", {}).get("document_number")
        source_record = approved.get(source_number)
        if not source_record or (
            document.get("document_id") != source_record.document_id
            or document.get("source_sha256") != source_record.source_sha256
            or document.get("canonical_sha256") != source_record.canonical_sha256
            or item.chunk.document_id != source_record.document_id
            or item.chunk.source_sha256 != source_record.source_sha256
            or decision.source_sha256 != source_record.source_sha256
        ):
            blockers.append("AMENDMENT_SOURCE_SNAPSHOT_MISMATCH")
        if (
            item.chunk.scope_id != decision.scope_id
            or item.chunk.scope_id not in document.get("scope_ids", [])
        ):
            blockers.append("AMENDMENT_SOURCE_SCOPE_MISMATCH")

        for requirement in requirements:
            if requirement.get("base_document") != source_number:
                blockers.append("AMENDMENT_SOURCE_SCOPE_MISMATCH")
            matching = [link for link in self.links["links"] if
                        link.get("base_document") == requirement.get("base_document")
                        and link.get("amendment_document") == requirement.get("amendment_document")
                        and any(mapping.get("amendment_article") == requirement.get("amendment_article")
                                and mapping.get("base_articles") == requirement.get("base_articles")
                                for mapping in link.get("article_map", []))]
            if not matching:
                blockers.append("VERSION_LINK_MISSING")
                continue
            if matching[0].get("effective_from") != requirement.get("effective_from"):
                blockers.append("AMENDMENT_EFFECTIVE_FROM_METADATA_MISMATCH")
            target_number = requirement["amendment_document"]
            self._check_target(target_number, approved, target_documents, blockers)
            bundle.append({"base_document": requirement["base_document"],
                           "base_articles": requirement["base_articles"],
                           "amendment_document": target_number,
                           "amendment_article": requirement["amendment_article"],
                           "effective_from": matching[0].get("effective_from"),
                           "source_sha256": source_record.source_sha256 if source_record else None,
                           "target_source_sha256": approved[target_number].source_sha256
                           if target_number in approved else None})

        for record in records:
            if record.get("status") != "RESOLVED_ARTICLE" or record.get("target_classification") != "TARGET_IN_CORPUS":
                blockers.append("AMENDMENT_TARGET_PARTIAL_OR_UNRESOLVED")
                continue
            instruction = record.get("source_instruction", "")
            instruction_node_id = record.get("instruction_node_id")
            instruction_node = document.get("node_index", {}).get(instruction_node_id, {})
            if (
                not instruction or instruction not in document.get("canonical_text", "")
                or not instruction_node
                or (instruction_node.get("scope_id") != item.chunk.scope_id
                    and instruction_node_id not in item.chunk.amendment_context_node_ids)
            ):
                blockers.append("AMENDMENT_INSTRUCTION_MISSING")
            sources = record.get("mapping_sources", [])
            effective_dates = [self._mapping_effective_from(source, record, item, source_number)
                               for source in sources]
            if not sources or any(value is None for value in effective_dates):
                blockers.append("VERSION_LINK_MISSING")
            for target_number in record.get("target_documents", []):
                self._check_target(target_number, approved, target_documents, blockers)
            if not record.get("target_documents") or not record.get("target_articles"):
                blockers.append("AMENDMENT_TARGET_PARTIAL_OR_UNRESOLVED")
            bundle.append({"instruction_node_id": record.get("instruction_node_id"),
                           "target_documents": record.get("target_documents", []),
                           "target_articles": record.get("target_articles", []),
                           "mapping_sources": sources,
                           "effective_from": sorted(set(value for value in effective_dates if value)),
                           "source_sha256": source_record.source_sha256 if source_record else None,
                           "target_source_sha256": {
                               number: approved[number].source_sha256
                               for number in record.get("target_documents", []) if number in approved
                           }})

        if not requirements and not records:
            blockers.append("AMENDMENT_RESOLUTION_MISSING")
        structural_blockers = [code for code in blockers
                               if code != "AMENDMENT_EFFECTIVE_FROM_METADATA_MISMATCH"]
        status = "structurally_resolved" if bundle and not structural_blockers else "partial" if bundle else "unresolved"
        if requires_temporal_applicability:
            blockers.append("APPLICABILITY_NOT_EVALUATED")
        # Corpus-level approval and mapping do not establish provision-level legal effect.
        blockers.append("AMENDMENT_CITATION_POLICY_UNRESOLVED")
        return AmendmentResolution(status=status, source_bundle=bundle,
                                   blocked_reason_codes=sorted(set(blockers)))

    def _check_target(self, number: str, approved: dict, documents: dict[str, dict],
                      blockers: list[str]) -> None:
        record = approved.get(number)
        target = documents.get(number)
        if not record or not target or (
            target.get("document_id") != record.document_id
            or target.get("source_sha256") != record.source_sha256
            or target.get("canonical_sha256") != record.canonical_sha256
            or target.get("metadata", {}).get("document_number") != number
        ):
            blockers.append("AMENDMENT_TARGET_SNAPSHOT_MISMATCH")

    def _mapping_effective_from(self, source: str, record: dict,
                                item: IngestionItem, source_number: str) -> str | None:
        match = re.fullmatch(
            r"version-links\.json#/links/(\d+)/article_map/(\d+)(?:/base_articles/(\d+))?",
            source,
        )
        if not match:
            return None
        try:
            # Parser indices are relative to links relevant to this document.
            relevant_links = [link for link in self.links["links"] if
                              source_number in (link.get("base_document"), link.get("amendment_document"))]
            link = relevant_links[int(match.group(1))]
            mapping = link["article_map"][int(match.group(2))]
            valid = (
                link["amendment_document"] == item.chunk.document_id
                and link["base_document"] in record["target_documents"]
                and mapping["amendment_article"] == item.chunk.article_number
                and set(record["target_articles"]) <= set(mapping["base_articles"])
            )
            if match.group(3) is not None:
                valid = valid and mapping["base_articles"][int(match.group(3))] in record["target_articles"]
            return link["effective_from"] if valid else None
        except (IndexError, KeyError, TypeError, ValueError):
            return None
