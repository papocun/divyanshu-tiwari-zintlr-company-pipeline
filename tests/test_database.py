"""Tests for MongoDB storage, using an in-memory database only."""

import logging
from datetime import datetime, timezone

import mongomock
import pytest
from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError

from company_pipeline import database
from company_pipeline.cleaner import clean_records

CIN = "U12345KA2015PTC012345"
URL = "https://example.test/company"


@pytest.fixture(autouse=True)
def mongo_clients(monkeypatch):
    """Replace the real client in every test and record how it was created."""
    created = []

    def fake_client(uri, **options):
        created.append((uri, options))
        return mongomock.MongoClient()

    monkeypatch.setattr(database, "MongoClient", fake_client)
    monkeypatch.delenv("MONGO_URI", raising=False)
    monkeypatch.delenv("MONGO_DB", raising=False)
    return created


@pytest.fixture
def db():
    return mongomock.MongoClient().company_data


def stored(collection):
    return list(collection.find({}, {"_id": 0}))


def raw_record(**changes):
    return {
        "CIN": CIN,
        "Name": "  Example   Ltd ",
        "Company Status": "Active",
        "Date of Incorporation": "19 Aug 2015",
        "source_url": URL,
        "scraped_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
    } | changes


def test_defaults_to_local_server_and_company_data(mongo_clients):
    assert database.get_database().name == "company_data"
    assert mongo_clients == [("mongodb://localhost:27017", {"serverSelectionTimeoutMS": 5000})]


def test_connection_settings_come_from_environment(monkeypatch, mongo_clients):
    monkeypatch.setenv("MONGO_URI", "mongodb://mongo:27017")
    monkeypatch.setenv("MONGO_DB", "other_db")
    assert database.get_database().name == "other_db"
    assert [uri for uri, _ in mongo_clients] == ["mongodb://mongo:27017"]


@pytest.mark.parametrize(
    "error",
    [
        ServerSelectionTimeoutError("connection refused"),
        ValueError("Port must be an integer"),  # PyMongo's error for a bad port in the URI
    ],
)
def test_connection_failure_is_clear_and_hides_credentials(monkeypatch, error):
    def failing_client(*args, **kwargs):
        raise error

    monkeypatch.setenv("MONGO_URI", "mongodb://user:s3cret@mongo:27017")
    monkeypatch.setattr(database, "MongoClient", failing_client)
    with pytest.raises(ConnectionError) as raised:
        database.get_database()
    assert "Cannot connect to MongoDB" in str(raised.value)
    assert str(error) in str(raised.value)
    assert "s3cret" not in str(raised.value)


def test_raw_record_is_stored_exactly_as_scraped(db):
    record = raw_record(**{"NIC Code: a.b": "1711"})
    assert database.save_raw(db, [record]) == 1
    [saved] = stored(db.companies_raw)
    assert saved.pop("scraped_at").replace(tzinfo=timezone.utc) == record.pop("scraped_at")
    assert saved == record


@pytest.mark.parametrize(
    ("save", "collection", "key"),
    [
        (database.save_raw, "companies_raw", "source_url"),
        (database.save_cleaned, "companies_cleaned", "cin"),
    ],
)
def test_rerun_replaces_the_record_without_duplicates(db, save, collection, key):
    save(db, [{key: "a", "old": 1}, {key: "b"}])
    save(db, [{key: "a", "new": 2}, {key: "b"}])
    assert stored(db[collection]) == [{key: "a", "new": 2}, {key: "b"}]


@pytest.mark.parametrize(
    ("save", "collection", "key"),
    [
        (database.save_raw, "companies_raw", "source_url"),
        (database.save_cleaned, "companies_cleaned", "cin"),
    ],
)
def test_database_itself_rejects_duplicates(db, save, collection, key):
    save(db, [{key: "a"}])
    with pytest.raises(DuplicateKeyError):
        db[collection].insert_one({key: "a"})


def test_invalid_rescrape_updates_raw_but_keeps_last_valid_cleaned(db):
    for raw in (raw_record(), raw_record(Name="")):
        database.save_raw(db, [raw])
        database.save_cleaned(db, clean_records([raw]))

    assert [record["Name"] for record in stored(db.companies_raw)] == [""]
    assert [record["company_name"] for record in stored(db.companies_cleaned)] == ["Example Ltd"]


def test_saving_nothing_keeps_existing_records(db):
    database.save_cleaned(db, [{"cin": CIN}])
    assert database.save_cleaned(db, []) == 0
    assert stored(db.companies_cleaned) == [{"cin": CIN}]


def test_input_records_are_not_mutated(db):
    record = {"cin": CIN}
    database.save_cleaned(db, [record])
    assert record == {"cin": CIN}


def test_save_logs_new_and_updated_counts(db, caplog):
    caplog.set_level(logging.INFO)
    database.save_cleaned(db, [{"cin": "a"}])
    database.save_cleaned(db, [{"cin": "a"}, {"cin": "b"}])
    assert "saved 2 records to companies_cleaned: 1 new, 1 updated" in caplog.text
