from __future__ import annotations

import logging
import math
from typing import Any

from src.models import JobListing
from src.scrapers.base import BaseScraper, infer_job_type

logger = logging.getLogger(__name__)


def _clean_nan(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    return val


class JobSpyScraper(BaseScraper):
    """Scrapes Indeed India, Naukri, and Glassdoor via python-jobspy across progressive waves."""

    name = "jobspy_boards"

    WAVE_QUERIES = {
        1: [
            ("software engineer intern 2027", "India", 168, 20),
            ("java spring boot fresher", "India", 168, 20),
            ("full stack developer fresher", "India", 168, 20),
            ("backend developer intern", "India", 168, 20),
        ],
        2: [
            ("2027 batch software", "India", 336, 25),
            ("graduate engineer trainee software", "India", 336, 25),
            ("android kotlin developer intern", "India", 336, 20),
            ("python developer fresher", "India", 336, 25),
            ("react node developer intern", "India", 336, 20),
            ("associate software engineer fresher", "India", 336, 25),
            ("sde intern", "India", 336, 25),
            ("ai llm engineer intern", "India", 336, 20),
        ],
        3: [
            ("software engineer fresher", "Pune, India", 720, 25),
            ("software engineer fresher", "Bengaluru, India", 720, 25),
            ("software engineer fresher", "Hyderabad, India", 720, 25),
            ("software engineer fresher", "Mumbai, India", 720, 25),
            ("software engineer fresher", "Noida, India", 720, 25),
            ("software engineer intern", "Remote, India", 720, 25),
        ],
    }

    def scrape(self, settings: dict[str, Any], wave: int = 1) -> list[JobListing]:
        try:
            from jobspy import scrape_jobs
        except ImportError:
            logger.warning("python-jobspy not installed; skipping Indeed/Naukri/Glassdoor")
            return []

        queries = self.WAVE_QUERIES.get(wave, self.WAVE_QUERIES[1])
        results: list[JobListing] = []
        seen_urls: set[str] = set()

        for search_term, location, hours_old, count in queries:
            try:
                df = scrape_jobs(
                    site_name=["indeed", "naukri", "glassdoor"],
                    search_term=search_term,
                    location=location,
                    results_wanted=count,
                    hours_old=hours_old,
                    country_indeed="India",
                    verbose=0,
                )
                if df is None or df.empty:
                    continue

                for _, row in df.iterrows():
                    title = str(_clean_nan(row.get("title")) or "").strip()
                    company = str(_clean_nan(row.get("company")) or "Unknown").strip()
                    job_url = str(_clean_nan(row.get("job_url_direct")) or _clean_nan(row.get("job_url")) or "").strip()
                    if not title or not job_url or job_url in seen_urls:
                        continue
                    seen_urls.add(job_url)

                    site = str(_clean_nan(row.get("site")) or "jobspy").title()
                    loc = str(_clean_nan(row.get("location")) or location).strip()
                    desc = str(_clean_nan(row.get("description")) or "").strip()
                    exp_range = _clean_nan(row.get("experience_range"))
                    if exp_range:
                        desc = f"Experience required: {exp_range}. {desc}"

                    min_amt = _clean_nan(row.get("min_amount"))
                    max_amt = _clean_nan(row.get("max_amount"))
                    interval = str(_clean_nan(row.get("interval")) or "yearly").lower()
                    currency = str(_clean_nan(row.get("currency")) or "INR").upper()

                    sal_raw = None
                    stipend_raw = None
                    if min_amt or max_amt:
                        lo = int(float(min_amt)) if min_amt else int(float(max_amt))
                        hi = int(float(max_amt)) if max_amt else lo
                        if interval in ("monthly", "month"):
                            stipend_raw = f"{currency} {lo}-{hi}/month"
                        else:
                            sal_raw = f"{currency} {lo}-{hi}/year"

                    is_remote = bool(_clean_nan(row.get("is_remote"))) or "remote" in loc.lower()
                    jtype, is_ppo = infer_job_type(title, desc)

                    results.append(
                        JobListing(
                            title=title,
                            company=company,
                            url=job_url,
                            source=site,
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            salary_raw=sal_raw,
                            stipend_raw=stipend_raw,
                            experience_raw=str(exp_range) if exp_range else None,
                            is_remote=is_remote,
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("JobSpy query '%s' (%s) wave %d error: %s", search_term, location, wave, exc)
            self.polite_sleep(1.2)

        logger.info("JobSpy (wave %d) collected %d raw listings", wave, len(results))
        return results
