"""Offline runner for Legal Parser evaluation; it performs no network or database access."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.schemas.legal_parser import GoldAnnotation, ParsedLegalDocument
from app.services.legal_parser import (
    AnnotationEvaluator,
    DraftAnnotationExporter,
    LegalHtmlParser,
    iter_fixture_sources,
    render_evaluation_markdown,
    write_json_artifact,
)


def parse_sources(input_directory: Path) -> list[ParsedLegalDocument]:
    parser = LegalHtmlParser()
    return [parser.parse(source) for source in iter_fixture_sources(input_directory)]


def write_predictions(documents: list[ParsedLegalDocument], output_directory: Path) -> None:
    for document in documents:
        write_json_artifact(output_directory / f"{document.source.document_id}.json", document)


def load_models(directory: Path, model_type: type[ParsedLegalDocument] | type[GoldAnnotation]):
    return [
        model_type.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline SAFENEST legal parser evaluation")
    subparsers = parser.add_subparsers(dest="command", required=True)
    parse_command = subparsers.add_parser("parse-fixtures")
    parse_command.add_argument("--input", type=Path, required=True)
    parse_command.add_argument("--output", type=Path, required=True)
    draft_command = subparsers.add_parser("export-drafts")
    draft_command.add_argument("--input", type=Path, required=True)
    draft_command.add_argument("--output", type=Path, required=True)
    evaluate_command = subparsers.add_parser("evaluate")
    evaluate_command.add_argument("--predictions", type=Path, required=True)
    evaluate_command.add_argument("--gold", type=Path, required=True)
    evaluate_command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "parse-fixtures":
        write_predictions(parse_sources(args.input), args.output)
        return
    if args.command == "export-drafts":
        exporter = DraftAnnotationExporter()
        for document in parse_sources(args.input):
            write_json_artifact(args.output / f"{document.source.document_id}.json", exporter.export(document))
        return
    predictions = load_models(args.predictions, ParsedLegalDocument)
    annotations = load_models(args.gold, GoldAnnotation)
    report = AnnotationEvaluator().evaluate(predictions, annotations)
    write_json_artifact(args.output / "evaluation_report.json", report)
    (args.output / "evaluation_report.md").parent.mkdir(parents=True, exist_ok=True)
    (args.output / "evaluation_report.md").write_text(render_evaluation_markdown(report), encoding="utf-8")


if __name__ == "__main__":
    main()
