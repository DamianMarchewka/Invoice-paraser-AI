"""Measure the accuracy of the parser on a set of synthetic invoices with known contents.

The dataset directory holds `manifest.jsonl` and the PDF files it lists. It is only read.
The deterministic rules are measured by default and nothing leaves the computer. With
`--engine llm` nothing is sent unless every row is marked synthetic and matches its sha256.

Usage: python scripts/evaluate_parser.py DATASET_DIR [--engine rules|llm] [--runs N]
       [--dry-run] [--out FILE]
"""

import argparse
import asyncio
import hashlib
import json
import logging
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from enum import StrEnum
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.schemas import CanonicalInvoice, DocumentStatus
from app.services.extraction.document import load_document
from app.services.extraction.errors import LLMExtractionError, PDFExtractionError
from app.services.extraction.llm_fallback import parse_with_llm
from app.services.extraction.pdf_text import extract_text
from app.services.extraction.rules.parser import parse_layout
from app.services.validation.validator import validate_invoice

MAX_PARALLEL_DOCUMENTS = 4
MIN_NAME_SIMILARITY = 0.6
# Not read from the document, so there is nothing to compare them with.
NOT_SCORED = {"status", "validation_warnings", "computed_fields", "annex15_goods"}
# Always filled in the ground truth and equal to the defaults of the code, so scored apart.
ALWAYS_FILLED = ("calculation_mode", "currency")
# A wrong value of any other field must not stay unnoticed: it changes what gets booked.
DESCRIPTIVE = ("name", "address", "unit", "payment_method", "reason")
# Lists and the field used to pair their elements.
LIST_KEYS = {
    "line_items": "name",
    "vat_summary": "vat_rate",
    "correction.corrected_invoices": "invoice_number",
}


class DatasetError(Exception):
    """The dataset does not meet the conditions for sending it to the LLM."""


class Outcome(StrEnum):
    CORRECT = "correct"
    WRONG = "wrong"
    MISSING = "missing"
    INVENTED = "invented"
    BOTH_NULL = "both_null"


@dataclass(frozen=True)
class Sample:
    document_id: str
    template: str
    pdf: bytes
    truth: CanonicalInvoice


@dataclass(frozen=True)
class Parsed:
    invoice: CanonicalInvoice
    warnings: list[str]
    """Problems reported while reading the document."""


@dataclass(frozen=True)
class Result:
    field: str
    outcome: Outcome
    expected: str | None
    actual: str | None


