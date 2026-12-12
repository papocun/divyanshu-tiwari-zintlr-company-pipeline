"""Tests for POST /company, using an in-memory database only."""

import mongomock
import pytest
from fastapi.testclient import TestClient
from pymongo.errors import AutoReconnect

from company_pipeline import api
from company_pipeline.database import save_cleaned

COMPANY = {
    "cin": "U12345KA2015PTC012345",
    "company_name": "Example Technologies Private Limited",
    "company_status": "Active",
    "date_of_incorporation": "2015-08-19",
    "authorized_capital": 1000000,
    "source_url": "https://example.test/company",
}


@pytest.fixture(autouse=True)
def db(monkeypatch):
    """Give the API an in-memory database in every test, so none can reach a real one."""
    memory_db = mongomock.MongoClient().company_data
    save_cleaned(memory_db, [COMPANY])
    monkeypatch.setattr(api, "get_database", lambda: memory_db)
    api.cleaned_companies.cache_clear()
    yield memory_db
    api.cleaned_companies.cache_clear()


@pytest.fixture
def client():
    return TestClient(api.app)


@pytest.mark.parametrize("cin", ["U12345KA2015PTC012345", " u12345ka2015ptc012345 "])
def test_known_cin_returns_the_cleaned_record(client, cin):
    response = client.post("/company", json={"cin": cin})
    assert response.status_code == 200
    assert response.json() == COMPANY  # also proves MongoDB's _id is not exposed


def test_unknown_cin_returns_404(client):
    response = client.post("/company", json={"cin": "L54321MH1999PLC054321"})
    assert response.status_code == 404
    assert response.json() == {"error": "No company found with CIN L54321MH1999PLC054321"}


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"\xff\xfe",
        b"null",
        b"[]",
        b"{}",
        b'{"cin": null}',
        b'{"cin": ""}',
        b'{"cin": "   "}',
        b'{"cin": 12345}',
        b'{"cin": {"$ne": null}}',  # query injection attempt
        b'{"cin": "U12345KA2015PTC01234"}',  # 20 characters
        b'{"cin": NaN}',
        b'{"cin": "\\ud800"}',  # text that cannot be encoded as UTF-8
    ],
)
def test_invalid_input_returns_a_json_error(client, body):
    response = client.post(
        "/company", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code in (400, 422)
    assert list(response.json()) == ["error"]


def test_form_data_is_rejected(client):
    response = client.post("/company", data={"cin": COMPANY["cin"]})
    assert response.status_code == 422
    assert list(response.json()) == ["error"]


def test_unreachable_database_returns_503_then_recovers(client, db, monkeypatch):
    def unreachable():
        raise ConnectionError("mongo:27017 refused")

    monkeypatch.setattr(api, "get_database", unreachable)
    response = client.post("/company", json={"cin": COMPANY["cin"]})
    assert response.status_code == 503
    assert response.json() == {"error": "Database is unavailable, try again later"}

    monkeypatch.setattr(api, "get_database", lambda: db)
    assert client.post("/company", json={"cin": COMPANY["cin"]}).status_code == 200


def test_database_lost_during_lookup_returns_503(client, monkeypatch):
    class LostCollection:
        def find_one(self, *args):
            raise AutoReconnect("mongo:27017 connection closed")

    monkeypatch.setattr(api, "get_database", lambda: {"companies_cleaned": LostCollection()})
    response = client.post("/company", json={"cin": COMPANY["cin"]})
    assert response.status_code == 503
    assert "mongo:27017" not in response.text


def test_connection_is_reused_between_requests(client, db, monkeypatch):
    connections = []
    monkeypatch.setattr(api, "get_database", lambda: connections.append(1) or db)
    for _ in range(3):
        client.post("/company", json={"cin": COMPANY["cin"]})
    assert len(connections) == 1
