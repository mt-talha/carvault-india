"""Backward-compatible facade re-exporting crawler classes and helpers."""

from crawlers import CRAWLER_REGISTRY as SCRAPER_REGISTRY
from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    first_text,
    infer_make_model,
    parse_int,
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
    xpath_class,
)
from crawlers.bestmotors import BestMotorsScraper
from crawlers.jollymotors import JollyMotorsScraper
from crawlers.kamdhenucars import KamdhenuScraper
from crawlers.navinmotors import NavinMotorsScraper
from etl import main

__all__ = [
    "SCRAPER_REGISTRY",
    "BaseDealerScraper",
    "CarListing",
    "KamdhenuScraper",
    "NavinMotorsScraper",
    "BestMotorsScraper",
    "JollyMotorsScraper",
    "clean_text",
    "dedupe_preserve_order",
    "first_text",
    "infer_make_model",
    "parse_int",
    "parse_owner_number",
    "parse_price_inr",
    "parse_year_from_text",
    "xpath_class",
]

if __name__ == "__main__":
    main()
