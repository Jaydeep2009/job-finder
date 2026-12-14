from __future__ import annotations

import logging
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing, JobType
from src.scrapers.base import BaseScraper, html_to_text

logger = logging.getLogger(__name__)


class UnstopScraper(BaseScraper):
    """Scrapes Unstop public opportunity API (Jobs, Internships, Hiring Challenges)."""

    name = "unstop"

    OPPORTUNITY_TYPES = [
        ("internships", JobType.INTERNSHIP),
        ("jobs", JobType.JOB),
        ("hiring-challenges", JobType.JOB),
    ]

    WAVE_CONFIG = {
        1: (["software"], (1, 2)),
        2: (["java", "backend", "full stack", "python", "android", "2027", "fresher", "developer"], (1, 2, 3)),
        3: ([""], (1, 2, 3, 4, 5, 6)),
    }

    def scrape(self, settings: dict[str, Any], wave: int = 1) -> list[JobListing]:
        results: list[JobListing] = []
        seen_ids: set[str] = set()
        api_url = "https://unstop.com/api/public/opportunity/search-result"
        terms, pages = self.WAVE_CONFIG.get(wave, ([""], (1, 2, 3)))

        for term in terms:
            for opp_type, default_jtype in self.OPPORTUNITY_TYPES:
                for page in pages:
                    try:
                        params = {
                            "opportunity": opp_type,
                            "page": page,
                            "per_page": 25,
                            "oppstatus": "open",
                        }
                        if term:
                            params["searchTerm"] = term
                        resp = self.session.get(
                            api_url,
                            params=params,
                            headers={"Accept": "application/json", "Referer": f"https://unstop.com/{opp_type}"},
                            timeout=15,
                        )
                        if resp.status_code != 200:
                            break
                        data = (resp.json().get("data") or {}).get("data", [])
                        if not data:
                            break

                        for item in data:
                            oid = str(item.get("id") or "")
                            if not oid or oid in seen_ids:
                                continue
                            seen_ids.add(oid)

                            title = (item.get("title") or "").strip()
                            org = ((item.get("organisation") or {}).get("name") or "").strip() or "Unstop Employer"
                            seo_url = (item.get("seo_url") or item.get("public_url") or "").strip()
                            if seo_url and not seo_url.startswith("http"):
                                job_url = f"https://unstop.com/{seo_url.lstrip('/')}"
                            else:
                                job_url = seo_url

                            if not title or not job_url:
                                continue

                            regn = item.get("regnRequirements") or {}
                            end_dt = None
                            end_raw = regn.get("end_regn_dt") or item.get("end_date")
                            if end_raw:
                                try:
                                    end_dt = dt_parser.parse(str(end_raw))
                                except Exception:
                                    end_dt = None

                            job_detail = item.get("jobDetail") or {}
                            locs = job_detail.get("locations") or []
                            if isinstance(locs, list) and locs:
                                loc = ", ".join(str(x) for x in locs[:4])
                            else:
                                loc = str(item.get("region") or "India")
                            work_type = str(job_detail.get("type") or "").lower()
                            is_remote = "remote" in loc.lower() or "wfh" in work_type or "work from home" in loc.lower()

                            min_sal = job_detail.get("min_salary")
                            max_sal = job_detail.get("max_salary")
                            salary_raw = None
                            if min_sal or max_sal:
                                salary_raw = f"{min_sal or ''}-{max_sal or ''}".strip("-")

                            desc_parts = [
                                html_to_text(item.get("details") or ""),
                                f"Skills: {', '.join(str(s) for s in (item.get('skills') or []))}" if item.get("skills") else "",
                            ]
                            if salary_raw:
                                desc_parts.append(f"Compensation field: {salary_raw}")
                            desc = " ".join(p for p in desc_parts if p).strip()

                            combined_l = f"{title} {desc}".lower()
                            has_ppo = "ppo" in combined_l or "pre-placement" in combined_l
                            jtype = default_jtype
                            if opp_type == "internships":
                                jtype = JobType.INTERN_PPO if has_ppo else JobType.INTERNSHIP
                            elif "intern" in title.lower():
                                jtype = JobType.INTERN_PPO if has_ppo else JobType.INTERNSHIP

                            results.append(
                                JobListing(
                                    title=title,
                                    company=org,
                                    url=job_url,
                                    source="Unstop",
                                    location=loc,
                                    description=desc[:6000],
                                    job_type=jtype,
                                    deadline=end_dt,
                                    deadline_raw=str(end_raw) if end_raw else None,
                                    salary_raw=salary_raw,
                                    is_remote=is_remote,
                                    is_ppo=has_ppo,
                                )
                            )
                    except Exception as exc:
                        logger.debug("Unstop %s page %d error: %s", opp_type, page, exc)
                    self.polite_sleep(0.8)

        logger.info("Unstop (wave %d) collected %d raw listings", wave, len(results))
        return results
