from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class GreenhouseScraper(BaseScraper):
    name = "greenhouse"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        boards = settings["companies"].get("greenhouse_boards", [])
        results: list[JobListing] = []

        for board in boards:
            company_name = board["name"]
            slug = board["slug"]
            url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
            try:
                resp = self.session.get(url, timeout=15)
                if resp.status_code != 200:
                    logger.debug("Greenhouse %s returned %s", slug, resp.status_code)
                    self.polite_sleep(0.5)
                    continue

                jobs = resp.json().get("jobs", [])
                for item in jobs:
                    title = item.get("title", "").strip()
                    job_url = item.get("absolute_url", "").strip()
                    loc = (item.get("location") or {}).get("name", "") or "Unspecified"
                    desc = html_to_text(item.get("content", ""))
                    if not title or not job_url:
                        continue

                    posted_at = None
                    if item.get("updated_at"):
                        try:
                            posted_at = dt_parser.parse(item["updated_at"])
                        except Exception:
                            posted_at = None

                    jtype, is_ppo = infer_job_type(title, desc)
                    is_remote = any(k in loc.lower() for k in ("remote", "wfh", "anywhere"))
                    results.append(
                        JobListing(
                            title=title,
                            company=company_name,
                            url=job_url,
                            source=f"Greenhouse ({company_name})",
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            posted_at=posted_at,
                            is_remote=is_remote,
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.warning("Greenhouse scrape failed for %s: %s", company_name, exc)
            self.polite_sleep()

        logger.info("Greenhouse collected %d raw listings across %d boards", len(results), len(boards))
        return results
