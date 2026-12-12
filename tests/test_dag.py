"""Tests for the Airflow DAG, with a fake scraper and an in-memory database.

They are skipped where Airflow is not installed, such as the plain project .venv.
"""

import importlib.util
import json
import os
import socket
import tempfile
from pathlib import Path

import mongomock
import pytest

# Airflow writes its config on import, so keep that out of the home directory.
os.environ.setdefault("AIRFLOW_HOME", tempfile.mkdtemp(prefix="airflow-test-"))
pytest.importorskip("airflow", reason="Airflow is not installed")

from company_pipeline import database, scraper

DAG_FILE = Path(__file__).parents[1] / "dags" / "company_data_pipeline.py"
URL_1, URL_2 = "https://example.test/company-1", "https://example.test/company-2"


def raw_record(url, cin, **changes):
    return {
        "CIN": cin,
        "Name": "Example Limited",
        "Company Status": "Active",
        "Date of Incorporation": "2015-08-19",
        "source_url": url,
        "scraped_at": "2026-01-01T00:00:00+00:00",
    } | changes


RECORD_1 = raw_record(URL_1, "U12345KA2015PTC000001")
RECORD_2 = raw_record(URL_2, "U12345KA2015PTC000002")


@pytest.fixture(autouse=True)
def mongo(monkeypatch):
    """Use one in-memory server per test and refuse any host lookup."""

    def refuse(host, *args, **kwargs):
        raise AssertionError(f"test tried to reach the network: {host}")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.delenv("MONGO_DB", raising=False)
    client = mongomock.MongoClient()
    monkeypatch.setattr(database, "MongoClient", lambda *args, **kwargs: client)
    return client["company_data"]


@pytest.fixture
def scraped(monkeypatch):
    """Records the fake scraper returns, and the URL lists it was asked for."""
    fake = {"records": [RECORD_1, RECORD_2], "requests": []}

    def scrape_companies(urls):
        fake["requests"].append(urls)
        return fake["records"]

    monkeypatch.setattr(scraper, "scrape_companies", scrape_companies)
    return fake


@pytest.fixture
def module(tmp_path):
    """Load the DAG file as Airflow does, then point it at a temporary URL list."""
    spec = importlib.util.spec_from_file_location("dag_under_test", DAG_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.URLS_FILE = tmp_path / "urls.txt"
    module.URLS_FILE.write_text(f"# a comment\n{URL_1}\n\n  {URL_2}  \n", encoding="utf-8")
    return module


@pytest.fixture
def dag(module):
    return module.company_data_pipeline()


def run(dag):
    """Run the tasks in order, passing results through JSON as XCom does."""
    results = {}
    for task in dag.topological_sort():
        args = [results[arg.operator.task_id] for arg in task.op_args]
        results[task.task_id] = json.loads(json.dumps(task.python_callable(*args)))
    return results


def stored(collection):
    return list(collection.find({}, {"_id": 0}))


def test_dag_runs_only_on_request_and_one_run_at_a_time(dag):
    assert dag.dag_id == "company_data_pipeline"
    assert dag.schedule is None
    assert dag.max_active_runs == 1
    assert dag.is_paused_upon_creation is False


def test_dag_is_one_chain_of_the_four_required_tasks(dag):
    assert {task.task_id: task.downstream_task_ids for task in dag.tasks} == {
        "scrape": {"save_raw"},
        "save_raw": {"clean"},
        "clean": {"save_cleaned"},
        "save_cleaned": set(),
    }


def test_scrape_is_never_retried(dag):
    assert dag.get_task("scrape").retries == 0


def test_data_flows_from_the_url_file_to_both_collections(dag, scraped, mongo):
    run(dag)

    assert scraped["requests"] == [[URL_1, URL_2]]
    assert stored(mongo.companies_raw) == [RECORD_1, RECORD_2]
    assert stored(mongo.companies_cleaned) == [
        {
            "cin": cin,
            "company_name": "Example Limited",
            "company_status": "Active",
            "date_of_incorporation": "2015-08-19",
            "source_url": url,
        }
        for cin, url in [("U12345KA2015PTC000001", URL_1), ("U12345KA2015PTC000002", URL_2)]
    ]


def test_record_missing_a_mandatory_field_is_saved_raw_but_not_cleaned(dag, scraped, mongo):
    incomplete = RECORD_2 | {"Company Status": ""}
    scraped["records"] = [RECORD_1, incomplete]

    run(dag)

    assert stored(mongo.companies_raw) == [RECORD_1, incomplete]
    assert [company["source_url"] for company in stored(mongo.companies_cleaned)] == [URL_1]


def test_rerun_creates_no_duplicates(dag, scraped, mongo):
    run(dag)
    run(dag)
    assert len(stored(mongo.companies_raw)) == 2
    assert len(stored(mongo.companies_cleaned)) == 2


def test_later_invalid_scrape_keeps_the_last_valid_company(dag, scraped, mongo):
    run(dag)
    before = stored(mongo.companies_cleaned)
    scraped["records"] = [RECORD_1 | {"Name": ""}, RECORD_2 | {"CIN": "broken"}]

    run(dag)

    assert stored(mongo.companies_cleaned) == before


def test_zero_scraped_records_fail_the_scrape_task(dag, scraped):
    scraped["records"] = []
    with pytest.raises(RuntimeError, match="no records"):
        dag.get_task("scrape").python_callable()


def test_url_file_without_urls_fails_before_scraping(module, dag, scraped):
    module.URLS_FILE.write_text("# no URLs yet\n", encoding="utf-8")
    with pytest.raises(ValueError, match="urls.txt"):
        dag.get_task("scrape").python_callable()
    assert scraped["requests"] == []


@pytest.mark.parametrize(
    "task_id, args", [("save_raw", [[RECORD_1]]), ("save_cleaned", [[{"cin": "x"}]])]
)
def test_database_failure_is_not_swallowed(dag, monkeypatch, task_id, args):
    def unreachable():
        raise ConnectionError("down")

    monkeypatch.setattr(database, "get_database", unreachable)
    with pytest.raises(ConnectionError):
        dag.get_task(task_id).python_callable(*args)
