"""Tests for the cleaning functions (no website or database needed)."""

import copy
import logging
from datetime import datetime, timezone

import pytest

from company_pipeline.cleaner import clean_record, clean_records, normalize_cin


def raw_record(**changes):
    """A fake raw record using the labels shown on a company page."""
    record = {
        "CIN": " u12345ka2015ptc012345 ",
        "Name": "  Example   Technologies\u00a0Private Limited ",
        "Company Status": "Active",
        "ROC": "RoC-Bangalore",
        "Registration Number": "012345",
        "Company Category": "Company limited by Shares",
        "Company Sub Category": "Non-govt company",
        "Class of Company": "Private",
        "Date of Incorporation": "2015-08-19",
        "Authorised Share Capital": "₹ 10,00,000.00",
        "Paid-up Share Capital": "₹ 1,00,000.00",
        "source_url": "https://example.test/company",
        "scraped_at": "2026-01-01T00:00:00+00:00",
    }
    record.update(changes)
    return record


def test_complete_record_matches_required_output():
    assert clean_record(raw_record()) == {
        "cin": "U12345KA2015PTC012345",
        "company_name": "Example Technologies Private Limited",
        "company_status": "Active",
        "date_of_incorporation": "2015-08-19",
        "roc": "RoC-Bangalore",
        "registration_number": "012345",
        "company_category": "Company limited by Shares",
        "company_sub_category": "Non-govt company",
        "class_of_company": "Private",
        "authorized_capital": 1000000,
        "paid_up_capital": 100000,
        "source_url": "https://example.test/company",
    }


@pytest.mark.parametrize(
    "value",
    [
        None,
        12345,
        "",
        "U12345KA2015PTC01234",  # 20 characters
        "U12345KA2015PTC0123456",  # 22 characters
        "X12345KA2015PTC012345",  # must start with L or U
        "U12345KA2015PTC01234O",  # letter O in place of a zero
        "U12345 KA2015PTC012345",  # space inside
        "U12345KA2015PTC01234\u0665",  # non-ASCII digit
        "AAB-1234",  # LLP identifier, not a CIN
    ],
)
def test_invalid_cin_is_rejected(value):
    with pytest.raises(ValueError, match="cin"):
        normalize_cin(value)


def test_cin_is_trimmed_and_uppercased():
    assert normalize_cin(" l12345ka2015plc012345\n") == "L12345KA2015PLC012345"


@pytest.mark.parametrize(
    ("label", "field"),
    [
        ("CIN", "cin"),
        ("Name", "company_name"),
        ("Company Status", "company_status"),
        ("Date of Incorporation", "date_of_incorporation"),
    ],
)
@pytest.mark.parametrize("value", [None, "", " \u00a0 ", "-", "--", "N/A", "NA"])
def test_blank_mandatory_field_is_rejected(label, field, value):
    with pytest.raises(ValueError, match=f"missing {field}"):
        clean_record(raw_record(**{label: value}))


def test_rejection_lists_every_reason():
    raw = raw_record(CIN="bad", Name="")
    del raw["Company Status"]
    with pytest.raises(ValueError) as error:
        clean_record(raw)
    assert str(error.value) == (
        "missing company_name; missing company_status; invalid cin: 'bad'"
    )


def test_unavailable_optional_fields_are_omitted():
    raw = raw_record(ROC="-", **{"Paid-up Share Capital": None})
    del raw["Class of Company"]
    cleaned = clean_record(raw)
    assert cleaned.keys().isdisjoint({"roc", "paid_up_capital", "class_of_company"})


def test_page_fields_outside_the_contract_are_dropped():
    cleaned = clean_record(raw_record(_id="mongo-id", **{"Age of Company": "10 years"}))
    assert cleaned.keys().isdisjoint({"_id", "id", "age_of_company", "scraped_at"})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2015-08-19", "2015-08-19"),
        ("19 Aug 2015", "2015-08-19"),
        ("19 August 2015", "2015-08-19"),
        ("19/08/2015", "2015-08-19"),
        ("05-08-2015", "2015-08-05"),  # day first, as written in India
        ("2016-02-29", "2016-02-29"),
    ],
)
def test_date_is_converted_to_iso(value, expected):
    cleaned = clean_record(raw_record(**{"Date of Incorporation": value}))
    assert cleaned["date_of_incorporation"] == expected


