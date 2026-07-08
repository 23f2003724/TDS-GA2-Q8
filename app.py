from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Iterable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator


app = FastAPI(
    title="Invoice Extraction API",
    description="Deterministic invoice field extraction for IIT Madras TDS GA.",
    version="1.0.0",
)


CURRENCY_CODES = ("USD", "EUR", "GBP")
CURRENCY_PATTERN = r"(?:USD|EUR|GBP)"
SYMBOL_TO_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}

NUMBER_PATTERN = r"(?<![\d])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d])"

VENDOR_LABELS = (
    r"vendor(?:\s+name)?",
    r"supplier(?:\s+name)?",
    r"issued\s+by",
    r"bill\s+from",
    r"company(?:\s+name)?",
    r"from",
)

AMOUNT_LABELS = (
    r"total\s+due",
    r"amount\s+due",
    r"grand\s+total",
    r"invoice\s+total",
    r"balance\s+due",
    r"payable",
    r"total",
)

FIELD_STOP_LABELS = (
    r"total\s+due",
    r"amount\s+due",
    r"grand\s+total",
    r"invoice\s+total",
    r"balance\s+due",
    r"payable",
    r"subtotal",
    r"tax",
    r"total",
    r"due\s+date",
    r"invoice\s+date",
    r"date",
    r"currency",
    r"invoice\s*(?:number|no\.?|#)",
    r"bill\s+to",
    r"ship\s+to",
)

DATE_LABELS = (
    r"due\s+date",
    r"invoice\s+date",
    r"issued\s+date",
    r"issued\s+on",
    r"billing\s+date",
    r"date",
)

MONTH_NAMES = (
    "Jan(?:uary)?",
    "Feb(?:ruary)?",
    "Mar(?:ch)?",
    "Apr(?:il)?",
    "May",
    "Jun(?:e)?",
    "Jul(?:y)?",
    "Aug(?:ust)?",
    "Sep(?:tember)?",
    "Oct(?:ober)?",
    "Nov(?:ember)?",
    "Dec(?:ember)?",
)

DATE_CANDIDATE_PATTERNS = (
    r"\b\d{4}-\d{1,2}-\d{1,2}\b",
    r"\b\d{1,2}/\d{1,2}/\d{4}\b",
    r"\b\d{1,2}-\d{1,2}-\d{4}\b",
    rf"\b(?:{'|'.join(MONTH_NAMES)})\s+\d{{1,2}},?\s+\d{{4}}\b",
    rf"\b\d{{1,2}}\s+(?:{'|'.join(MONTH_NAMES)}),?\s+\d{{4}}\b",
)

DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%b %d %Y",
    "%d %B %Y",
    "%d %b %Y",
    "%d %B, %Y",
    "%d %b, %Y",
)


class InvoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1)

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be empty")
        return value


class InvoiceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor: str
    amount: float
    currency: str
    date: str

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        if value != value.upper() or len(value) != 3:
            raise ValueError("currency must be uppercase and exactly 3 characters")
        return value

    @field_validator("date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("date must match YYYY-MM-DD")
        datetime.strptime(value, "%Y-%m-%d")
        return value


def normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("\u00a0", " ")
    normalized = re.sub(r"[–—−]", "-", normalized)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in normalized.splitlines()]
    return "\n".join(line for line in lines if line)


def as_single_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def clean_vendor_candidate(candidate: str) -> str:
    candidate = re.sub(r"\s+", " ", candidate).strip(" :;,-")
    stop_expression = r"\s+(?=(?:" + "|".join(FIELD_STOP_LABELS) + r")\b)"
    stop_match = re.search(stop_expression, candidate, flags=re.IGNORECASE)
    if stop_match:
        candidate = candidate[: stop_match.start()]
    candidate = re.sub(r"\b(?:invoice|tax id|vat id)\b.*$", "", candidate, flags=re.IGNORECASE)
    candidate = candidate.strip(" :;,-")
    return candidate


def looks_like_vendor(value: str) -> bool:
    if len(value) < 2:
        return False
    if not re.search(r"[A-Za-z]", value):
        return False
    if re.fullmatch(r"[\d\s,./-]+", value):
        return False
    return True


def extract_vendor(text: str) -> str | None:
    lines = text.splitlines()

    for label in VENDOR_LABELS:
        line_pattern = re.compile(
            rf"^\s*{label}\b\s*(?:[:=\-]\s*)?(?P<value>.*)$",
            flags=re.IGNORECASE,
        )
        for index, line in enumerate(lines):
            match = line_pattern.match(line)
            if not match:
                continue
            raw_value = match.group("value").strip()
            if not raw_value and index + 1 < len(lines):
                raw_value = lines[index + 1].strip()
            candidate = clean_vendor_candidate(raw_value)
            if looks_like_vendor(candidate):
                return candidate

    single_line = as_single_line(text)
    stop_expression = r"(?=\s+(?:" + "|".join(FIELD_STOP_LABELS) + r")\b|$)"
    for label in VENDOR_LABELS:
        inline_pattern = re.compile(
            rf"\b{label}\b\s*(?:[:=\-]\s*)?(?P<value>[A-Za-z0-9&.,'()/\- ]+?){stop_expression}",
            flags=re.IGNORECASE,
        )
        match = inline_pattern.search(single_line)
        if match:
            candidate = clean_vendor_candidate(match.group("value"))
            if looks_like_vendor(candidate):
                return candidate

    for line in lines:
        candidate = clean_vendor_candidate(line)
        if looks_like_vendor(candidate) and not re.search(
            r"\b(?:invoice|receipt|total|amount|date|currency|due)\b",
            candidate,
            flags=re.IGNORECASE,
        ):
            return candidate

    return None


