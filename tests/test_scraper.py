"""Tests for the scraper, using hand-written pages with fake companies and no network."""

import logging
import socket
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests

from company_pipeline import scraper
from company_pipeline.cleaner import clean_records
from company_pipeline.scraper import parse_company, scrape_companies

URL_1, URL_2, URL_3 = (f"https://example.test/company-{number}" for number in (1, 2, 3))

COMPANY = {
    "CIN": "U12345KA2015PTC012345",
    "Name": "Example Technologies Private Limited",
    "Company Status": "Active",
    "ROC": "RoC-Bangalore",
    "Registration Number": "012345",
    "Company Category": "Company limited by Shares",
    "Company Sub Category": "Non-govt company",
    "Class of Company": "Private",
    "Date of Incorporation": "2015-08-19",
    "Authorised Share Capital": "₹ 1,000,000.00",
    "Paid-up Share Capital": "₹ 100,000.00",
}


def company_page(company=COMPANY):
    """A made-up profile page, encoded as it would arrive over HTTP."""
    rows = "".join(
        f"<tr><td><p>{label}</p></td>\n<td><p>{value}</p></td></tr>"
        for label, value in company.items()
    )
    return f"""<!DOCTYPE html>
    <html><head><meta charset="utf-8"><title>Example</title></head><body>
    <form><input name="q"><div class="g-recaptcha"></div></form>
    <h3>Basic Information</h3>
    <table>{rows}</table>
    <h3>Other details</h3>
    <table>
      <tr><td>Age of Company</td><td>11 years</td></tr>
      <tr><td>Name :</td><td>A Different Company</td></tr>
      <tr><th>DIN</th><th>Name</th><th>Designation</th></tr>
      <tr><td>00000000</td><td>A Person</td><td>Director</td></tr>
    </table>
    </body></html>""".encode()


def without(*labels):
    return {label: value for label, value in COMPANY.items() if label not in labels}


def test_parser_extracts_every_field_as_shown_on_the_page():
    assert parse_company(company_page()) == COMPANY


def test_parser_omits_missing_fields_and_keeps_empty_ones_empty():
    company = without("ROC", "Paid-up Share Capital") | {"Company Category": ""}
    assert parse_company(company_page(company)) == company


def test_parser_output_stays_cleanable_when_label_case_spacing_and_markup_change():
    html = company_page().decode()
    html = html.replace("<p>Company Status</p>", " company\n  STATUS : ")
    html = html.replace("<p>Active</p>", '<a href="#">Active</a>')
    html = html.replace("Example Technologies Private", "Example Technologies<br>Private")

    [record] = clean_records([parse_company(html)])

    assert record["company_status"] == "Active"
    assert record["company_name"] == "Example Technologies Private Limited"