@pytest.mark.parametrize("value", ["2015-02-29", "2015-13-01", "08/19/2015", "2015"])
def test_impossible_or_unknown_date_is_rejected(value):
    with pytest.raises(ValueError, match="invalid date_of_incorporation"):
        clean_record(raw_record(**{"Date of Incorporation": value}))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("₹ 500,000,000,000.00", 500000000000),
        ("₹10,00,000", 1000000),
        ("Rs. 1,00,000/-", 100000),
        ("INR 100000", 100000),
        ("1234.50", 1234.5),
        ("₹ 0.00", 0),
    ],
)
def test_capital_is_converted_to_a_number(value, expected):
    amount = clean_record(raw_record(**{"Paid-up Share Capital": value}))["paid_up_capital"]
    assert amount == expected
    assert type(amount) is type(expected)


@pytest.mark.parametrize("value", ["10 lakh", "-500", "$ 100", "1.2.3", "unknown"])
def test_unreadable_capital_is_omitted_and_logged(value, caplog):
    cleaned = clean_record(raw_record(**{"Paid-up Share Capital": value}))
    assert "paid_up_capital" not in cleaned
    assert "paid_up_capital" in caplog.text
    assert value in caplog.text


def test_duplicate_cin_keeps_latest_scrape_in_any_input_order():
    older = raw_record(Name="Old Name", scraped_at="2026-01-01T00:00:00+00:00")
    newer = raw_record(
        CIN="U12345KA2015PTC012345", Name="New Name", scraped_at="2026-01-02T00:00:00+00:00"
    )
    for raws in ([older, newer], [newer, older]):
        cleaned = clean_records(raws)
        assert [record["company_name"] for record in cleaned] == ["New Name"]


def test_datetime_scrape_times_on_the_same_day_are_ordered():
    older = raw_record(Name="Old Name", scraped_at=datetime(2026, 1, 1, 9, tzinfo=timezone.utc))
    newer = raw_record(Name="New Name", scraped_at=datetime(2026, 1, 1, 23, tzinfo=timezone.utc))
    for raws in ([older, newer], [newer, older]):
        assert [record["company_name"] for record in clean_records(raws)] == ["New Name"]


def test_duplicates_scraped_at_the_same_time_are_order_independent():
    first = raw_record(Name="Page A", source_url="https://example.test/a")
    second = raw_record(Name="Page B", source_url="https://example.test/b")
    assert clean_records([first, second]) == clean_records([second, first])


def test_invalid_newer_duplicate_does_not_replace_valid_record():
    valid = raw_record(scraped_at="2026-01-01T00:00:00+00:00")
    invalid = raw_record(Name="", scraped_at="2026-01-02T00:00:00+00:00")
    assert clean_records([valid, invalid]) == [clean_record(valid)]


def test_batch_logs_exclusion_reason_and_totals(caplog):
    caplog.set_level(logging.INFO)
    bad = raw_record(Name="", source_url="https://example.test/bad")
    other = raw_record(CIN="L54321MH1999PLC054321")

    cleaned = clean_records([raw_record(), bad, raw_record(), other])

    assert len(cleaned) == 2
    assert "excluded https://example.test/bad: missing company_name" in caplog.text
    assert "cleaned 2 of 4 records: excluded 1, removed 1 duplicate CINs" in caplog.text


def test_empty_batch_returns_empty_list():
    assert clean_records([]) == []


def test_raw_records_are_not_mutated():
    raws = [raw_record(), raw_record(Name=""), raw_record()]
    before = copy.deepcopy(raws)
    clean_records(raws)
    assert raws == before
