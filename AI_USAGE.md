# AI Usage

## Tools used and what for

I used **Claude Code** for most of this project:

- checking the assignment, ZaubaCorp's `robots.txt` and its terms of use before building
- writing the cleaner, storage, API, scraper and DAG, with tests for each
- reviewing the Docker setup and running checks against the containers
- drafting the README and taking the screenshots, except `image.png`

I gave it one part at a time with written requirements and limits, such as no live scraping, no new
services and no changes to finished modules.

## What went wrong, and how it was noticed

### 1. Tests run with the wrong Python

**What happened:** the test run stopped before any test started, with
`ModuleNotFoundError: No module named 'mongomock'`.

**Why:** `python` in the terminal was the global Python installation, not the project's `.venv`.
The package was pinned in `requirements.txt` and already installed in `.venv`, but the global
Python could not see it. This was a setup mistake, not a bug in the application or the tests.

**How it was identified:** comparing the two interpreters showed that only `.venv` had `mongomock`.

**How it was corrected:** I ran the tests with the project's interpreter,
`.venv\Scripts\python.exe -m pytest`. All 105 tests that existed then passed, with no code changes.
The README now gives this exact command.

**What I learned:** when a package that should be installed is missing, check which Python is
running before changing code or installing anything.

### 2. The parser could pick the wrong company name

**What happened:** the first version of `parse_company` could store another company's name.

**Why:** it was meant to keep the first match for each label, but it compared the label text
exactly. `Name` in the company's own table and `Name :` in a later table counted as two different
fields. The cleaner treats both as the company name and keeps the last one, so the wrong name won.
The result would have looked valid, so nothing would have failed or been logged.

**Why the tests missed it:** the made-up page did repeat the label in a second table, but with
identical text. That only proved the easy case.

**How it was identified:** a review of the finished parser raised the problem. Changing the second
table's label to `Name :` made the tests fail, which confirmed it.

**How it was corrected:** the parser now ignores differences in case, spacing and trailing colons
when it compares labels, and keeps only the first match. The changed test page stays in the tests.

**What I learned:** passing tests only cover the cases someone thought of. Test data should include
the small inconsistencies that real pages have.
