"""Strict Pydantic input models for the read-only GSC surface.

Every model fails closed on unknown fields and validates allowlisted values.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# --- Allowlists (Google Search Console API v1) -------------------------------

DIMENSIONS = ("query", "page", "country", "device", "date", "searchAppearance", "hour")
FILTER_DIMENSIONS = ("country", "device", "page", "query", "searchAppearance")
SEARCH_TYPES = ("web", "image", "video", "news", "discover", "googleNews")
DATA_STATES = ("final", "all", "hourly_all")
AGGREGATION_TYPES = ("auto", "byPage", "byProperty", "byNewsShowcase")
FILTER_OPERATORS = (
    "equals",
    "notEquals",
    "contains",
    "notContains",
    "includingRegex",
    "excludingRegex",
)

# --- Friendly MCP value -> exact discovery-schema enum ------------------------

_API_DIMENSIONS = {
    "query": "QUERY",
    "page": "PAGE",
    "country": "COUNTRY",
    "device": "DEVICE",
    "date": "DATE",
    "searchAppearance": "SEARCH_APPEARANCE",
    "hour": "HOUR",
}
_API_SEARCH_TYPES = {
    "web": "WEB",
    "image": "IMAGE",
    "video": "VIDEO",
    "news": "NEWS",
    "discover": "DISCOVER",
    "googleNews": "GOOGLE_NEWS",
}
_API_DATA_STATES = {
    "final": "FINAL",
    "all": "ALL",
    "hourly_all": "HOURLY_ALL",
}
_API_AGGREGATION_TYPES = {
    "auto": "AUTO",
    "byPage": "BY_PAGE",
    "byProperty": "BY_PROPERTY",
    "byNewsShowcase": "BY_NEWS_SHOWCASE_PANEL",
}
_API_FILTER_DIMENSIONS = {
    "country": "COUNTRY",
    "device": "DEVICE",
    "page": "PAGE",
    "query": "QUERY",
    "searchAppearance": "SEARCH_APPEARANCE",
}
_API_FILTER_OPERATORS = {
    "equals": "EQUALS",
    "notEquals": "NOT_EQUALS",
    "contains": "CONTAINS",
    "notContains": "NOT_CONTAINS",
    "includingRegex": "INCLUDING_REGEX",
    "excludingRegex": "EXCLUDING_REGEX",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class StrictModel(BaseModel):
    """Base model: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


