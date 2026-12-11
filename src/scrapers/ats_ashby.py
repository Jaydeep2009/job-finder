from __future__ import annotations

import logging
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class AshbyScraper(BaseScraper):
    name = "ashby"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        boards = settings["companies"].get("ashby_boards", [])
        results: list[JobListing] = []

        for board in boards:
            company_name = board["name"]
            slug = board["slug"]
            url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
            try:
                resp = self.session.get(url, timeout=15)
                if resp.status_code != 200:
                    logger.debug("Ashby %s returned %s", slug, resp.status_code)
                    self.polite_sleep(0.5)
                    continue

                jobs = resp.json().get("jobs", [])
                for item in jobs:
                    if item.get("isListed") is False:
                        continue
                    title = item.get("title", "").strip()
                    job_url = item.get("jobUrl") or item.get("applyUrl") or ""
                    loc = item.get("location") or "Unspecified"
                    if item.get("isRemote") and "remote" not in loc.lower():
                        loc = f"{loc} (Remote)".strip()
                    desc = item.get("descriptionPlain") or html_to_text(item.get("descriptionHtml", ""))

                    if not title or not job_url:
                        continue

                    posted_at = None
                    if item.get("publishedAt"):
                        try:
                            posted_at = dt_parser.parse(item["publishedAt"])
                        except Exception:
                            posted_at = None

                    jtype, is_ppo = infer_job_type(title, desc)
                    if (item.get("employmentType") or "").lower() == "intern" and jtype.value == "job":
                        from src.models import JobType
                        jtype = JobType.INTERN_PPO if is_ppo else JobType.INTERNSHIP

                    results.append(
                        JobListing(
                            title=title,
                            company=company_name,
                            url=job_url.strip(),
                            source=f"Ashby ({company_name})",
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            posted_at=posted_at,
                            is_remote=bool(item.get("isRemote")) or "remote" in loc.lower(),
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.warning("Ashby scrape failed for %s: %s", company_name, exc)
            self.polite_sleep()

        logger.info("Ashby collected %d raw listings across %d boards", len(results), len(boards))
        return results
