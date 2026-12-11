from __future__ import annotations

import logging
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing, JobType
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class BigTechScraper(BaseScraper):
    """Scrapes official public JSON endpoints of Microsoft, Amazon, and Atlassian."""

    name = "big_tech"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        results: list[JobListing] = []
        results.extend(self._scrape_microsoft())
        results.extend(self._scrape_amazon())
        results.extend(self._scrape_atlassian())
        logger.info("BigTech collected %d raw listings", len(results))
        return results

    def _scrape_microsoft(self) -> list[JobListing]:
        listings: list[JobListing] = []
        # Microsoft migrated global careers search to apply.careers.microsoft.com (Eightfold PCSX API)
        url = "https://apply.careers.microsoft.com/api/pcsx/search"
        queries = ["Software Engineer Intern", "Software Engineer", "University Graduate"]
        seen_ids: set[str] = set()

        for q in queries:
            try:
                params = {
                    "domain": "microsoft.com",
                    "query": q,
                    "location": "India",
                    "start": 0,
                    "sort_by": "timestamp",
                }
                resp = self.session.get(url, params=params, timeout=15)
                if resp.status_code != 200:
                    continue
                positions = (resp.json().get("data") or {}).get("positions", [])
                for item in positions:
                    job_id = str(item.get("id") or item.get("displayJobId") or "")
                    if not job_id or job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)

                    title = (item.get("name") or "").strip()
                    locs = item.get("locations") or []
                    loc = ", ".join(locs[:3]) if locs else "India"
                    pos_url = item.get("positionUrl") or f"/careers/job/{job_id}"
                    job_url = pos_url if pos_url.startswith("http") else f"https://apply.careers.microsoft.com{pos_url}"
                    desc = html_to_text(item.get("jobDescription", "") or item.get("department", ""))
                    posted_at = None
                    if item.get("postedTs"):
                        try:
                            from datetime import datetime, timezone
                            posted_at = datetime.fromtimestamp(int(item["postedTs"]), tz=timezone.utc)
                        except Exception:
                            pass

                    jtype, is_ppo = infer_job_type(title, desc)
                    listings.append(
                        JobListing(
                            title=title,
                            company="Microsoft",
                            url=job_url,
                            source="Microsoft Careers",
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            posted_at=posted_at,
                            is_remote="remote" in loc.lower(),
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("Microsoft careers query %s error: %s", q, exc)
            self.polite_sleep()
        return listings

    def _scrape_amazon(self) -> list[JobListing]:
        listings: list[JobListing] = []
        url = "https://www.amazon.jobs/en/search.json"
        queries = [
            {"base_query": "Software Development Engineer Intern", "country": "IND", "result_limit": 25},
            {"base_query": "Software Development Engineer", "country": "IND", "result_limit": 25},
            {"base_query": "SDE Intern 2027", "country": "IND", "result_limit": 20},
        ]
        seen_ids: set[str] = set()

        for params in queries:
            try:
                resp = self.session.get(url, params=params, timeout=15)
                if resp.status_code != 200:
                    continue
                for item in resp.json().get("jobs", []):
                    jid = str(item.get("id_icims") or item.get("id") or "")
                    if not jid or jid in seen_ids:
                        continue
                    seen_ids.add(jid)

                    title = (item.get("title") or "").strip()
                    loc = item.get("normalized_location") or item.get("location") or "India"
                    job_path = item.get("job_path") or f"/en/jobs/{jid}"
                    job_url = f"https://www.amazon.jobs{job_path}"
                    desc = html_to_text(
                        f"{item.get('description', '')} {item.get('basic_qualifications', '')} {item.get('preferred_qualifications', '')}"
                    )
                    posted_at = None
                    if item.get("posted_date"):
                        try:
                            posted_at = dt_parser.parse(item["posted_date"])
                        except Exception:
                            pass

                    jtype, is_ppo = infer_job_type(title, desc)
                    listings.append(
                        JobListing(
                            title=title,
                            company="Amazon",
                            url=job_url,
                            source="Amazon Jobs",
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            posted_at=posted_at,
                            is_remote="remote" in loc.lower(),
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("Amazon jobs error: %s", exc)
            self.polite_sleep()
        return listings

    def _scrape_atlassian(self) -> list[JobListing]:
        listings: list[JobListing] = []
        url = "https://www.atlassian.com/endpoint/careers/listings"
        try:
            resp = self.session.get(url, timeout=20)
            if resp.status_code != 200:
                return listings
            data = resp.json()
            if not isinstance(data, list):
                return listings
            for item in data:
                locs = item.get("locations") or []
                loc_str = ", ".join(locs) if isinstance(locs, list) else str(locs)
                loc_l = loc_str.lower()
                if not any(k in loc_l for k in ("india", "bengaluru", "bangalore", "remote")):
                    continue
                title = (item.get("title") or "").strip()
                if not any(k in title.lower() for k in ("software", "engineer", "intern", "developer", "graduate", "sde")):
                    continue
                job_url = item.get("portalUrl") or item.get("applyUrl") or ""
                if not job_url:
                    continue
                desc = html_to_text(f"{item.get('overview', '')} {item.get('responsibilities', '')} {item.get('qualifications', '')}")
                jtype, is_ppo = infer_job_type(title, desc)
                listings.append(
                    JobListing(
                        title=title,
                        company="Atlassian",
                        url=job_url,
                        source="Atlassian Careers",
                        location=loc_str or "Bengaluru, India",
                        description=desc[:6000],
                        job_type=jtype,
                        is_remote="remote" in loc_l,
                        is_ppo=is_ppo,
                    )
                )
        except Exception as exc:
            logger.debug("Atlassian careers error: %s", exc)
        self.polite_sleep()
        return listings
