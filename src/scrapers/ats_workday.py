from __future__ import annotations

import logging
from typing import Any

from src.models import JobListing
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class WorkdayScraper(BaseScraper):
    name = "workday"

    SEARCH_TERMS = ["Software", "Intern", "Graduate", "Java", "Developer", "Engineer"]

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        boards = settings["companies"].get("workday_boards", [])
        results: list[JobListing] = []
        seen_paths: set[str] = set()

        for board in boards:
            company_name = board["name"]
            base_url = board["base_url"].rstrip("/")
            tenant = board["tenant"]
            site = board["site"]
            api_url = f"{base_url}/wday/cxs/{tenant}/{site}/jobs"

            headers = {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Origin": base_url,
                "Referer": f"{base_url}/{site}",
            }

            for term in self.SEARCH_TERMS:
                try:
                    payload = {
                        "appliedFacets": {},
                        "limit": 20,
                        "offset": 0,
                        "searchText": f"{term} India",
                    }
                    resp = self.session.post(api_url, json=payload, headers=headers, timeout=15)
                    if resp.status_code != 200:
                        # Retry without "India" suffix in case facet handles it
                        payload["searchText"] = term
                        resp = self.session.post(api_url, json=payload, headers=headers, timeout=15)
                        if resp.status_code != 200:
                            break

                    postings = resp.json().get("jobPostings", [])
                    for item in postings:
                        title = (item.get("title") or "").strip()
                        ext_path = (item.get("externalPath") or "").strip()
                        if not title or not ext_path:
                            continue
                        unique_key = f"{company_name}:{ext_path}"
                        if unique_key in seen_paths:
                            continue
                        seen_paths.add(unique_key)

                        loc = (item.get("locationsText") or "India").strip()
                        job_url = f"{base_url}/{site}{ext_path}"
                        posted_text = item.get("postedOn") or ""

                        # Filter early before fetching detail JSON
                        loc_l = loc.lower()
                        title_l = title.lower()
                        if not any(c in loc_l for c in ("india", "pune", "bangalore", "bengaluru", "hyderabad", "mumbai", "noida", "gurgaon", "chennai", "remote", "multiple")):
                            continue
                        if not any(k in title_l for k in ("software", "intern", "developer", "engineer", "graduate", "trainee", "sde", "java", "backend", "full", "kotlin", "python", "ai", "cloud", "mts")):
                            continue

                        desc = f"{posted_text} ".strip()
                        detail_api = f"{base_url}/wday/cxs/{tenant}/{site}{ext_path}"
                        try:
                            dresp = self.session.get(detail_api, headers=headers, timeout=12)
                            if dresp.status_code == 200:
                                dresp.encoding = "utf-8"
                                info = dresp.json().get("jobPostingInfo") or {}
                                desc = html_to_text(info.get("jobDescription", "")) or desc
                                if info.get("externalUrl"):
                                    job_url = info["externalUrl"]
                                if info.get("location"):
                                    loc = info["location"]
                            self.polite_sleep(0.3)
                        except Exception:
                            pass

                        jtype, is_ppo = infer_job_type(title, desc)
                        results.append(
                            JobListing(
                                title=title,
                                company=company_name,
                                url=job_url,
                                source=f"Workday ({company_name})",
                                location=loc,
                                description=desc[:6000],
                                job_type=jtype,
                                is_remote="remote" in loc.lower(),
                                is_ppo=is_ppo,
                            )
                        )
                except Exception as exc:
                    logger.debug("Workday %s term %s error: %s", company_name, term, exc)
                self.polite_sleep(0.45)

        logger.info("Workday collected %d raw listings across %d boards", len(results), len(boards))
        return results