def _validate_iso_date(value: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError(f"date must be YYYY-MM-DD, got {value!r}")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid calendar date {value!r}") from exc
    return value


class DateRange(StrictModel):
    """Valid `YYYY-MM-DD` pair with start_date <= end_date."""

    start_date: str
    end_date: str

    @field_validator("start_date", "end_date")
    @classmethod
    def _iso(cls, v: str) -> str:
        return _validate_iso_date(v)

    @model_validator(mode="after")
    def _ordered(self) -> "DateRange":
        if self.start_date > self.end_date:
            raise ValueError("start_date must be <= end_date")
        return self


class SearchAnalyticsFilter(StrictModel):
    """One dimension filter with an allowed operator."""

    dimension: Literal[FILTER_DIMENSIONS]  # type: ignore[valid-type]
    operator: Literal[FILTER_OPERATORS] = "equals"  # type: ignore[valid-type]
    expression: str = Field(min_length=1, max_length=2048)


class FilterGroup(StrictModel):
    """AND-group of filters; Search Console supports only AND grouping here."""

    filters: list[SearchAnalyticsFilter] = Field(min_length=1, max_length=40)


class SearchAnalyticsQuery(DateRange):
    """Strict searchanalytics.query request contract."""

    site_url: str = Field(min_length=1, max_length=2048)
    dimensions: list[Literal[DIMENSIONS]] = Field(default=["query"], max_length=3)  # type: ignore[valid-type]
    type: Literal[SEARCH_TYPES] = "web"  # type: ignore[valid-type]
    data_state: Literal[DATA_STATES] = "all"  # type: ignore[valid-type]
    aggregation_type: Literal[AGGREGATION_TYPES] = "auto"  # type: ignore[valid-type]
    row_limit: int = Field(default=1000, ge=1, le=25000)
    start_row: int = Field(default=0, ge=0)
    dimension_filter_groups: list[FilterGroup] = Field(default_factory=list, max_length=1)

    @field_validator("site_url")
    @classmethod
    def _site(cls, v: str) -> str:
        if not re.match(r"^https?://\S+$|^sc-domain:\S+$", v):
            raise ValueError("site_url must be an http(s) URL or sc-domain:...")
        return v

    @field_validator("dimensions")
    @classmethod
    def _unique_dims(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("dimensions must be unique")
        return v

    @model_validator(mode="after")
    def _hour_requires_hourly_all(self) -> "SearchAnalyticsQuery":
        if "hour" in self.dimensions and self.data_state != "hourly_all":
            raise ValueError(
                "the 'hour' dimension requires data_state='hourly_all'"
            )
        return self

    def to_api_request(self) -> dict:
        """Build the API request body with only allowlisted fields.

        Field names keep the discovery schema casing while enum values are
        translated from the friendly lowercase/camel MCP inputs to the exact
        discovery-schema enums (QUERY/PAGE/..., WEB/..., FINAL/ALL/...,
        AUTO/BY_PAGE/..., EQUALS/..., groupType AND).
        """
        body: dict = {
            "startDate": self.start_date,
            "endDate": self.end_date,
            "type": _API_SEARCH_TYPES[self.type],
            "dataState": _API_DATA_STATES[self.data_state],
            "aggregationType": _API_AGGREGATION_TYPES[self.aggregation_type],
            "rowLimit": self.row_limit,
            "startRow": self.start_row,
        }
        if self.dimensions:
            body["dimensions"] = [
                _API_DIMENSIONS[d] for d in self.dimensions
            ]
        if self.dimension_filter_groups:
            body["dimensionFilterGroups"] = [
                {
                    "groupType": "AND",
                    "filters": [
                        {
                            "dimension": _API_FILTER_DIMENSIONS[f.dimension],
                            "operator": _API_FILTER_OPERATORS[f.operator],
                            "expression": f.expression,
                        }
                        for f in g.filters
                    ],
                }
                for g in self.dimension_filter_groups
            ]
        return body


class SitemapRead(StrictModel):
    """Read-only sitemaps.list input."""

    site_url: str = Field(min_length=1, max_length=2048)

    @field_validator("site_url")
    @classmethod
    def _site(cls, v: str) -> str:
        if not re.match(r"^https?://\S+$|^sc-domain:\S+$", v):
            raise ValueError("site_url must be an http(s) URL or sc-domain:...")
        return v


class UrlInspection(StrictModel):
    """Read-only urlInspection.index.inspect input."""

    site_url: str = Field(min_length=1, max_length=2048)
    inspection_url: str = Field(min_length=1, max_length=2048)
    language_code: str = Field(default="en", pattern=r"^[a-zA-Z]{2}(-[a-zA-Z]{2,4})?$")

    @field_validator("site_url")
    @classmethod
    def _site(cls, v: str) -> str:
        if not re.match(r"^https?://\S+$|^sc-domain:\S+$", v):
            raise ValueError("site_url must be an http(s) URL or sc-domain:...")
        return v

    @field_validator("inspection_url")
    @classmethod
    def _url(cls, v: str) -> str:
        if not re.match(r"^https?://\S+$", v):
            raise ValueError("inspection_url must be an http(s) URL")
        return v


__all__ = [
    "AGGREGATION_TYPES",
    "DATA_STATES",
    "DIMENSIONS",
    "FILTER_DIMENSIONS",
    "FILTER_OPERATORS",
    "SEARCH_TYPES",
    "DateRange",
    "FilterGroup",
    "SearchAnalyticsFilter",
    "SearchAnalyticsQuery",
    "SitemapRead",
    "UrlInspection",
]
