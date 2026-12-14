from __future__ import annotations

import logging
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import BaseScraper, html_to_text, infer_job_type

logger = logging.getLogger(__name__)


class RemoteBoardsScraper(BaseScraper):
    """Scrapes Remotive, RemoteOK, Himalayas, and Arbeitnow for WFH / Remote roles."""

    name = "remote_boards"

    def scrape(self, settings: dict[str, Any], wave: int = 1) -> list[JobListing]:
        results: list[JobListing] = []
        if wave == 1:
            results.extend(self._scrape_remotive())
            results.extend(self._scrape_remoteok())
            results.extend(self._scrape_himalayas())
            results.extend(self._scrape_arbeitnow())
        elif wave == 2:
            results.extend(self._scrape_arbeitnow(pages=(2, 3, 4)))
        logger.info("RemoteBoards (wave %d) collected %d raw listings", wave, len(results))
        return results

    def _scrape_remotive(self) -> list[JobListing]:
        items: list[JobListing] = []
        try:
            resp = self.session.get(
                "https://remotive.com/api/remote-jobs",
                params={"category": "software-dev", "limit": 60},
                timeout=15,
            )
            if resp.status_code != 200:
                return items
            for job in resp.json().get("jobs", []):
                loc = job.get("candidate_required_location") or "Anywhere (Remote)"
                loc_l = loc.lower()
                if not any(k in loc_l for k in ("worldwide", "anywhere", "india", "apac", "asia", "global")):
                    continue
                title = (job.get("title") or "").strip()
                company = (job.get("company_name") or "").strip()
                url = (job.get("url") or "").strip()
                if not title or not url:
                    continue
                desc = html_to_text(job.get("description", ""))
                posted_at = None
                if job.get("publication_date"):
                    try:
                        posted_at = dt_parser.parse(job["publication_date"])
                    except Exception:
                        pass
                jtype, is_ppo = infer_job_type(title, desc)
                items.append(
                    JobListing(
                        title=title,
                        company=company,
                        url=url,
                        source="Remotive (Remote)",
                        location=f"Remote ({loc})",
                        description=desc[:6000],
                        job_type=jtype,
                        posted_at=posted_at,
                        salary_raw=job.get("salary") or None,
                        is_remote=True,
                        is_ppo=is_ppo,
                    )
                )
        except Exception as exc:
            logger.debug("Remotive error: %s", exc)
        self.polite_sleep()
        return items

    def _scrape_remoteok(self) -> list[JobListing]:
        items: list[JobListing] = []
        try:
            resp = self.session.get("https://remoteok.com/api", timeout=15)
            if resp.status_code != 200:
                return items
            data = resp.json()
            for job in data[1:80]:
                if not isinstance(job, dict):
                    continue
                title = (job.get("position") or "").strip()
                company = (job.get("company") or "").strip()
                url = (job.get("url") or "").strip()
                loc = (job.get("location") or "Worldwide Remote").strip()
                if not title or not url:
                    continue
                loc_l = loc.lower()
                if not any(k in loc_l for k in ("worldwide", "anywhere", "india", "remote", "global", "apac")) and loc_l != "":
                    continue
                desc = html_to_text(job.get("description", ""))
                sal_min = job.get("salary_min")
                sal_max = job.get("salary_max")
                sal_raw = f"${sal_min}-${sal_max}/yr" if (sal_min or sal_max) else None
                jtype, is_ppo = infer_job_type(title, desc)
                items.append(
                    JobListing(
                        title=title,
                        company=company,
                        url=url,
                        source="RemoteOK",
                        location=f"Remote ({loc})",
                        description=desc[:6000],
                        job_type=jtype,
                        salary_raw=sal_raw,
                        is_remote=True,
                        is_ppo=is_ppo,
                    )
                )
        except Exception as exc:
            logger.debug("RemoteOK error: %s", exc)
        self.polite_sleep()
        return items

    def _scrape_himalayas(self) -> list[JobListing]:
        items: list[JobListing] = []
        try:
            resp = self.session.get("https://himalayas.app/jobs/api", params={"limit": 50}, timeout=15)
            if resp.status_code != 200:
                return items
            for job in resp.json().get("jobs", []):
                restrictions = job.get("locationRestrictions") or []
                rest_str = ", ".join(restrictions) if restrictions else "Worldwide"
                rest_l = rest_str.lower()
                if restrictions and not any(k in rest_l for k in ("worldwide", "anywhere", "india", "global", "asia")):
                    continue
                title = (job.get("title") or "").strip()
                company = (job.get("companyName") or "").strip()
                url = (job.get("applicationLink") or job.get("guid") or "").strip()
                if not title or not url:
                    continue
                desc = html_to_text(job.get("description", ""))
                sal_min = job.get("minSalary")
                sal_max = job.get("maxSalary")
                curr = job.get("currency", "USD")
                sal_raw = f"{curr} {sal_min}-{sal_max}/yr" if (sal_min or sal_max) else None
                jtype, is_ppo = infer_job_type(title, desc)
                items.append(
                    JobListing(
                        title=title,
                        company=company,
                        url=url,
                        source="Himalayas (Remote)",
                        location=f"Remote ({rest_str})",
                        description=desc[:6000],
                        job_type=jtype,
                        salary_raw=sal_raw,
                        is_remote=True,
                        is_ppo=is_ppo,
                    )
                )
        except Exception as exc:
            logger.debug("Himalayas error: %s", exc)
        self.polite_sleep()
        return items

    def _scrape_arbeitnow(self, pages: tuple[int, ...] = (1,)) -> list[JobListing]:
        items: list[JobListing] = []
        for page in pages:
            try:
                resp = self.session.get("https://www.arbeitnow.com/api/job-board-api", params={"page": page}, timeout=15)
                if resp.status_code != 200:
                    break
                for job in resp.json().get("data", []):
                    if not job.get("remote"):
                        continue
                    title = (job.get("title") or "").strip()
                    company = (job.get("company_name") or "").strip()
                    url = (job.get("url") or "").strip()
                    loc = (job.get("location") or "Remote").strip()
                    if not title or not url:
                        continue
                    desc = html_to_text(job.get("description", ""))
                    if not any(k in f"{loc} {desc[:600]}".lower() for k in ("worldwide", "anywhere", "india", "remote", "global", "async")):
                        continue
                    jtype, is_ppo = infer_job_type(title, desc)
                    items.append(
                        JobListing(
                            title=title,
                            company=company,
                            url=url,
                            source="Arbeitnow (Remote)",
                            location=f"Remote ({loc})",
                            description=desc[:6000],
                            job_type=jtype,
                            is_remote=True,
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("Arbeitnow page %d error: %s", page, exc)
            self.polite_sleep()
        return items
