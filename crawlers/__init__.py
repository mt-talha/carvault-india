"""Registry of all per-dealer crawler modules across India."""

from __future__ import annotations

from crawlers.ascars import AsCarsScraper
from crawlers.autobest import AutobestScraper
from crawlers.autolounge import AutoloungeScraper
from crawlers.base import BaseDealerScraper
from crawlers.bestmotors import BestMotorsScraper
from crawlers.bigboytoyz import BigBoyToyzScraper
from crawlers.carmax import CarMaxScraper
from crawlers.cars24 import Cars24Scraper
from crawlers.carstreet import CarStreetScraper
from crawlers.carwale import CarWaleScraper
from crawlers.cherishcars import CherishCarsScraper
from crawlers.elitecarz import EliteCarzScraper
from crawlers.hariramcars import HariramCarsScraper
from crawlers.harmanmotors import HarmanMotorsScraper
from crawlers.jollymotors import JollyMotorsScraper
from crawlers.kamdhenucars import KamdhenuScraper
from crawlers.luxemoto import LuxeMotoScraper
from crawlers.luxurymotorz import LuxuryMotorzScraper
from crawlers.luxuryride import LuxuryRideScraper
from crawlers.mycar import MyCarScraper
from crawlers.navinmotors import NavinMotorsScraper
from crawlers.newfairdealcarbazar import NewFairDealScraper
from crawlers.rkmotors import RkMotorsScraper
from crawlers.spinny import SpinnyScraper

CRAWLER_REGISTRY: dict[str, type[BaseDealerScraper]] = {
    # Gujarat (Ahmedabad & Surat)
    "kamdhenucars": KamdhenuScraper,
    "navinmotors": NavinMotorsScraper,
    "bestmotors": BestMotorsScraper,
    "jollymotors": JollyMotorsScraper,
    "carmax": CarMaxScraper,
    "hariramcars": HariramCarsScraper,
    # Maharashtra (Mumbai)
    "rkmotors": RkMotorsScraper,
    # Delhi NCR & North India
    "carstreet": CarStreetScraper,
    "autobest": AutobestScraper,
    "luxuryride": LuxuryRideScraper,
    "autolounge": AutoloungeScraper,
    "cherishcars": CherishCarsScraper,
    "elitecarz": EliteCarzScraper,
    "newfairdealcarbazar": NewFairDealScraper,
    "mycar": MyCarScraper,
    # South India (Bengaluru, Hyderabad & Kochi)
    "luxurymotorz": LuxuryMotorzScraper,
    "luxemoto": LuxeMotoScraper,
    "harmanmotors": HarmanMotorsScraper,
    "ascars": AsCarsScraper,
    # Pan-India Multi-City & Platform
    "bigboytoyz": BigBoyToyzScraper,
    "spinny": SpinnyScraper,
    "cars24": Cars24Scraper,
    "carwale": CarWaleScraper,
}

__all__ = ["CRAWLER_REGISTRY", "BaseDealerScraper"]
