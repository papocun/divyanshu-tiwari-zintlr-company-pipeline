"""Normalize, validate and deduplicate raw company records."""

import logging
import re
from datetime import datetime

logger = logging.getLogger(__name__)

# Page labels, once in snake_case, that differ from the required field names.
FIELD_ALIASES = {
    "name": "company_name",
    "authorised_share_capital": "authorized_capital",
    "paid_up_share_capital": "paid_up_capital",
}
MANDATORY_FIELDS = ("cin", "company_name", "company_status", "date_of_incorporation")
CAPITAL_FIELDS = ("authorized_capital", "paid_up_capital")
OUTPUT_FIELDS = (
    *MANDATORY_FIELDS,
    "roc",
    "registration_number",
    "company_category",
    "company_sub_category",
    "class_of_company",
    *CAPITAL_FIELDS,
    "source_url",
)
CIN_PATTERN = re.compile(r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}")
AMOUNT_PATTERN = re.compile(
    r"(?:₹|rs\.?|inr)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:/-)?", re.IGNORECASE
)
# Slash and dash dates are read day first, as written in India.
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y")
BLANK_VALUES = {"", "-", "--", "n/a", "na"}


def normalize_cin(value):
    """Return the CIN trimmed and uppercased, or raise ValueError."""
    cin = value.strip().upper() if isinstance(value, str) else ""
    if not CIN_PATTERN.fullmatch(cin):
        raise ValueError(f"invalid cin: {value!r}")
    return cin


def clean_record(raw):
    """Return a cleaned copy of one raw record, or raise ValueError with every reason."""
    fields = _normalize_fields(raw)
    problems = [f"missing {key}" for key in MANDATORY_FIELDS if key not in fields]

    for key, convert in (("cin", normalize_cin), ("date_of_incorporation", _parse_date)):
        if key in fields:
            try:
                fields[key] = convert(fields[key])
            except ValueError as error:
                problems.append(str(error))

    if problems:
        raise ValueError("; ".join(problems))

    for key in CAPITAL_FIELDS:
        if key in fields:
            amount = _parse_amount(fields[key])
            if amount is None:
                logger.warning("%s: omitted unreadable %s %r", fields["cin"], key, fields[key])
                del fields[key]
            else:
                fields[key] = amount
    return fields


def clean_records(raws):
    """Clean a batch, dropping invalid records and keeping the latest scrape per CIN."""
    cleaned = {}
    excluded = 0
    # Sorting first makes the surviving duplicate independent of input order.
    for raw in sorted(raws, key=_scrape_order):
        try:
            record = clean_record(raw)
        except ValueError as error:
            excluded += 1
            logger.warning("excluded %s: %s", raw.get("source_url"), error)
        else:
            cleaned[record["cin"]] = record

    logger.info(
        "cleaned %d of %d records: excluded %d, removed %d duplicate CINs",
        len(cleaned), len(raws), excluded, len(raws) - excluded - len(cleaned),
    )
    return list(cleaned.values())


def _scrape_order(raw):
    return str(raw.get("scraped_at") or ""), str(raw.get("source_url") or "")


def _normalize_fields(raw):
    """Map page labels to required field names, tidy whitespace and drop blanks."""
    fields = {}
    for label, value in raw.items():
        key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
        key = FIELD_ALIASES.get(key, key)
        text = "" if value is None else " ".join(str(value).split())
        if key in OUTPUT_FIELDS and text.lower() not in BLANK_VALUES:
            fields[key] = text
    return fields


def _parse_date(text):
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"invalid date_of_incorporation: {text!r}")


def _parse_amount(text):
    """Return rupees as an int (float only if there are paise), or None if unreadable."""
    match = AMOUNT_PATTERN.fullmatch(text)
    if not match:
        return None
    amount = float(match[1].replace(",", ""))
    return int(amount) if amount.is_integer() else amount
