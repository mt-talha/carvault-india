"""R K Motors (Mumbai, Maharashtra) crawler module."""

from __future__ import annotations

from crawlers.base import run_module_cli
from crawlers.cartrade_base import CarTradeExchangeScraper


class RkMotorsScraper(CarTradeExchangeScraper):
    source_name = "rkmotors"
    dealer_name = "R K Motors"
    city_region = "Mumbai, Maharashtra"
    base_url = "https://www.rkmotors.net.in"
    default_delay = 1.5
    detail_workers = 1


Scraper = RkMotorsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
