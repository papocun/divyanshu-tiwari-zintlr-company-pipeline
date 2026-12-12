"""Fetch company profile pages politely and extract their raw fields.

ZaubaCorp's terms require written permission for scraping. Get it before running
scrape_companies against the live site.
"""

import logging
import time
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "company-data-pipeline/0.1 (educational assignment)"}
TIMEOUT_SECONDS = 30
REQUEST_INTERVAL_SECONDS = 1
RETRY_DELAYS_SECONDS = (2, 4)  # one retry per delay; each must be at least the interval
TEMPORARY_ERRORS = (
    requests.Timeout,
    requests.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
)
CHALLENGE_MARKERS = (b"captcha", b"just a moment", b"cf-chl")
# Row labels on a profile page, in lowercase. They are the part that breaks if the site changes.
PAGE_LABELS = {
    "cin",
    "name",
    "company status",
    "roc",
    "registration number",
    "company category",
    "company sub category",
    "class of company",
    "date of incorporation",
    "authorised share capital",
    "paid-up share capital",
}


class ScrapingBlocked(Exception):
    """The site is refusing automated requests, so the run must stop."""


def scrape_companies(urls):
    """Return raw records for the profile URLs, at most one request per second.

    Failed pages are logged and skipped. If the site blocks us, the run stops and the
    records collected so far are returned.
    """
    records = []
    failed = 0
    with requests.Session() as session:
        for position, url in enumerate(urls):
            if position:
                time.sleep(REQUEST_INTERVAL_SECONDS)
            try:
                records.append(_scrape_page(session, url))
            except ScrapingBlocked as error:
                logger.error("stopped at %s: %s", url, error)
                break
            except (requests.RequestException, ValueError) as error:
                failed += 1
                logger.error("skipped %s: %s", url, error)
            except Exception:  # a bug on one page must not lose the other records
                failed += 1
                logger.exception("skipped %s: unexpected error", url)

    logger.info(
        "scraped %d of %d pages: %d failed, %d not scraped because of a block",
        len(records), len(urls), failed, len(urls) - len(records) - failed,
    )
    return records


def parse_company(html):
    """Return {label: value} as shown on the page, omitting labels that are not there."""
    fields = {}
    seen = set()
    for row in BeautifulSoup(html, "html.parser").find_all("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) != 2:
            continue
        label, value = (cell.get_text(" ", strip=True) for cell in cells)
        known_label = " ".join(label.lower().rstrip(" :").split())
        # The company's own table comes first, so later repeats describe something else.
        if known_label in PAGE_LABELS and known_label not in seen:
            seen.add(known_label)
            fields[label] = value
    return fields


def _scrape_page(session, url):
    html = _fetch(session, url)
    fields = parse_company(html)
    if not fields:
        # Checked only here because normal pages can mention a CAPTCHA in their forms.
        if _is_challenge(html):
            raise ScrapingBlocked("CAPTCHA or browser challenge")
        raise ValueError("no company fields found; the page layout may have changed")
    return fields | {"source_url": url, "scraped_at": datetime.now(timezone.utc).isoformat()}


def _fetch(session, url):
    """Return the page body, retrying temporary problems a limited number of times."""
    for delay in (*RETRY_DELAYS_SECONDS, None):
        try:
            # A followed redirect would be a second request without a pause.
            response = session.get(
                url, headers=HEADERS, timeout=TIMEOUT_SECONDS, allow_redirects=False
            )
        except TEMPORARY_ERRORS as error:
            problem = error
        else:
            status = response.status_code
            if status == 200:
                return response.content
            if status == 403 or (status >= 500 and _is_challenge(response.content)):
                raise ScrapingBlocked(f"HTTP {status}")
            if status == 429 and delay is None:
                raise ScrapingBlocked("repeated HTTP 429")
            if response.is_redirect:
                raise requests.HTTPError(f"HTTP {status}, moved to {response.headers['Location']}")
            problem = requests.HTTPError(f"HTTP {status}")
            if status != 429 and status < 500:
                raise problem  # for example a 404, which a retry would not fix
        if delay is None:
            raise problem
        logger.warning("retrying %s in %d seconds: %s", url, delay, problem)
        time.sleep(delay)


def _is_challenge(html):
    page = html.lower()
    return any(marker in page for marker in CHALLENGE_MARKERS)