def parse_amount_number(value: str) -> float:
    return float(value.replace(",", ""))


def amount_candidates_near_labels(text: str) -> Iterable[float]:
    single_line = as_single_line(text)
    for label in AMOUNT_LABELS:
        pattern = re.compile(
            rf"\b{label}\b\s*(?:is|of)?\s*[:=\-]?\s*"
            rf"(?:{CURRENCY_PATTERN}|[$€£])?\s*"
            rf"(?P<amount>{NUMBER_PATTERN})"
            rf"(?:\s*{CURRENCY_PATTERN})?",
            flags=re.IGNORECASE,
        )
        for match in pattern.finditer(single_line):
            yield parse_amount_number(match.group("amount"))


def currency_adjacent_amount_candidates(text: str) -> Iterable[float]:
    single_line = as_single_line(text)
    before_pattern = re.compile(
        rf"\b(?:{CURRENCY_PATTERN})\b\s*(?P<amount>{NUMBER_PATTERN})|"
        rf"[$€£]\s*(?P<symbol_amount>{NUMBER_PATTERN})",
        flags=re.IGNORECASE,
    )
    after_pattern = re.compile(
        rf"(?P<amount>{NUMBER_PATTERN})\s*\b(?:{CURRENCY_PATTERN})\b",
        flags=re.IGNORECASE,
    )

    for match in before_pattern.finditer(single_line):
        amount = match.group("amount") or match.group("symbol_amount")
        yield parse_amount_number(amount)
    for match in after_pattern.finditer(single_line):
        yield parse_amount_number(match.group("amount"))


def unlabelled_amount_candidates(text: str) -> Iterable[float]:
    date_spans: list[tuple[int, int]] = []
    single_line = as_single_line(text)
    for pattern in DATE_CANDIDATE_PATTERNS:
        for match in re.finditer(pattern, single_line, flags=re.IGNORECASE):
            date_spans.append(match.span())

    for match in re.finditer(NUMBER_PATTERN, single_line):
        if any(start <= match.start() < end for start, end in date_spans):
            continue
        surrounding = single_line[max(0, match.start() - 24) : match.end() + 24]
        if re.search(r"\b(?:invoice\s*(?:number|no)|tax\s*id|vat\s*id|phone)\b", surrounding, re.IGNORECASE):
            continue
        yield parse_amount_number(match.group(0))


def extract_amount(text: str) -> float | None:
    for candidate in amount_candidates_near_labels(text):
        return candidate

    currency_candidates = list(currency_adjacent_amount_candidates(text))
    if currency_candidates:
        return max(currency_candidates)

    fallback_candidates = list(unlabelled_amount_candidates(text))
    if fallback_candidates:
        return max(fallback_candidates)

    return None


def extract_currency(text: str) -> str | None:
    currency_match = re.search(rf"\b({CURRENCY_PATTERN})\b", text, flags=re.IGNORECASE)
    if currency_match:
        return currency_match.group(1).upper()

    for symbol, code in SYMBOL_TO_CURRENCY.items():
        if symbol in text:
            return code

    return None


def parse_date_candidate(value: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", value.strip())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def date_candidates(text: str) -> Iterable[str]:
    single_line = as_single_line(text)
    for pattern in DATE_CANDIDATE_PATTERNS:
        for match in re.finditer(pattern, single_line, flags=re.IGNORECASE):
            parsed = parse_date_candidate(match.group(0))
            if parsed:
                yield parsed


def extract_date(text: str) -> str | None:
    single_line = as_single_line(text)
    date_union = r"(?:" + "|".join(DATE_CANDIDATE_PATTERNS) + r")"

    for label in DATE_LABELS:
        pattern = re.compile(
            rf"\b{label}\b\s*(?:[:=\-]\s*)?(?P<date>{date_union})",
            flags=re.IGNORECASE,
        )
        match = pattern.search(single_line)
        if match:
            parsed = parse_date_candidate(match.group("date"))
            if parsed:
                return parsed

    for parsed in date_candidates(text):
        return parsed

    return None


def parse_invoice(text: str) -> dict[str, str | float]:
    normalized = normalize_text(text)
    if not normalized:
        raise ValueError("text must not be empty")

    vendor = extract_vendor(normalized)
    amount = extract_amount(normalized)
    currency = extract_currency(normalized)
    invoice_date = extract_date(normalized)

    missing = [
        field
        for field, value in (
            ("vendor", vendor),
            ("amount", amount),
            ("currency", currency),
            ("date", invoice_date),
        )
        if value is None or value == ""
    ]
    if missing:
        raise ValueError(f"could not extract required field(s): {', '.join(missing)}")

    return {
        "vendor": str(vendor),
        "amount": float(amount),
        "currency": str(currency),
        "date": str(invoice_date),
    }


@app.post("/extract", response_model=InvoiceResponse)
def extract_invoice(payload: InvoiceRequest) -> InvoiceResponse:
    try:
        extracted = parse_invoice(payload.text)
        return InvoiceResponse(**extracted)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail="could not extract invoice fields") from exc