@pytest.mark.parametrize(
    "html",
    [
        "",
        b"",
        "<html><body><h1>Page moved</h1></body></html>",
        "<dl><dt>CIN</dt><dd>U12345KA2015PTC012345</dd></dl>",  # no longer a table
        '{"error": "not html"}',
        b"\x89PNG\r\n\x1a\n\x00\xff",
    ],
)
def test_parser_finds_nothing_in_unrecognized_content(html):
    assert parse_company(html) == {}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any test that tries to look up a host, which every real request must do."""

    def refuse(host, *args, **kwargs):
        raise AssertionError(f"test tried to reach the network: {host}")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class FakeWeb:
    """Scripted replies served in place of requests' network layer, on a fake clock.

    A reply is an exception to raise or a (status, body) pair. The last one repeats.
    """

    def __init__(self):
        self.replies = {}
        self.calls = []  # (url, time, headers, timeout)
        self.now = 0.0

    def send(self, adapter, request, timeout=None, **kwargs):
        self.calls.append((request.url, self.now, request.headers, timeout))
        replies = self.replies[request.url]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code, response._content = reply
        response.url, response.request = request.url, request
        if response.status_code == 301:
            response.headers["Location"] = URL_3
        return response

    def sleep(self, seconds):
        self.now += seconds

    @property
    def urls(self):
        return [call[0] for call in self.calls]


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter, "send", lambda *args, **kwargs: fake.send(*args, **kwargs)
    )
    monkeypatch.setattr(time, "sleep", fake.sleep)
    return fake


OK = (200, company_page())


def scraped_urls(records):
    return [record["source_url"] for record in records]


def test_network_guard_blocks_real_requests():
    with pytest.raises(AssertionError, match="tried to reach the network"):
        requests.get(URL_1, timeout=1)


def test_scraped_record_has_raw_fields_source_url_and_utc_time(web):
    web.replies = {URL_1: [OK]}

    [record] = scrape_companies([URL_1])

    scraped_at = datetime.fromisoformat(record.pop("scraped_at"))
    assert scraped_at.utcoffset() == timedelta(0)
    assert abs(datetime.now(timezone.utc) - scraped_at) < timedelta(minutes=1)
    assert record == COMPANY | {"source_url": URL_1}


def test_requests_identify_the_scraper_and_set_a_timeout(web):
    web.replies = {URL_1: [OK]}
    scrape_companies([URL_1])
    [(_, _, headers, timeout)] = web.calls
    assert "company-data-pipeline" in headers["User-Agent"]
    assert timeout


def test_record_missing_a_mandatory_field_is_kept_raw_and_excluded_by_the_cleaner(web):
    web.replies = {URL_1: [(200, company_page(without("Company Status")))], URL_2: [OK]}

    records = scrape_companies([URL_1, URL_2])

    assert "Company Status" not in records[0]
    assert scraped_urls(records) == [URL_1, URL_2]
    assert [record["source_url"] for record in clean_records(records)] == [URL_2]


@pytest.mark.parametrize(
    "problem",
    [
        requests.ReadTimeout("slow"),
        requests.ConnectionError("reset"),
        requests.exceptions.ChunkedEncodingError("cut off"),
        (500, b""),
        (503, b""),
        (429, b""),
    ],
)
def test_temporary_problem_is_retried_until_it_succeeds(web, problem):
    web.replies = {URL_1: [problem, problem, OK]}
    assert scraped_urls(scrape_companies([URL_1])) == [URL_1]
    assert web.urls == [URL_1] * 3


@pytest.mark.parametrize(
    "reply, attempts",
    [
        (requests.ReadTimeout("slow"), 3),
        ((500, b""), 3),
        ((404, b""), 1),
        ((301, b""), 1),
        ((200, b""), 1),
        ((200, b"<html><body>New layout</body></html>"), 1),
        ((200, b'{"error": "not html"}'), 1),
    ],
)
def test_failed_page_is_logged_and_does_not_stop_the_others(web, caplog, reply, attempts):
    web.replies = {URL_1: [OK], URL_2: [reply], URL_3: [OK]}

    records = scrape_companies([URL_1, URL_2, URL_3])

    assert scraped_urls(records) == [URL_1, URL_3]
    assert web.urls.count(URL_2) == attempts
    assert any(r.levelno == logging.ERROR and URL_2 in r.message for r in caplog.records)


def test_unexpected_parser_error_does_not_lose_other_records(web, monkeypatch):
    web.replies = {URL_1: [OK], URL_2: [(200, b"bad")], URL_3: [OK]}

    def parse(html):
        if html == b"bad":
            raise RuntimeError("parser bug")
        return parse_company(html)

    monkeypatch.setattr(scraper, "parse_company", parse)
    assert scraped_urls(scrape_companies([URL_1, URL_2, URL_3])) == [URL_1, URL_3]


def test_skipped_redirect_logs_the_new_address(web, caplog):
    web.replies = {URL_1: [(301, b"")]}
    assert scrape_companies([URL_1]) == []
    assert URL_3 in caplog.text


def test_malformed_url_is_skipped(web):
    web.replies = {URL_1: [OK]}
    assert scraped_urls(scrape_companies(["not a url", URL_1])) == [URL_1]


@pytest.mark.parametrize(
    "reply, attempts",
    [
        ((403, b""), 1),
        ((429, b""), 3),
        ((200, b"<html><title>Solve the CAPTCHA to continue</title></html>"), 1),
        ((503, b"<html><title>Just a moment...</title></html>"), 1),
    ],
)
def test_block_stops_the_run_and_keeps_earlier_records(web, caplog, reply, attempts):
    web.replies = {URL_1: [OK], URL_2: [reply], URL_3: [OK]}

    records = scrape_companies([URL_1, URL_2, URL_3])

    assert scraped_urls(records) == [URL_1]
    assert web.urls == [URL_1] + [URL_2] * attempts
    assert any(r.levelno == logging.ERROR and URL_2 in r.message for r in caplog.records)


def test_requests_are_at_least_one_second_apart_and_retries_back_off(web):
    web.replies = {URL_1: [OK], URL_2: [(500, b"")], URL_3: [OK]}

    scrape_companies([URL_1, URL_2, URL_3])

    times = [call[1] for call in web.calls]
    gaps = [later - earlier for earlier, later in zip(times, times[1:])]
    assert web.urls == [URL_1, URL_2, URL_2, URL_2, URL_3]
    assert min(gaps) >= 1
    assert gaps[2] > gaps[1] > gaps[0]
