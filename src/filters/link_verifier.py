from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from bs4 import BeautifulSoup
from dateutil import parser as dt_parser

from src.models import JobListing
from src.scrapers.base import build_session

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

CLOSED_PHRASES = (
    "this job is no longer available",
    "job is no longer active",
    "no longer accepting applications",
    "this position has been filled",
    "posting has closed",
    "this job posting has expired",
    "job has expired",
    "application deadline has passed",
    "applications are closed",
    "registrations closed",
    "opportunity has ended",
    "could not find the job",
    "job you are looking for is no longer",
    "page not found",
)

DEADLINE_PATTERNS = (
    r"(?:apply\s*by|last\s*date\s*(?:to\s*apply)?|application\s*deadline|deadline|closes?\s*on|registration\s*ends?\s*(?:on)?|valid\s*till|valid\s*until)\s*[:\-–]?\s*"
    r"(\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s,]+\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
)


def parse_deadline_from_text(text: str) -> tuple[Optional[datetime], Optional[str]]:
    for pat in DEADLINE_PATTERNS:
        m = re.search(pat, text, re.I)
        if m:
            raw = m.group(1).strip()
            try:
                dt = dt_parser.parse(raw, dayfirst=True, fuzzy=True)
                if dt.tzinfo is None:
                    # Treat date-only deadlines as end-of-day IST (23:59)
                    dt = dt.replace(hour=23, minute=59, second=0, tzinfo=IST)
                return dt, raw
            except Exception:
                continue
    return None, None


def _extract_jsonld_details(soup: BeautifulSoup) -> tuple[Optional[str], Optional[datetime], Optional[str]]:
    desc_text = None
    valid_through = None
    salary_hint = None

    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else [data]
            for obj in items:
                if not isinstance(obj, dict):
                    continue
                if obj.get("@type") == "JobPosting":
                    if obj.get("description") and not desc_text:
                        desc_text = BeautifulSoup(str(obj["description"]), "lxml").get_text(" ", strip=True)
                    if obj.get("validThrough") and not valid_through:
                        try:
                            vt = dt_parser.parse(str(obj["validThrough"]))
                            if vt.tzinfo is None:
                                vt = vt.replace(hour=23, minute=59, tzinfo=IST)
                            valid_through = vt
                        except Exception:
                            pass
                    base_sal = obj.get("baseSalary")
                    if isinstance(base_sal, dict):
                        val = base_sal.get("value")
                        curr = base_sal.get("currency", "")
                        if isinstance(val, dict):
                            salary_hint = f"{curr} {val.get('minValue', '')}-{val.get('maxValue', '')}/{val.get('unitText', 'YEAR')}"
                        elif val:
                            salary_hint = f"{curr} {val}"
        except Exception:
            continue
    return desc_text, valid_through, salary_hint


class LinkVerifier:
    def __init__(self):
        self.session = build_session()

    def verify_and_enrich(self, job: JobListing, expected_send_time_ist: Optional[datetime] = None) -> tuple[bool, str]:
        """
        Verifies the job URL is live (HTTP 200), not expired/closed, enriches description/deadline
        from the actual page if needed, and ensures deadline >= expected_send_time_ist.
        """
        if expected_send_time_ist is None:
            expected_send_time_ist = datetime.now(IST)

        # Check pre-parsed deadline first
        if job.deadline is not None:
            dl = job.deadline if job.deadline.tzinfo else job.deadline.replace(hour=23, minute=59, tzinfo=IST)
            if dl < expected_send_time_ist:
                return False, f"Deadline already expired ({dl.strftime('%d %b %Y %H:%M IST')})"

        try:
            resp = self.session.get(job.url, timeout=15, allow_redirects=True)
            if resp.status_code >= 400:
                # Some LinkedIn / Workday pages return 999 or 403 to bots on direct GET while still valid;
                # treat 404/410/5xx as definitely dead, and 403/999 with caution only if original source was official API
                if resp.status_code in (404, 410, 400) or resp.status_code >= 500:
                    return False, f"Dead URL (HTTP {resp.status_code})"
                if resp.status_code in (403, 429, 999) and (
                    job.source.startswith("Workday")
                    or job.source.startswith("Greenhouse")
                    or job.source.startswith("Lever")
                    or job.source.startswith("Ashby")
                    or job.source in ("LinkedIn", "Indeed", "Glassdoor", "Naukri")
                ):
                    job.link_verified = True
                    job.final_url = job.url
                    return True, f"Trusted source URL (HTTP {resp.status_code} anti-bot on GET)"
                return False, f"Blocked/Unavailable URL (HTTP {resp.status_code})"

            final_url = str(resp.url)
            final_l = final_url.lower()
            if any(bad in final_l for bad in ("/404", "not-found", "job-expired", "expired-job")):
                return False, f"Redirected to expired/404 page: {final_url}"

            soup = BeautifulSoup(resp.text, "lxml")
            page_text = soup.get_text(" ", strip=True)
            page_l = page_text.lower()

            for phrase in CLOSED_PHRASES:
                if phrase in page_l:
                    return False, f"Job page indicates closed: '{phrase}'"

            # Enrich from JSON-LD or body if description is short (e.g. LinkedIn / Serper)
            jsonld_desc, jsonld_deadline, jsonld_salary = _extract_jsonld_details(soup)
            if jsonld_desc and len(jsonld_desc) > len(job.description):
                job.description = jsonld_desc[:6000]
            elif len(job.description) < 250 and len(page_text) > 300:
                # Extract main JD area for LinkedIn/Internshala/Unstop (prefer actual description body over nav/login boilerplate)
                main_el = soup.select_one(
                    ".show-more-less-html__markup, .description__text, .internship_details, .individual_internship_details, main, article"
                )
                extracted = main_el.get_text(" ", strip=True) if main_el else page_text[:4000]
                if len(extracted) > len(job.description):
                    job.description = extracted[:6000]

            if jsonld_salary and not job.salary_raw:
                job.salary_raw = jsonld_salary

            if job.deadline is None:
                if jsonld_deadline is not None:
                    job.deadline = jsonld_deadline
                else:
                    parsed_dl, dl_raw = parse_deadline_from_text(page_text[:8000])
                    if parsed_dl is not None:
                        job.deadline = parsed_dl
                        job.deadline_raw = dl_raw

            # Enforce deadline >= expected email send time
            if job.deadline is not None:
                dl = job.deadline if job.deadline.tzinfo else job.deadline.replace(hour=23, minute=59, tzinfo=IST)
                job.deadline = dl
                if dl < expected_send_time_ist:
                    return False, f"Deadline {dl.strftime('%d %b %Y')} is before email delivery time"
                if dl <= expected_send_time_ist + timedelta(hours=48):
                    job.urgent_deadline = True

            job.link_verified = True
            job.final_url = final_url
            return True, "Verified active"
        except Exception as exc:
            return False, f"Verification request error: {exc}"
