"""MongoDB connection and upserts for raw and cleaned company records."""

import logging
import os

from pymongo import MongoClient
from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)


def get_database():
    """Return the pipeline database, or raise ConnectionError if it is unreachable."""
    uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    name = os.getenv("MONGO_DB", "company_data")
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        # MongoClient connects lazily, so ping to find connection problems now.
        client.admin.command("ping")
    except (PyMongoError, ValueError) as error:  # ValueError: bad port in MONGO_URI
        raise ConnectionError(
            f"Cannot connect to MongoDB. Check that it is running and MONGO_URI is correct: {error}"
        ) from error
    return client[name]


def save_raw(db, records):
    """Insert or replace raw records by source_url and return how many were saved."""
    return _upsert(db["companies_raw"], "source_url", records)


def save_cleaned(db, records):
    """Insert or replace cleaned records by cin and return how many were saved.

    Records are not validated here: pass only the output of clean_records. Nothing is
    deleted, so a company's last valid record survives a later invalid scrape.
    """
    return _upsert(db["companies_cleaned"], "cin", records)


def _upsert(collection, key, records):
    collection.create_index(key, unique=True)
    updated = 0
    for record in records:
        result = collection.replace_one({key: record[key]}, record, upsert=True)
        updated += result.matched_count
    logger.info(
        "saved %d records to %s: %d new, %d updated",
        len(records), collection.name, len(records) - updated, updated,
    )
    return len(records)
