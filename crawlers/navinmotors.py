"""Navin Motors (Ahmedabad, Gujarat) crawler module."""

from __future__ import annotations

from crawlers.base import run_module_cli
from crawlers.cartrade_base import CarTradeExchangeScraper


class NavinMotorsScraper(CarTradeExchangeScraper):
    source_name = "navinmotors"
    dealer_name = "Navin Motors"
    city_region = "Ahmedabad, Gujarat"
    base_url = "https://www.navinmotors.com"
    default_delay = 1.5
    detail_workers = 1


Scraper = NavinMotorsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
