"""Best Motors (Ahmedabad, Gujarat) crawler module."""

from __future__ import annotations

from crawlers.base import run_module_cli
from crawlers.cartrade_base import CarTradeExchangeScraper


class BestMotorsScraper(CarTradeExchangeScraper):
    source_name = "bestmotors"
    dealer_name = "Best Motors"
    city_region = "Ahmedabad, Gujarat"
    base_url = "https://www.bestmotors.info"
    default_delay = 1.5
    detail_workers = 1


Scraper = BestMotorsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
