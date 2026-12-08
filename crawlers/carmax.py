"""CarMax (Surat, Gujarat) crawler module."""

from __future__ import annotations

from crawlers.base import run_module_cli
from crawlers.cartrade_base import CarTradeExchangeScraper


class CarMaxScraper(CarTradeExchangeScraper):
    source_name = "carmax"
    dealer_name = "CarMax Surat"
    city_region = "Surat, Gujarat"
    base_url = "https://www.carmax.co.in"
    default_delay = 1.5
    detail_workers = 1


Scraper = CarMaxScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
