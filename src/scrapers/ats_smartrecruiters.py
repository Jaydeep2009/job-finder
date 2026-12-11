from __future__ import annotations

import logging
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class SmartRecruitersScraper(BaseScraper):
    name = "smartrecruiters"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        boards = settings["companies"].get("smartrecruiters_boards", [])
        results: list[JobListing] = []

        for board in boards:
            company_name = board["name"]
            slug = board["slug"]
            url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
            try:
                for offset in (0, 100):
                    resp = self.session.get(
                        url,
                        params={"country": "in", "limit": 100, "offset": offset},
                        timeout=15,
                    )
                    if resp.status_code != 200:
                        break
                    data = resp.json()
                    content = data.get("content", [])
                    if not content:
                        break

                    for item in content:
                        title = item.get("name", "").strip()
                        posting_id = item.get("id")
                        if not title or not posting_id:
                            continue

                        loc_obj = item.get("location") or {}
                        city = loc_obj.get("city", "")
                        country = loc_obj.get("country", "")
                        remote_flag = bool(loc_obj.get("remote"))
                        loc = ", ".join(p for p in (city, country.upper() if country else "") if p) or "India"
                        if remote_flag and "remote" not in loc.lower():
                            loc = f"{loc} (Remote)"

                        job_url = f"https://jobs.smartrecruiters.com/{slug}/{posting_id}"
                        posted_at = None
                        if item.get("releasedDate"):
                            try:
                                posted_at = dt_parser.parse(item["releasedDate"])
                            except Exception:
                                posted_at = None

                        exp_level = ((item.get("experienceLevel") or {}).get("label") or "").strip()
                        dept = ((item.get("department") or {}).get("label") or "").strip()

                        # Fetch detail description only for candidate-relevant titles to save calls
                        title_l = title.lower()
                        desc = f"{dept} {exp_level}".strip()
                        if any(k in title_l for k in ("software", "engineer", "developer", "intern", "java", "backend", "full", "kotlin", "python", "data", "ai", "sde", "trainee", "graduate")):
                            try:
                                detail_resp = self.session.get(f"{url}/{posting_id}", timeout=12)
                                if detail_resp.status_code == 200:
                                    sections = (detail_resp.json().get("jobAd") or {}).get("sections") or {}
                                    parts = [
                                        html_to_text((sections.get(s) or {}).get("text", ""))
                                        for s in ("jobDescription", "qualifications", "additionalInformation")
                                    ]
                                    desc = " ".join(p for p in parts if p).strip() or desc
                                self.polite_sleep(0.35)
                            except Exception:
                                pass

                        jtype, is_ppo = infer_job_type(title, desc)
                        results.append(
                            JobListing(
                                title=title,
                                company=company_name,
                                url=job_url,
                                source=f"SmartRecruiters ({company_name})",
                                location=loc,
                                description=desc[:6000],
                                job_type=jtype,
                                posted_at=posted_at,
                                experience_raw=exp_level or None,
                                is_remote=remote_flag or "remote" in loc.lower(),
                                is_ppo=is_ppo,
                            )
                        )
                    if len(content) < 100:
                        break
            except Exception as exc:
                logger.warning("SmartRecruiters scrape failed for %s: %s", company_name, exc)
            self.polite_sleep()

        logger.info("SmartRecruiters collected %d raw listings across %d boards", len(results), len(boards))
        return results
