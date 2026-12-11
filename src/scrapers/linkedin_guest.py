from __future__ import annotations

import logging
from typing import Any

from bs4 import BeautifulSoup
from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import BaseScraper, infer_job_type

logger = logging.getLogger(__name__)


class LinkedInGuestScraper(BaseScraper):
    """Scrapes LinkedIn's public guest jobs search endpoint politely across resume queries."""

    name = "linkedin_guest"

    BASE_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        queries = settings["profile"].get("search_queries", [])
        results: list[JobListing] = []
        seen_urls: set[str] = set()

        # Check both India & Remote-India queries (last 7 days: r604800)
        for query in queries:
            for location, f_wt in [("India", ""), ("India", "2")]:  # 2 = Remote
                for start in (0, 25):
                    try:
                        params = {
                            "keywords": query,
                            "location": location,
                            "f_TPR": "r604800",  # Past week
                            "start": start,
                        }
                        if f_wt:
                            params["f_WT"] = f_wt

                        resp = self.session.get(self.BASE_URL, params=params, timeout=15)
                        if resp.status_code == 429:
                            logger.info("LinkedIn guest rate-limited (429); backing off")
                            self.polite_sleep(4.0)
                            break
                        if resp.status_code != 200 or not resp.text.strip():
                            break

                        soup = BeautifulSoup(resp.text, "lxml")
                        cards = soup.select("li")
                        if not cards:
                            break

                        for card in cards:
                            title_el = card.select_one("h3.base-search-card__title")
                            comp_el = card.select_one("h4.base-search-card__subtitle")
                            loc_el = card.select_one("span.job-search-card__location")
                            link_el = card.select_one("a.base-card__full-link")
                            time_el = card.select_one("time")

                            if not title_el or not link_el:
                                continue

                            title = title_el.get_text(" ", strip=True)
                            company = comp_el.get_text(" ", strip=True) if comp_el else "Unknown"
                            loc = loc_el.get_text(" ", strip=True) if loc_el else location
                            if f_wt == "2" and "remote" not in loc.lower():
                                loc = f"{loc} (Remote)"

                            raw_url = link_el.get("href", "").split("?")[0].strip()
                            if not raw_url or raw_url in seen_urls:
                                continue
                            seen_urls.add(raw_url)

                            posted_at = None
                            if time_el and time_el.get("datetime"):
                                try:
                                    posted_at = dt_parser.parse(time_el["datetime"])
                                except Exception:
                                    pass

                            jtype, is_ppo = infer_job_type(title, "")
                            results.append(
                                JobListing(
                                    title=title,
                                    company=company,
                                    url=raw_url,
                                    source="LinkedIn",
                                    location=loc,
                                    description=f"{title} at {company} ({loc})",
                                    job_type=jtype,
                                    posted_at=posted_at,
                                    is_remote=(f_wt == "2") or ("remote" in loc.lower()),
                                    is_ppo=is_ppo,
                                )
                            )
                    except Exception as exc:
                        logger.debug("LinkedIn guest error for '%s': %s", query, exc)
                    self.polite_sleep(1.5)

        logger.info("LinkedIn Guest collected %d raw listings", len(results))
        return results
