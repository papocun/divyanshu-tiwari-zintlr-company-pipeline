"""Airflow DAG company_data_pipeline: scrape >> save_raw >> clean >> save_cleaned."""

from pathlib import Path

from airflow.sdk import dag, task

from company_pipeline import cleaner, database, scraper

URLS_FILE = Path(__file__).with_name("company_urls.txt")


# Runs start only by hand, and one at a time because the scraper's limit of one request
# per second applies within a single run. Not paused, or a requested run would wait forever.
@dag(schedule=None, max_active_runs=1, is_paused_upon_creation=False)
def company_data_pipeline():
    # A retry would request every page again, even after the site has blocked us.
    @task(retries=0)
    def scrape():
        lines = [line.strip() for line in URLS_FILE.read_text(encoding="utf-8").splitlines()]
        urls = [line for line in lines if line and not line.startswith("#")]
        if not urls:
            raise ValueError(f"no company URLs in {URLS_FILE}")
        records = scraper.scrape_companies(urls)
        if not records:
            raise RuntimeError(f"scraped no records from {len(urls)} URLs; see the log above")
        return records

    @task
    def save_raw(records):
        database.save_raw(database.get_database(), records)
        return records  # passed on so that clean depends only on save_raw

    @task
    def clean(records):
        return cleaner.clean_records(records)

    @task
    def save_cleaned(records):
        return database.save_cleaned(database.get_database(), records)

    save_cleaned(clean(save_raw(scrape())))


company_data_pipeline()
