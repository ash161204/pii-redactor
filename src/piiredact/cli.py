"""Command-line interface.

Four verbs, mirroring the four things a user actually does:

    piiredact redact   <doc>   redact a document and write the audit artifacts
    piiredact evaluate <doc>   score the system against ground truth, gate it
    piiredact ablate   <doc>   measure each architectural layer's contribution
    piiredact inspect  <doc>   show what would be redacted, change nothing

``--dry-run`` on ``redact`` is the enterprise-DLP convention: produce the
manifest and the metrics without writing a redacted file, so a compliance
officer can audit what *would* happen before anything is changed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import REPO_ROOT, load_settings
from .logging_setup import configure, get_logger

log = get_logger("cli")


def _banner(title: str) -> None:
    print(f"\n{title}")
    print("─" * max(len(title), 48))


def cmd_redact(args: argparse.Namespace) -> int:
    from .pipeline import RedactionPipeline
    from .pipeline.artifacts import write_artifacts

    overrides: dict = {}
    if args.no_llm:
        overrides["adjudicator"] = {"provider": "null"}
    if args.seed:
        overrides.setdefault("pseudonyms", {})["seed"] = args.seed
    if args.types:
        overrides["enabled_types"] = [t.strip().upper() for t in args.types.split(",")]
    if args.max_iterations is not None:
        overrides["loop"] = {"max_iterations": args.max_iterations}

    settings = load_settings(args.config, overrides=overrides or None)
    configure(args.log_level or settings.log_level, args.log_format or settings.log_format)

    source = Path(args.document).resolve()
    if not source.exists():
        print(f"error: no such file: {source}", file=sys.stderr)
        return 2

    output = (
        Path(args.output).resolve()
        if args.output
        else REPO_ROOT / "data" / "output" / f"redacted_{source.name}"
    )

    _banner("PII Redaction")
    print(f"Document : {source.name}")
    print(f"Config   : {settings.fingerprint}")
    print(f"Mode     : {'DRY RUN (no file written)' if args.dry_run else 'redact'}")

    pipeline = RedactionPipeline(settings, REPO_ROOT)
    print(f"Detectors: {', '.join(pipeline.registry.describe())}")
    print()

    result = pipeline.run(source, output, dry_run=args.dry_run)
    manifest = result.manifest

    _banner("Detections")
    for pii_type in sorted(settings.enabled_types, key=lambda t: t.value):
        count = manifest.type_counts.get(pii_type.value, 0)
        mark = "✓" if count else "·"
        note = "" if count else "   (none present — see negative-control tests)"
        print(f"  {mark} {pii_type.value:<12} {count:>6,}{note}")
    print(f"\n  Distinct entities : {len(result.entities):,}")
    print(f"  Occurrences       : {sum(manifest.type_counts.values()):,}")

    _banner("Verification")
    for record in manifest.iterations:
        print(f"  Iteration {record.iteration} ({record.duration_seconds:.1f}s)")
        for check in record.checks:
            if check.severity == "info":
                mark = "·"
            elif check.passed:
                mark = "✓"
            elif check.severity == "warning":
                mark = "!"
            else:
                mark = "✗"
            print(f"    {mark} {check.name:<24} {check.detail}")
        for repair in record.repairs_applied[:5]:
            print(f"    → repair: {repair}")

    _banner("Result")
    print(f"  {'ACCEPTED' if manifest.accepted else 'NOT ACCEPTED'}")
    print(f"  {manifest.acceptance_reason}")

    if not args.dry_run:
        written = write_artifacts(
            output, manifest, result.entities, result.accepted,
            result.rejected, settings,
        )
        print(f"\n  Output   : {output}")
        for name, path in written.items():
            print(f"  {name.capitalize():<9}: {path}")

    return 0 if manifest.accepted else 1


def cmd_evaluate(args: argparse.Namespace) -> int:
    from .evaluation import run as run_eval
    from .evaluation.report import render_report

    settings = load_settings(args.config)
    configure(args.log_level or "WARNING", args.log_format or "human")

    document = Path(args.document).resolve()
    report, violations = run_eval(
        document, REPO_ROOT,
        gt_path=Path(args.ground_truth) if args.ground_truth else None,
        split=args.split, match_mode=args.match_mode, settings=settings,
    )

    _banner(f"Evaluation — split={args.split}, matching={args.match_mode}")
    print(f"  Precision (micro) : {report.micro.precision:.4f}")
    print(f"  Recall    (micro) : {report.micro.recall:.4f}")
    print(f"  F1        (micro) : {report.micro.f1:.4f}")
    print(f"  F1        (macro) : {report.macro.f1:.4f}")
    print(f"  Accuracy  (token) : {report.accuracy:.4f}")
    print(f"  Character leak    : {report.character_leak_rate:.4f} "
          f"({report.leaked_characters:,}/{report.total_pii_characters:,} chars)")
    print(f"  Negative-ctrl FPR : {report.negative_control_fpr:.4f} "
          f"({report.counts['negative_controls']:,} controls)")

    _banner("Per category")
    print(f"  {'Type':<13}{'P':>8}{'R':>8}{'F1':>8}{'TP':>7}{'FP':>6}{'FN':>6}{'Sup':>7}")
    for pii_type, prf in sorted(report.per_type.items()):
        print(f"  {pii_type:<13}{prf.precision:>8.3f}{prf.recall:>8.3f}"
              f"{prf.f1:>8.3f}{prf.tp:>7}{prf.fp:>6}{prf.fn:>6}{prf.support:>7}")

    if report.entity_recall:
        _banner("Entity-level recall (distinct values found at least once)")
        for pii_type, value in sorted(report.entity_recall.items()):
            print(f"  {pii_type:<13}{value:>8.3f}")

    _banner("Quality gates")
    if violations:
        for violation in violations:
            print(f"  ✗ {violation}")
    else:
        print("  ✓ all gates passed")

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8"
        )
        print(f"\n  JSON written to {args.json_out}")

    if args.markdown_out:
        Path(args.markdown_out).write_text(
            render_report(report, violations, document.name), encoding="utf-8"
        )
        print(f"  Markdown written to {args.markdown_out}")

    return 1 if violations else 0


def cmd_ablate(args: argparse.Namespace) -> int:
    from .evaluation import ablate
    from .evaluation.report import render_ablation

    configure(args.log_level or "WARNING", args.log_format or "human")
    document = Path(args.document).resolve()

    _banner("Ablation — measuring each layer's contribution")
    print("  (each stage adds to the one above; the delta is that layer's value)\n")

    rows = ablate(document, REPO_ROOT, split=args.split, match_mode=args.match_mode)

    print(f"  {'Stage':<40}{'P':>8}{'R':>8}{'F1':>8}{'Leak':>8}{'NegFPR':>9}")
    for row in rows:
        print(f"  {row['stage']:<40}{row['precision']:>8.3f}{row['recall']:>8.3f}"
              f"{row['f1']:>8.3f}{row['leak_rate']:>8.3f}{row['neg_fpr']:>9.4f}")

    if args.markdown_out:
        Path(args.markdown_out).write_text(
            render_ablation(rows, document.name), encoding="utf-8"
        )
        print(f"\n  Markdown written to {args.markdown_out}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    """Show what would be redacted, grouped by category. Changes nothing."""
    from collections import Counter

    from .evaluation import predict
    from .ingestion.base import get_adapter

    settings = load_settings(args.config)
    configure(args.log_level or "WARNING", args.log_format or "human")

    document_path = Path(args.document).resolve()
    document = get_adapter(document_path).read(document_path)
    spans = predict(document, settings, REPO_ROOT)

    _banner(f"Inspection — {document_path.name}")
    print(f"  segments: {len(document.segments):,}   characters: {document.total_chars:,}")
    by_type = Counter(s.type for s in spans)
    for pii_type, count in sorted(by_type.items()):
        distinct = len({s.text.lower() for s in spans if s.type == pii_type})
        print(f"\n  {pii_type}  —  {count:,} occurrence(s), {distinct:,} distinct")
        common = Counter(s.text for s in spans if s.type == pii_type).most_common(args.top)
        for value, freq in common:
            preview = value if args.show_values else _mask(value)
            print(f"      {freq:>4}x  {preview[:78]}")
    if not args.show_values:
        print("\n  (values masked; pass --show-values to see them — this prints PII)")
    return 0


def _mask(value: str) -> str:
    import re

    return re.sub(r"\d", "#", value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="piiredact",
        description="Evaluation-first, self-verifying PII redaction for documents.",
    )
    parser.add_argument("--config", type=Path, default=None,
                        help="path to a YAML config (default: configs/default.yaml)")
    parser.add_argument("--log-level", default=None)
    parser.add_argument("--log-format", default=None, choices=["json", "human"])
    sub = parser.add_subparsers(dest="command", required=True)

    redact = sub.add_parser("redact", help="redact a document")
    redact.add_argument("document", type=Path)
    redact.add_argument("-o", "--output", type=Path, default=None)
    redact.add_argument("--dry-run", action="store_true",
                        help="analyse and report without writing a redacted file")
    redact.add_argument("--seed", default=None,
                        help="pseudonym seed (overrides config; also PII_PSEUDONYM_SEED)")
    redact.add_argument("--types", default=None,
                        help="comma-separated categories to redact, e.g. EMAIL,PHONE")
    redact.add_argument("--max-iterations", type=int, default=None)
    redact.add_argument("--no-llm", action="store_true",
                        help="force the deterministic-only path")
    redact.set_defaults(func=cmd_redact)

    evaluate = sub.add_parser("evaluate", help="score against ground truth")
    evaluate.add_argument("document", type=Path)
    evaluate.add_argument("--ground-truth", type=Path, default=None)
    evaluate.add_argument("--split", default="all", choices=["dev", "test", "all"])
    evaluate.add_argument("--match-mode", default="relaxed", choices=["strict", "relaxed"])
    evaluate.add_argument("--json-out", type=Path, default=None)
    evaluate.add_argument("--markdown-out", type=Path, default=None)
    evaluate.set_defaults(func=cmd_evaluate)

    ablation = sub.add_parser("ablate", help="measure each layer's contribution")
    ablation.add_argument("document", type=Path)
    ablation.add_argument("--split", default="all", choices=["dev", "test", "all"])
    ablation.add_argument("--match-mode", default="relaxed", choices=["strict", "relaxed"])
    ablation.add_argument("--markdown-out", type=Path, default=None)
    ablation.set_defaults(func=cmd_ablate)

    inspect = sub.add_parser("inspect", help="show what would be redacted")
    inspect.add_argument("document", type=Path)
    inspect.add_argument("--top", type=int, default=12)
    inspect.add_argument("--show-values", action="store_true")
    inspect.set_defaults(func=cmd_inspect)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        log.error("cli_failed", extra={"error": str(exc)})
        print(f"error: {exc}", file=sys.stderr)
        if args.log_level == "DEBUG":
            raise
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
