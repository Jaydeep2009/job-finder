from __future__ import annotations

import logging
import random
import re
import time
from typing import Any, Optional

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.models import JobListing, JobType

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def build_session() -> requests.Session:
    session = requests.Session()
    retries = Retry(
        total=2,
        backoff_factor=0.8,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST", "HEAD"],
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(DEFAULT_HEADERS)
    return session


def html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    import html as html_lib
    # Unescape twice in case ATS (e.g., Greenhouse) stores escaped HTML entities inside JSON
    unescaped = html_lib.unescape(html_lib.unescape(raw_html))
    soup = BeautifulSoup(unescaped, "lxml")
    text = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def infer_job_type(title: str, description: str = "") -> tuple[JobType, bool]:
    title_l = title.lower()
    combined_l = f"{title} {description[:1500]}".lower()

    is_intern_title = any(
        kw in title_l
        for kw in ("intern", "internship", "apprentice", "trainee intern", "summer analyst", "co-op")
    )
    has_ppo = any(
        kw in combined_l
        for kw in (
            "ppo",
            "pre-placement offer",
            "pre placement offer",
            "convert to full time",
            "convert to full-time",
            "conversion to fte",
            "intern + fte",
            "internship + fte",
            "internship leading to full",
        )
    )
    if is_intern_title and has_ppo:
        return JobType.INTERN_PPO, True
    if is_intern_title:
        return JobType.INTERNSHIP, False
    return JobType.JOB, has_ppo


class BaseScraper:
    name: str = "base"

    def __init__(self, session: Optional[requests.Session] = None, delay_range: tuple[float, float] = (0.8, 2.0)):
        self.session = session or build_session()
        self.delay_range = delay_range

    def polite_sleep(self, multiplier: float = 1.0) -> None:
        lo, hi = self.delay_range
        if hi <= 0:
            return
        time.sleep(random.uniform(lo, hi) * multiplier)

    def scrape(self, settings: dict[str, Any]) -> list[JobListing]:
        raise NotImplementedError
