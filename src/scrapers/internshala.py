from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.models import JobListing, JobType
from src.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class InternshalaScraper(BaseScraper):
    """Scrapes Internshala for CS/Software internships (15k+) and fresher jobs (7LPA+)."""

    name = "internshala"

    INTERNSHIP_URLS = [
        "https://internshala.com/internships/computer-science-internship/",
        "https://internshala.com/internships/backend-development-internship/",
        "https://internshala.com/internships/java-development-internship/",
        "https://internshala.com/internships/full-stack-development-internship/",
        "https://internshala.com/internships/android-app-development-internship/",
        "https://internshala.com/internships/software-development-internship/",
        "https://internshala.com/internships/work-from-home-computer-science-internships/",
    ]

    JOB_URLS = [
        "https://internshala.com/jobs/computer-science-jobs/",
        "https://internshala.com/jobs/software-development-jobs/",
        "https://internshala.com/jobs/backend-development-jobs/",
        "https://internshala.com/jobs/java-jobs/",
        "https://internshala.com/jobs/full-stack-development-jobs/",
    ]

    EXTRA_INTERNSHIP_URLS = [
        "https://internshala.com/internships/python-django-internship/",
        "https://internshala.com/internships/node-js-development-internship/",
        "https://internshala.com/internships/react-internship/",
        "https://internshala.com/internships/web-development-internship/",
        "https://internshala.com/internships/mobile-app-development-internship/",
        "https://internshala.com/internships/artificial-intelligence-ai-internship/",
    ]

    EXTRA_JOB_URLS = [
        "https://internshala.com/jobs/fresher-jobs/",
        "https://internshala.com/jobs/python-jobs/",
        "https://internshala.com/jobs/react-jobs/",
        "https://internshala.com/jobs/work-from-home-jobs/",
    ]

    def scrape(self, settings: dict[str, Any], wave: int = 1) -> list[JobListing]:
        results: list[JobListing] = []
        seen_urls: set[str] = set()

        if wave == 1:
            pages = (1,)
            intern_urls = self.INTERNSHIP_URLS
            job_urls = self.JOB_URLS
        elif wave == 2:
            pages = (2, 3, 4)
            intern_urls = self.INTERNSHIP_URLS + self.EXTRA_INTERNSHIP_URLS
            job_urls = self.JOB_URLS + self.EXTRA_JOB_URLS
        else:
            pages = (5, 6, 7)
            intern_urls = self.INTERNSHIP_URLS + self.EXTRA_INTERNSHIP_URLS
            job_urls = self.JOB_URLS + self.EXTRA_JOB_URLS

        for base_url in intern_urls:
            for p in pages:
                page_url = base_url if p == 1 else f"{base_url.rstrip('/')}/page-{p}/"
                found = self._scrape_page(page_url, is_job=False, seen_urls=seen_urls)
                results.extend(found)
                self.polite_sleep(0.9)
                if not found:
                    break

        for base_url in job_urls:
            for p in pages:
                page_url = base_url if p == 1 else f"{base_url.rstrip('/')}/page-{p}/"
                found = self._scrape_page(page_url, is_job=True, seen_urls=seen_urls)
                results.extend(found)
                self.polite_sleep(0.9)
                if not found:
                    break

        logger.info("Internshala (wave %d) collected %d raw listings", wave, len(results))
        return results

    def _scrape_page(self, page_url: str, is_job: bool, seen_urls: set[str]) -> list[JobListing]:
        found: list[JobListing] = []
        try:
            resp = self.session.get(page_url, timeout=18)
            if resp.status_code != 200:
                logger.debug("Internshala %s returned %s", page_url, resp.status_code)
                return found

            soup = BeautifulSoup(resp.text, "lxml")
            cards = soup.select(".individual_internship")
            for card in cards:
                title_el = card.select_one("a.job-title-href, h3.job-internship-name a, .profile a")
                company_el = card.select_one(".company-name, p.company-name")
                if not title_el:
                    continue

                title = title_el.get_text(" ", strip=True)
                href = title_el.get("href", "").strip()
                if not href:
                    continue
                full_url = urljoin("https://internshala.com", href.split("?")[0])
                if full_url in seen_urls:
                    continue
                seen_urls.add(full_url)

                company = company_el.get_text(" ", strip=True) if company_el else "Unknown Company"
                loc_el = card.select_one(".locations, #location_names, .row-1-item.locations")
                location = loc_el.get_text(" ", strip=True) if loc_el else "India"

                stipend_el = card.select_one(".stipend, .desktop-text, .salary")
                comp_text = stipend_el.get_text(" ", strip=True) if stipend_el else ""
                if not comp_text:
                    # Fallback scan inside card text
                    card_txt = card.get_text(" ", strip=True)
                    m = re.search(r"(₹\s*[\d,]+\s*(?:-\s*[\d,]+)?\s*(?:/month|LPA|/year)?)", card_txt, re.I)
                    if m:
                        comp_text = m.group(1)

                card_full_text = card.get_text(" ", strip=True)
                has_ppo = bool(re.search(r"\b(?:ppo|job offer|pre[- ]placement)\b", card_full_text, re.I))
                is_remote = any(k in location.lower() for k in ("work from home", "remote", "wfh"))

                if is_job:
                    jtype = JobType.JOB
                else:
                    jtype = JobType.INTERN_PPO if has_ppo else JobType.INTERNSHIP

                found.append(
                    JobListing(
                        title=title,
                        company=company,
                        url=full_url,
                        source="Internshala",
                        location=location,
                        description=f"{card_full_text} | Compensation: {comp_text}",
                        job_type=jtype,
                        salary_raw=comp_text if is_job else None,
                        stipend_raw=comp_text if not is_job else None,
                        is_remote=is_remote,
                        is_ppo=has_ppo,
                    )
                )
        except Exception as exc:
            logger.debug("Internshala scrape error on %s: %s", page_url, exc)
        return found
