from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from src.models import JobListing
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class LeverScraper(BaseScraper):
    name = "lever"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        boards = settings["companies"].get("lever_boards", [])
        results: list[JobListing] = []

        for board in boards:
            company_name = board["name"]
            slug = board["slug"]
            url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
            try:
                resp = self.session.get(url, timeout=15)
                if resp.status_code != 200:
                    logger.debug("Lever %s returned %s", slug, resp.status_code)
                    self.polite_sleep(0.5)
                    continue

                postings = resp.json()
                if not isinstance(postings, list):
                    continue

                for item in postings:
                    title = item.get("text", "").strip()
                    job_url = item.get("hostedUrl") or item.get("applyUrl") or ""
                    categories = item.get("categories") or {}
                    loc = categories.get("location") or "Unspecified"
                    workplace = item.get("workplaceType") or ""
                    if workplace.lower() == "remote" and "remote" not in loc.lower():
                        loc = f"{loc} (Remote)".strip()

                    desc_parts = [item.get("descriptionPlain") or html_to_text(item.get("description", ""))]
                    for lst in item.get("lists") or []:
                        desc_parts.append(lst.get("text", ""))
                        desc_parts.append(html_to_text(lst.get("content", "")))
                    desc_parts.append(item.get("additionalPlain") or html_to_text(item.get("additional", "")))
                    desc = " ".join(p for p in desc_parts if p).strip()

                    if not title or not job_url:
                        continue

                    posted_at = None
                    if item.get("createdAt"):
                        try:
                            posted_at = datetime.fromtimestamp(item["createdAt"] / 1000, tz=timezone.utc)
                        except Exception:
                            posted_at = None

                    jtype, is_ppo = infer_job_type(title, desc)
                    is_remote = "remote" in loc.lower() or workplace.lower() == "remote"
                    results.append(
                        JobListing(
                            title=title,
                            company=company_name,
                            url=job_url.strip(),
                            source=f"Lever ({company_name})",
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            posted_at=posted_at,
                            is_remote=is_remote,
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.warning("Lever scrape failed for %s: %s", company_name, exc)
            self.polite_sleep()

        logger.info("Lever collected %d raw listings across %d boards", len(results), len(boards))
        return results
