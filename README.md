# Company Data Pipeline

Scrapes company profile pages from ZaubaCorp, stores the raw data in MongoDB, cleans it into a
second collection, and serves the result through an API. Airflow runs the steps.

## Status: no live data yet

**0 of 100 companies have been scraped.** The code is finished and tested with made-up pages, but
it has never run against ZaubaCorp.

| Part | State |
|---|---|
| Scraper, cleaner, storage, DAG and API | Built and covered by 150 tests that use made-up pages and no network |
| Docker stack | Runs: Airflow finds the DAG, and Airflow and the API both reach MongoDB |
| Full DAG run with real companies | **Not done.** Every run so far failed at `scrape`, as explained below |

### Why the DAG run fails

The URL list, `dags/company_urls.txt`, contains a comment and no URLs. This is what happens:

1. The `scrape` task reads the file, ignores blank lines and comments, and finds nothing left.
2. It raises `ValueError: no company URLs in /opt/airflow/dags/company_urls.txt`. The scraper
   function is never called, so no request is sent.
3. Airflow marks `scrape` as **Failed**. The other tasks need its result, so they are marked
   **Upstream Failed** without starting, and the run fails.

**Impact:** nothing was scraped, saved or cleaned in these runs, and existing data was not touched.

**This is a deliberate safeguard, not an Airflow problem.** Airflow, MongoDB and the DAG loaded and
ran correctly. The task also fails if there are URLs but no page could be scraped. Without these
checks, the run would finish green with zero records, and an empty pipeline would look like a
working one.

### Why the URL list is empty

There are two separate reasons, and fixing one does not fix the other:

- **URL discovery is not built.** The scraper only visits the URLs it is given. The assignment
  suggests the site's listing pages as a source, but the company list returned HTTP 500 when I
  checked it.
- **Permission is unresolved.** ZaubaCorp's `robots.txt` allows crawling, but its terms of use
  forbid scrapers and bots without prior express written consent. I left the list empty so that no
  run can contact the site by accident.

Before reading the terms, I checked `robots.txt`, the home page, the company list and one profile
page to see whether the assignment was feasible. The field labels come from that profile page. No
company data from it is in this repository.

### What a successful run still needs

1. Written permission from ZaubaCorp, or written clarification about the assignment.
2. Valid company profile URLs in `dags/company_urls.txt`.
3. A check of the parser on one or two current pages, because the layout may have changed.
4. A manual trigger of the DAG.
5. A check that both MongoDB collections contain the expected records.

## Architecture

```
                 Airflow DAG: company_data_pipeline
  ┌────────┐    ┌──────────┐    ┌───────┐    ┌──────────────┐
  │ scrape │ -> │ save_raw │ -> │ clean │ -> │ save_cleaned │
  └────────┘    └──────────┘    └───────┘    └──────────────┘
       ▲             │                              │
 company_urls.txt    ▼                              ▼
              companies_raw                 companies_cleaned  <──  API  POST /company
```

| File | Job |
|---|---|
| `dags/company_data_pipeline.py` | The DAG: reads the URL list and connects the four tasks |
| `dags/company_urls.txt` | Profile URLs to scrape, one per line |
| `src/company_pipeline/scraper.py` | Fetches pages slowly and extracts the raw fields |
| `src/company_pipeline/cleaner.py` | Normalizes, validates and removes duplicate CINs |
| `src/company_pipeline/database.py` | MongoDB connection and upserts |
| `src/company_pipeline/api.py` | FastAPI app |

### Technology

| Tool | Use |
|---|---|
| Python 3.13 | All code |
| Airflow 3.4.1 | Runs the four tasks in order |
| Requests, Beautiful Soup | Fetching and parsing pages |
| MongoDB 8.0, PyMongo | Storing raw and cleaned records |
| FastAPI, Uvicorn | The API |
| Docker Compose | Starts everything with one command |
| pytest, mongomock | Tests, with an in-memory database |

Docker Compose runs three containers: `mongo`, `airflow` and `api`. Airflow runs in `standalone`
mode and keeps its own metadata in SQLite. Records pass between tasks through XCom, which is fine
for about 100 small records.

## Setup

You need Docker with Docker Compose. The first build downloads about 1 GB.