def load_dataset(directory: Path) -> list[Sample]:
    """Read and verify all rows. The returned bytes are exactly the verified ones.

    Raises:
        DatasetError: lists every row that is not synthetic or does not match its file.
    """
    root = directory.resolve()
    lines = (root / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    samples: list[Sample] = []
    problems: list[str] = []

    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("synthetic") is not True:
            problems.append(f"row {number}: synthetic is not true")
            continue
        path = (root / row["file"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            problems.append(f"row {number}: the file is missing or outside the dataset")
            continue
        pdf = path.read_bytes()
        if hashlib.sha256(pdf).hexdigest() != row.get("sha256"):
            problems.append(f"row {number}: sha256 does not match")
            continue
        truth = CanonicalInvoice.model_validate(row["ground_truth"])
        samples.append(Sample(row["document_id"], row.get("template_name", "?"), pdf, truth))

    if problems or not samples:
        raise DatasetError("\n".join(problems) or "the manifest is empty")
    return samples


def compare(truth: CanonicalInvoice, actual: CanonicalInvoice | None) -> list[Result]:
    """Compare every scored field. A document that could not be parsed counts as all null."""
    expected_data = truth.model_dump(exclude=NOT_SCORED)
    actual_data = {} if actual is None else actual.model_dump(exclude=NOT_SCORED)
    return list(_compare_value("", expected_data, actual_data))


def _compare_value(path: str, expected: Any, actual: Any) -> Iterable[Result]:
    if path in LIST_KEYS:
        for first, second in _pair(expected or [], actual or [], LIST_KEYS[path]):
            yield from _compare_value(f"{path}[]", first, second)
    elif isinstance(expected, dict) or isinstance(actual, dict):
        expected, actual = expected or {}, actual or {}
        for name in dict.fromkeys([*expected, *actual]):
            child = f"{path}.{name}" if path else name
            yield from _compare_value(child, expected.get(name), actual.get(name))
    elif path in LIST_KEYS or path == "correction":
        return
    else:
        yield Result(path, _outcome(path, expected, actual), _show(expected), _show(actual))


def _pair(
    expected: list[dict[str, Any]], actual: list[dict[str, Any]], key: str
) -> list[tuple[dict[str, Any] | None, dict[str, Any] | None]]:
    """Pair the most similar elements first; equal other fields break ties."""
    candidates = []
    for i, first in enumerate(expected):
        for j, second in enumerate(actual):
            similarity = SequenceMatcher(
                None, _normalize(key, first[key]), _normalize(key, second[key])
            ).ratio()
            if similarity >= MIN_NAME_SIMILARITY:
                equal = sum(first[name] == second.get(name) for name in first)
                candidates.append((similarity, equal, -i, -j))

    pairs: dict[int, int] = {}
    for _, _, i, j in sorted(candidates, reverse=True):
        if -i not in pairs and -j not in pairs.values():
            pairs[-i] = -j

    result: list[tuple[dict[str, Any] | None, dict[str, Any] | None]] = [
        (item, actual[pairs[i]] if i in pairs else None) for i, item in enumerate(expected)
    ]
    result += [(None, item) for j, item in enumerate(actual) if j not in pairs.values()]
    return result


def _normalize(path: str, value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if path.endswith("address"):
        value = re.sub(r"[^\w\s/]", " ", value)
    return " ".join(value.split())


def _outcome(path: str, expected: Any, actual: Any) -> Outcome:
    if expected is None:
        return Outcome.BOTH_NULL if actual is None else Outcome.INVENTED
    if actual is None:
        return Outcome.MISSING
    same = _normalize(path, expected) == _normalize(path, actual)
    return Outcome.CORRECT if same else Outcome.WRONG


def _show(value: Any) -> str | None:
    return None if value is None else str(value)


def is_critical(field: str) -> bool:
    """True for amounts, dates, numbers, tax IDs, accounts and anything else that is booked."""
    return field.rsplit(".", 1)[-1] not in DESCRIPTIVE


def format_table(results: list[Result], group: Callable[[Result], str]) -> str:
    """Accuracy counts only fields that have a value in the ground truth."""
    counts: dict[str, Counter[Outcome]] = {}
    for result in results:
        counts.setdefault(group(result), Counter())[result.outcome] += 1

    header = (
        f"{'field':<34}{'values':>7}{'ok':>6}{'wrong':>7}{'miss':>6}{'made up':>9}{'null ok':>9}"
    )
    rows = [f"{header}{'accuracy':>10}"]
    for name, count in counts.items():
        values = count[Outcome.CORRECT] + count[Outcome.WRONG] + count[Outcome.MISSING]
        accuracy = f"{count[Outcome.CORRECT] / values:.1%}" if values else "-"
        rows.append(
            f"{name:<34}{values:>7}{count[Outcome.CORRECT]:>6}{count[Outcome.WRONG]:>7}"
            f"{count[Outcome.MISSING]:>6}{count[Outcome.INVENTED]:>9}"
            f"{count[Outcome.BOTH_NULL]:>9}{accuracy:>10}"
        )
    return "\n".join(rows)


class RequestCounter(logging.Handler):
    """Count HTTP requests logged by the client library, including its own retries."""

    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    def emit(self, record: logging.LogRecord) -> None:
        self.count += record.getMessage().startswith("HTTP Request:")


async def parse_sample(
    sample: Sample, directory: Path, limit: asyncio.Semaphore, engine: str
) -> Parsed | str:
    """Return the parsed invoice or the name of the error."""
    path = directory / f"{hashlib.sha256(sample.pdf).hexdigest()}.pdf"
    path.write_bytes(sample.pdf)
    async with limit:
        try:
            if engine == "rules":
                return Parsed(*parse_layout(load_document(path)))
            return Parsed(await parse_with_llm(extract_text(path)), [])
        except (PDFExtractionError, LLMExtractionError) as error:
            return type(error).__name__


async def parse_all(samples: list[Sample], runs: int, engine: str) -> list[list[Parsed | str]]:
    limit = asyncio.Semaphore(MAX_PARALLEL_DOCUMENTS)
    with tempfile.TemporaryDirectory() as directory:
        return [
            await asyncio.gather(
                *(parse_sample(s, Path(directory), limit, engine) for s in samples)
            )
            for _ in range(runs)
        ]


def report(samples: list[Sample], runs: list[list[Parsed | str]]) -> dict[str, Any]:
    """Print the report and return it as data."""
    scored: list[Result] = []
    separate: list[Result] = []
    by_template: list[tuple[str, Result]] = []
    mismatches: Counter[tuple[str, str, str, str | None, str | None]] = Counter()
    documents: list[dict[str, Any]] = []

    for number, outputs in enumerate(runs, start=1):
        for sample, output in zip(samples, outputs, strict=True):
            parsed = None if isinstance(output, str) else output
            invoice = None if parsed is None else parsed.invoice
            wrong_critical = False
            for result in compare(sample.truth, invoice):
                if result.outcome not in (Outcome.CORRECT, Outcome.BOTH_NULL):
                    wrong_critical |= is_critical(result.field)
                if result.field in ALWAYS_FILLED:
                    separate.append(result)
                    continue
                scored.append(result)
                by_template.append((sample.template, result))
                if result.outcome not in (Outcome.CORRECT, Outcome.BOTH_NULL):
                    key = (sample.document_id[:8], result.field, result.outcome.value)
                    mismatches[(*key, result.expected, result.actual)] += 1

            validated = (
                None if parsed is None else validate_invoice(parsed.invoice, parsed.warnings)
            )
            is_valid = validated is not None and validated.status is DocumentStatus.VALID
            documents.append(
                {
                    "run": number,
                    "document_id": sample.document_id,
                    "template": sample.template,
                    "error": output if isinstance(output, str) else None,
                    "annex15_goods": None if invoice is None else invoice.annex15_goods,
                    "status": None if validated is None else validated.status.value,
                    "warnings": [] if validated is None else validated.validation_warnings,
                    "valid_but_wrong": is_valid and wrong_critical,
                }
            )

    print(f"Documents: {len(samples)}, runs: {len(runs)}")
    print("\n=== Fields ===")
    print(format_table(scored, lambda result: result.field))
    print(format_table(scored, lambda result: "ALL").splitlines()[1])
    print("\n=== Always filled in the ground truth (not part of ALL) ===")
    print(format_table(separate, lambda result: result.field))
    print("\n=== By template ===")
    templates = {id(result): template for template, result in by_template}
    print(format_table(scored, lambda result: templates[id(result)]))
    print("\n=== annex15_goods (no ground truth) ===")
    print(dict(Counter(str(document["annex15_goods"]) for document in documents)))
    print("\n=== Validation ===")
    print("status:", dict(Counter(str(document["status"]) for document in documents)))
    print("errors:", dict(Counter(d["error"] for d in documents if d["error"])))
    silent = [d["document_id"][:8] for d in documents if d["valid_but_wrong"]]
    print(f"VALID with a wrong amount, date, tax ID or account: {len(silent)}", *silent)
    for warning, count in Counter(w for d in documents for w in d["warnings"]).most_common():
        print(f"{count:>4}  {warning}")
    print("\n=== Mismatches (document, field, outcome, expected, actual) ===")
    for (document, field, outcome, expected, actual), count in sorted(
        mismatches.items(), key=lambda item: (item[0][1], item[0][0])
    ):
        print(f"{count}x {document} {field} {outcome}: {expected!r} -> {actual!r}")

    return {"documents": documents, "results": [asdict(result) for result in scored + separate]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the invoice parser.")
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--engine", choices=("rules", "llm"), default="rules")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true", help="only verify the dataset")
    parser.add_argument("--out", type=Path, help="write the results as JSON")
    args = parser.parse_args(argv)

    if args.out and args.out.resolve().is_relative_to(args.dataset.resolve()):
        print("Error: --out must be outside the dataset directory.")
        return 1
    try:
        samples = load_dataset(args.dataset)
    except (DatasetError, OSError, ValueError, KeyError) as error:
        print(f"Error: the dataset was not evaluated.\n{error}")
        return 1
    print(f"Verified {len(samples)} synthetic documents.")
    if args.dry_run:
        return 0

    counter = RequestCounter()
    http_logger = logging.getLogger("httpx2")
    http_logger.addHandler(counter)
    http_logger.setLevel(logging.INFO)
    try:
        runs = asyncio.run(parse_all(samples, args.runs, args.engine))
    finally:
        http_logger.removeHandler(counter)

    print(f"Engine: {args.engine}")
    data = report(samples, runs)
    if args.engine == "llm":
        print(f"\nAPI requests: {counter.count}")
    if args.out:
        args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
