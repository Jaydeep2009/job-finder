from __future__ import annotations

import logging
from typing import Any

from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import BaseScraper, infer_job_type

logger = logging.getLogger(__name__)


class OptionalAPIsScraper(BaseScraper):
    """
    Runs additional high-coverage platforms automatically when optional API keys are provided:
    - Adzuna India API (ADZUNA_APP_ID + ADZUNA_APP_KEY)
    - Jooble API (JOOBLE_API_KEY)
    - RapidAPI JSearch / Google for Jobs (RAPIDAPI_KEY)
    - Serper.dev Google Search for ATS + 2027 off-campus links (SERPER_API_KEY)
    """

    name = "optional_apis"

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        env = settings["env"]
        results: list[JobListing] = []

        if env.get("adzuna_app_id") and env.get("adzuna_app_key"):
            results.extend(self._scrape_adzuna(env["adzuna_app_id"], env["adzuna_app_key"]))
        if env.get("jooble_api_key"):
            results.extend(self._scrape_jooble(env["jooble_api_key"]))
        if env.get("rapidapi_key"):
            results.extend(self._scrape_jsearch(env["rapidapi_key"], settings["profile"].get("search_queries", [])))
        if env.get("serper_api_key"):
            results.extend(self._scrape_serper(env["serper_api_key"]))

        logger.info("OptionalAPIs collected %d raw listings", len(results))
        return results

    def _scrape_adzuna(self, app_id: str, app_key: str) -> list[JobListing]:
        items: list[JobListing] = []
        queries = ["software engineer fresher", "java spring boot developer", "software intern"]
        for q in queries:
            try:
                url = "https://api.adzuna.com/v1/api/jobs/in/search/1"
                resp = self.session.get(
                    url,
                    params={
                        "app_id": app_id,
                        "app_key": app_key,
                        "results_per_page": 25,
                        "what": q,
                        "salary_min": 700000,
                        "max_days_old": 7,
                    },
                    timeout=15,
                )
                if resp.status_code != 200:
                    continue
                for r in resp.json().get("results", []):
                    title = (r.get("title") or "").strip()
                    comp = ((r.get("company") or {}).get("display_name") or "Unknown").strip()
                    loc = ((r.get("location") or {}).get("display_name") or "India").strip()
                    job_url = (r.get("redirect_url") or "").strip()
                    desc = (r.get("description") or "").strip()
                    smin, smax = r.get("salary_min"), r.get("salary_max")
                    sal_raw = f"INR {int(smin)}-{int(smax)}/yr" if (smin or smax) else None
                    if not title or not job_url:
                        continue
                    jtype, is_ppo = infer_job_type(title, desc)
                    items.append(
                        JobListing(
                            title=title,
                            company=comp,
                            url=job_url,
                            source="Adzuna India",
                            location=loc,
                            description=desc,
                            job_type=jtype,
                            salary_raw=sal_raw,
                            is_remote="remote" in loc.lower(),
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("Adzuna error: %s", exc)
            self.polite_sleep()
        return items

    def _scrape_jooble(self, api_key: str) -> list[JobListing]:
        items: list[JobListing] = []
        url = f"https://jooble.org/api/{api_key}"
        for kw in ("software engineer fresher", "software engineer intern 2027", "java spring boot"):
            try:
                resp = self.session.post(url, json={"keywords": kw, "location": "India"}, timeout=15)
                if resp.status_code != 200:
                    continue
                for r in resp.json().get("jobs", []):
                    title = (r.get("title") or "").strip()
                    comp = (r.get("company") or "Unknown").strip()
                    loc = (r.get("location") or "India").strip()
                    job_url = (r.get("link") or "").strip()
                    desc = (r.get("snippet") or "").strip()
                    sal = (r.get("salary") or "").strip() or None
                    if not title or not job_url:
                        continue
                    jtype, is_ppo = infer_job_type(title, desc)
                    items.append(
                        JobListing(
                            title=title,
                            company=comp,
                            url=job_url,
                            source="Jooble India",
                            location=loc,
                            description=desc,
                            job_type=jtype,
                            salary_raw=sal,
                            is_remote="remote" in loc.lower(),
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("Jooble error: %s", exc)
            self.polite_sleep()
        return items

    def _scrape_jsearch(self, rapidapi_key: str, queries: list[str]) -> list[JobListing]:
        items: list[JobListing] = []
        url = "https://jsearch.p.rapidapi.com/search"
        headers = {
            "X-RapidAPI-Key": rapidapi_key,
            "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
        }
        # Keep to top 5 focused queries per day to stay comfortably inside free tier monthly quota
        for q in queries[:5]:
            try:
                resp = self.session.get(
                    url,
                    headers=headers,
                    params={"query": q, "page": "1", "num_pages": "1", "date_posted": "week", "country": "in"},
                    timeout=18,
                )
                if resp.status_code != 200:
                    continue
                for r in resp.json().get("data", []):
                    title = (r.get("job_title") or "").strip()
                    comp = (r.get("employer_name") or "Unknown").strip()
                    city = r.get("job_city") or ""
                    country = r.get("job_country") or "IN"
                    is_remote = bool(r.get("job_is_remote"))
                    loc = ", ".join(p for p in (city, country) if p) or "India"
                    if is_remote and "remote" not in loc.lower():
                        loc = f"{loc} (Remote)"
                    job_url = (r.get("job_apply_link") or "").strip()
                    desc = (r.get("job_description") or "").strip()
                    if not title or not job_url:
                        continue
                    smin, smax, curr, period = (
                        r.get("job_min_salary"),
                        r.get("job_max_salary"),
                        r.get("job_salary_currency") or "INR",
                        r.get("job_salary_period") or "YEAR",
                    )
                    sal_raw = f"{curr} {smin}-{smax}/{period}" if (smin or smax) else None
                    deadline = None
                    if r.get("job_offer_expiration_datetime_utc"):
                        try:
                            deadline = dt_parser.parse(r["job_offer_expiration_datetime_utc"])
                        except Exception:
                            pass
                    jtype, is_ppo = infer_job_type(title, desc)
                    items.append(
                        JobListing(
                            title=title,
                            company=comp,
                            url=job_url,
                            source=f"JSearch ({r.get('job_publisher') or 'Google Jobs'})",
                            location=loc,
                            description=desc[:6000],
                            job_type=jtype,
                            deadline=deadline,
                            salary_raw=sal_raw,
                            is_remote=is_remote,
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("JSearch error: %s", exc)
            self.polite_sleep()
        return items

    def _scrape_serper(self, serper_key: str) -> list[JobListing]:
        items: list[JobListing] = []
        url = "https://google.serper.dev/search"
        dorks = [
            'site:boards.greenhouse.io OR site:jobs.lever.co "India" ("intern" OR "2027" OR "fresher") "software"',
            'site:jobs.ashbyhq.com ("India" OR "Remote") ("Software Engineer" OR "Intern")',
            '"2027 batch" ("Software Engineer" OR "SDE Intern") "India" apply',
        ]
        headers = {"X-API-KEY": serper_key, "Content-Type": "application/json"}
        for q in dorks:
            try:
                resp = self.session.post(url, headers=headers, json={"q": q, "num": 15, "tbs": "qdr:w"}, timeout=15)
                if resp.status_code != 200:
                    continue
                for r in resp.json().get("organic", []):
                    title = (r.get("title") or "").strip()
                    link = (r.get("link") or "").strip()
                    snippet = (r.get("snippet") or "").strip()
                    if not title or not link:
                        continue
                    comp = title.split(" - ")[-1].split(" | ")[0].strip()[:60]
                    jtype, is_ppo = infer_job_type(title, snippet)
                    items.append(
                        JobListing(
                            title=title,
                            company=comp,
                            url=link,
                            source="Serper Google Search",
                            location="India / Remote",
                            description=snippet,
                            job_type=jtype,
                            is_remote="remote" in f"{title} {snippet}".lower(),
                            is_ppo=is_ppo,
                        )
                    )
            except Exception as exc:
                logger.debug("Serper error: %s", exc)
            self.polite_sleep()
        return items