```bash
git clone https://github.com/papocun/divyanshu-tiwari-zintlr-company-pipeline.git
cd divyanshu-tiwari-zintlr-company-pipeline
git checkout feat/company-data-pipeline
docker compose up -d
docker compose ps
```

Airflow takes a minute or two to be ready after the first start.

| Service | Address | Login |
|---|---|---|
| Airflow | <http://localhost:8080> | `admin` / `admin` |
| API | <http://localhost:8000> (interactive docs at `/docs`) | none |
| MongoDB | `mongodb://localhost:27017` | none |

This setup is for local use only, so all three ports accept connections from your machine only.

`docker compose stop` keeps everything. `docker compose down` keeps the MongoDB data but deletes
Airflow's run history and logs. `docker compose down -v` deletes the MongoDB data too.

### Environment variables

Both are optional. Compose works without a `.env` file.

| Variable | Default | Use |
|---|---|---|
| `MONGO_DB` | `company_data` | Database name |
| `MONGO_URI` | `mongodb://localhost:27017` | Only for running code outside Docker. Compose sets `mongodb://mongo:27017` |

## Running the DAG

1. With ZaubaCorp's permission, add profile URLs to `dags/company_urls.txt`, one per line. Lines
   starting with `#` are ignored. No restart is needed.
2. Open <http://localhost:8080>, choose `company_data_pipeline` and press **Trigger**, or run:

```bash
docker compose exec airflow airflow dags trigger company_data_pipeline
docker compose exec airflow airflow dags list-runs company_data_pipeline
```

The DAG has no schedule, so it never contacts the site on its own. To read a log, click a task in
the run and open **Logs**.

## Checking the data

```bash
docker compose exec mongo mongosh company_data --eval "db.companies_raw.countDocuments()"
docker compose exec mongo mongosh company_data --eval "db.companies_cleaned.countDocuments()"
docker compose exec mongo mongosh company_data --eval "db.companies_cleaned.findOne()"
```

Until a real run succeeds, `companies_raw` does not exist and `companies_cleaned` is empty or absent.

**`companies_raw`** keeps what the site showed, so records can be cleaned again without another
scrape. It has one document per page, unique `source_url`. Keys and values stay as the page
shows them, for example `"Authorised Share Capital": "₹ 1,000,000.00"`. Each document also has
`source_url` and `scraped_at` (UTC). Labels missing from the page are left out.

**`companies_cleaned`** is what the API reads. It has one document per company, unique `cin`.

| Field | Type | Required |
|---|---|---|
| `cin` | string, 21 uppercase characters | yes |
| `company_name`, `company_status` | string | yes |
| `date_of_incorporation` | string, `YYYY-MM-DD` | yes |
| `roc`, `registration_number`, `company_category`, `company_sub_category`, `class_of_company` | string | if on the page |
| `authorized_capital`, `paid_up_capital` | number, INR | if on the page and readable |
| `source_url` | string | if in the raw record (the scraper always sets it) |

## API

`POST /company` returns the cleaned record for a CIN. Lowercase letters and surrounding spaces are
accepted.

```bash
curl -X POST http://localhost:8000/company -H "Content-Type: application/json" -d '{"cin": "U12345KA2015PTC012345"}'
```

In Windows PowerShell:

```powershell
Invoke-RestMethod http://localhost:8000/company -Method Post -ContentType application/json -Body '{"cin": "U12345KA2015PTC012345"}'
```

| Case | Status | Body |
|---|---|---|
| Found | `200` | The record |
| Valid CIN, not stored | `404` | `{"error": "No company found with CIN L99999MH1990PLC999999"}` |
| Missing, empty or invalid CIN, or not JSON | `422` | `{"error": "Send JSON with a valid 21-character CIN, ..."}` |
| MongoDB unavailable | `503` | `{"error": "Database is unavailable, try again later"}` |

Example `200` response. **This company is made up**: it is a test record I inserted by hand, not
scraped data, and a fresh setup returns `404` for it.

```json
{
  "cin": "U12345KA2015PTC012345",
  "company_name": "Test Technologies Private Limited",
  "company_status": "Active",
  "date_of_incorporation": "2015-01-15",
  "authorized_capital": 1000000,
  "paid_up_capital": 500000,
  "roc": "ROC Bangalore"
}
```

## Tests

The tests use no network and no real database. This runs all 150 in the project's image:

