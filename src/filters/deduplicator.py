from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from rapidfuzz import fuzz

from src.models import JobListing

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gh_src",
    "lever-source",
    "ref",
    "refId",
    "trackingId",
    "trk",
    "fbclid",
    "gclid",
}


def canonicalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    clean_query = [(k, v) for k, v in parse_qsl(parsed.query) if k not in TRACKING_PARAMS]
    clean_path = parsed.path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", urlencode(clean_query), ""))


def _norm_text(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\b(?:pvt|ltd|private|limited|inc|llc|india|technologies|tech|solutions|software)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def make_fingerprint(company: str, title: str) -> str:
    norm = f"{_norm_text(company)}::{_norm_text(title)}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


class Deduplicator:
    def __init__(self, state_path: Path, retention_days: int = 120):
        self.state_path = state_path
        self.retention_days = retention_days
        self.seen_urls: dict[str, dict] = {}
        self.seen_fingerprints: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.state_path.exists():
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.seen_urls = data.get("seen_urls", {})
            self.seen_fingerprints = data.get("seen_fingerprints", {})
        except Exception:
            self.seen_urls = {}
            self.seen_fingerprints = {}

    def is_duplicate(self, job: JobListing) -> bool:
        canon = canonicalize_url(job.final_url or job.url)
        if canon in self.seen_urls:
            return True

        fp = make_fingerprint(job.company, job.title)
        if fp in self.seen_fingerprints:
            return True

        # Fuzzy company+title match against recent entries from same company
        norm_comp = _norm_text(job.company)
        norm_title = _norm_text(job.title)
        for meta in self.seen_fingerprints.values():
            if meta.get("company_norm") == norm_comp:
                if fuzz.token_sort_ratio(norm_title, meta.get("title_norm", "")) >= 88:
                    return True
        return False

    def deduplicate_batch(self, jobs: list[JobListing]) -> list[JobListing]:
        """Removes already-seen jobs AND cross-board duplicates within the current run."""
        unique: list[JobListing] = []
        batch_urls: set[str] = set()
        batch_fps: list[tuple[str, str, str]] = []  # (fp, company_norm, title_norm)

        # Prefer official ATS / Big Tech over aggregators when deduping within batch
        def source_priority(j: JobListing) -> int:
            if any(j.source.startswith(p) for p in ("Microsoft", "Amazon", "Atlassian", "Greenhouse", "Lever", "Ashby", "Workday", "SmartRecruiters")):
                return 0
            if j.source in ("Unstop", "Internshala"):
                return 1
            return 2

        sorted_jobs = sorted(jobs, key=source_priority)
        for job in sorted_jobs:
            if self.is_duplicate(job):
                continue

            canon = canonicalize_url(job.final_url or job.url)
            if canon in batch_urls:
                continue

            fp = make_fingerprint(job.company, job.title)
            nc = _norm_text(job.company)
            nt = _norm_text(job.title)

            is_batch_dup = False
            for existing_fp, ec, et in batch_fps:
                if fp == existing_fp:
                    is_batch_dup = True
                    break
                if ec == nc and fuzz.token_sort_ratio(nt, et) >= 88:
                    is_batch_dup = True
                    break

            if is_batch_dup:
                continue

            batch_urls.add(canon)
            batch_fps.append((fp, nc, nt))
            unique.append(job)

        return unique

    def mark_sent(self, jobs: list[JobListing]) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        for job in jobs:
            canon = canonicalize_url(job.final_url or job.url)
            fp = make_fingerprint(job.company, job.title)
            self.seen_urls[canon] = {
                "title": job.title,
                "company": job.company,
                "sent_at": now_iso,
            }
            self.seen_fingerprints[fp] = {
                "company_norm": _norm_text(job.company),
                "title_norm": _norm_text(job.title),
                "sent_at": now_iso,
            }

    def save(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
        for store in (self.seen_urls, self.seen_fingerprints):
            stale_keys = []
            for k, v in store.items():
                try:
                    ts = datetime.fromisoformat(v["sent_at"])
                    if ts < cutoff:
                        stale_keys.append(k)
                except Exception:
                    pass
            for k in stale_keys:
                del store[k]

        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(
                {"seen_urls": self.seen_urls, "seen_fingerprints": self.seen_fingerprints},
                f,
                indent=2,
            )
