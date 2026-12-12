"""FastAPI application serving cleaned company records by CIN."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel
from pymongo.errors import PyMongoError

from company_pipeline.cleaner import normalize_cin
from company_pipeline.database import get_database

logger = logging.getLogger(__name__)

app = FastAPI(title="Company Data API")


class CompanyRequest(BaseModel):
    cin: Annotated[str, AfterValidator(normalize_cin)]


@lru_cache
def cleaned_companies():
    """Connect on first use and reuse the connection; failures are not cached."""
    return get_database()["companies_cleaned"]


@app.post("/company")
def get_company(request: CompanyRequest):
    company = cleaned_companies().find_one({"cin": request.cin}, {"_id": 0})
    if company is None:
        return JSONResponse({"error": f"No company found with CIN {request.cin}"}, status_code=404)
    return company


@app.exception_handler(RequestValidationError)
def invalid_request(request, error):
    # FastAPI's default handler echoes the input, which fails with a 500 for values like NaN.
    message = 'Send JSON with a valid 21-character CIN, like {"cin": "U12345KA2015PTC012345"}'
    return JSONResponse({"error": message}, status_code=422)


@app.exception_handler(ConnectionError)
@app.exception_handler(PyMongoError)
def database_unavailable(request, error):
    logger.error("database error: %s", error)
    return JSONResponse({"error": "Database is unavailable, try again later"}, status_code=503)