```bash
docker compose run --rm --no-deps -v ./tests:/opt/airflow/tests -v ./pytest.ini:/opt/airflow/pytest.ini airflow python -m pytest -q
```

Without Docker, use Python 3.13 and a virtual environment. In Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest
```

This passes 139 tests and skips the DAG tests, because Airflow comes from the Docker image. If you
see `No module named 'mongomock'`, pytest is running with a different Python than the one in `.venv`.

## How the scraper behaves

- It waits at least 1 second between requests and sends a clear `User-Agent`.
- It tries a page up to 3 times after a timeout, connection error, `5xx` or `429`, waiting 2 and
  then 4 seconds.
- It stops the whole run on a `403`, a CAPTCHA page or repeated `429`s, and keeps the records it
  already has. It never tries to get around a block.
- It logs and skips any other failed page and continues with the rest.

## Questions

### 1. What if the DAG runs twice, or `scrape` fails halfway?

Both collections use upserts with a unique index (`source_url` for raw, `cin` for cleaned), so a
second run updates records instead of duplicating them. Nothing is deleted: if a later scrape of a
company is invalid, its last valid cleaned record stays. If some pages fail or the site blocks the
run partway, the collected records continue through the pipeline and the log shows what is missing.
If `scrape` returns nothing or crashes, the run fails before anything is saved, and it is safe to
trigger again. Airflow does not retry `scrape`, because that would request every page again, even
after a block. Only one run can be active, which keeps the limit of 1 request per second.

### 2. What if the website changes its layout tomorrow?

The parser looks for known labels in two-column table rows, so renamed labels or a layout without
tables would break `parse_company`. If no label is found, the page is skipped with `no company
fields found; the page layout may have changed`. If that happens on every page, `scrape` fails and
the run turns red. If only a required label changes, `clean` excludes those records and logs the
missing field, but the run still succeeds, so you have to read the `clean` log. Existing cleaned
data stays safe either way. The fix is usually in `PAGE_LABELS` in `scraper.py`, plus
`FIELD_ALIASES` in `cleaner.py` if a label is renamed. With more time I would fail the run when too
many records are excluded.

### 3. What would change for 1 million companies?

**Scraping:** at 1 request per second, 1 million pages take about 12 days, and more workers would
break the limit. I would ask ZaubaCorp or the official company registry for bulk data first. If
scraping were agreed, I would track each URL's status in MongoDB so a run can resume and only
refresh old pages. **Storage:** tasks would write each batch straight to MongoDB with bulk
writes and pass only batch IDs through XCom, not records. **Airflow:** I would split the work into
batches with mapped tasks, share one rate limit between them, and replace SQLite and `standalone`
with Postgres and separately running Airflow services.

## Assumptions and limitations

- No live scrape has been done, so the parser is not proven against current pages. It assumes the
  company's own table comes before other tables.
- URLs must be listed by hand. There is no automatic discovery or pagination.
- Redirected pages are skipped and the new address is logged. `Retry-After` and `robots.txt` are
  not read at run time.
- Dates such as `05-08-2015` are read day first, as is usual in India.
- A capital amount that cannot be read is left out and logged. It does not exclude the company.

## Screenshots

All are from the running Docker stack.

| File | Shows |
|---|---|
| [airflow-dag-graph.png](screenshots/airflow-dag-graph.png) | The DAG graph: four tasks in one chain. The latest run shown is a failed one |
| [airflow-scrape-log.png](screenshots/airflow-scrape-log.png) | The `scrape` log of a **failed** run, with the `no company URLs` error |
| [image.png](screenshots/image.png) | The four DAG tasks during a **failed** run, caused by the empty URL list. It was taken before the run ended, so `save_cleaned` still shows No Status. It ended as Upstream Failed |
| [api-200-synthetic-record.png](screenshots/api-200-synthetic-record.png) | A `200` response for a **made-up** record inserted by hand. It shows that the API works, not that data was scraped. The request uses lowercase and spaces on purpose |
| [api-404-not-found.png](screenshots/api-404-not-found.png) | A `404` response for a valid CIN that is not stored |
| [api-422-invalid-cin.png](screenshots/api-422-invalid-cin.png) | A `422` response for the invalid CIN `bad` |

Missing until live scraping is allowed: a successful DAG run and the MongoDB collections with
scraped data.
