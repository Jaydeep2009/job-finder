from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config_loader import BASE_DIR, DATA_DIR, load_settings
from src.filters.compensation import evaluate_compensation
from src.filters.deduplicator import Deduplicator
from src.filters.eligibility import is_eligible
from src.filters.link_verifier import LinkVerifier
from src.models import JobListing
from src.notifier.emailer import send_digest_email
from src.scoring.confidence import score_listing
from src.scoring.llm_enricher import enrich_top_listings_with_llm
from src.scrapers.ats_ashby import AshbyScraper
from src.scrapers.ats_greenhouse import GreenhouseScraper
from src.scrapers.ats_lever import LeverScraper
from src.scrapers.ats_smartrecruiters import SmartRecruitersScraper
from src.scrapers.ats_workday import WorkdayScraper
from src.scrapers.big_tech import BigTechScraper
from src.scrapers.internshala import InternshalaScraper
from src.scrapers.linkedin_guest import LinkedInGuestScraper
from src.scrapers.optional_apis import OptionalAPIsScraper
from src.scrapers.remote_boards import RemoteBoardsScraper
from src.scrapers.unstop import UnstopScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("job_finder.main")
IST = timezone(timedelta(hours=5, minutes=30))


def _format_duration(seconds: float) -> str:
    mins = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{mins}m {secs}s"


def _already_ran_scheduled_today(now_ist: datetime) -> bool:
    history_path = DATA_DIR / "run_history.json"
    if not history_path.exists():
        return False
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
        today_str = now_ist.strftime("%Y-%m-%d")
        for run in data.get("runs", []):
            if run.get("event") == "schedule" and run.get("date_ist") == today_str:
                return True
    except Exception:
        return False
    return False


def _save_run_history(stats: dict[str, Any]) -> None:
    history_path = DATA_DIR / "run_history.json"
    data = {"runs": []}
    if history_path.exists():
        try:
            data = json.loads(history_path.read_text(encoding="utf-8"))
        except Exception:
            data = {"runs": []}
    data["runs"] = ([stats] + data.get("runs", []))[:30]
    history_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def run_pipeline(
    quick: bool = False,
    dry_run: bool = False,
    min_minutes_override: float | None = None,
    skip_if_scheduled_today: bool = False,
) -> int:
    import os

    settings = load_settings()
    profile = settings["profile"]
    companies_cfg = settings["companies"]
    env = settings["env"]

    if dry_run:
        env["dry_run"] = True

    start_dt_ist = datetime.now(IST)
    gh_event = os.getenv("GITHUB_EVENT_NAME", "local")
    if skip_if_scheduled_today and gh_event == "schedule" and _already_ran_scheduled_today(start_dt_ist):
        logger.info("Scheduled digest already ran and succeeded today (%s IST); skipping backup cron.", start_dt_ist.strftime("%Y-%m-%d"))
        return 0

    min_scrape_mins = 0.0 if quick else (min_minutes_override if min_minutes_override is not None else env["min_scrape_minutes"])
    max_scrape_mins = 5.0 if quick else env["max_scrape_minutes"]

    start_ts = time.monotonic()
    # Expected email delivery time used to ensure no deadline expires before Jaydeep receives the email
    expected_send_ist = start_dt_ist + timedelta(minutes=max(min_scrape_mins, 1.0))

    logger.info(
        "Starting Job Finder run (min_scrape=%.1f min, max_scrape=%.1f min, dry_run=%s)",
        min_scrape_mins,
        max_scrape_mins,
        env["dry_run"],
    )

    # Instantiate scrapers with polite delays (slightly slower in full 30-40 min mode to avoid rate limits)
    delay_mult = 0.25 if quick else 1.35
    scrapers = [
        GreenhouseScraper(delay_range=(0.7 * delay_mult, 1.4 * delay_mult)),
        LeverScraper(delay_range=(0.7 * delay_mult, 1.4 * delay_mult)),
        AshbyScraper(delay_range=(0.7 * delay_mult, 1.4 * delay_mult)),
        SmartRecruitersScraper(delay_range=(0.8 * delay_mult, 1.6 * delay_mult)),
        WorkdayScraper(delay_range=(0.8 * delay_mult, 1.5 * delay_mult)),
        BigTechScraper(delay_range=(1.0 * delay_mult, 2.0 * delay_mult)),
        UnstopScraper(delay_range=(1.0 * delay_mult, 2.0 * delay_mult)),
        InternshalaScraper(delay_range=(1.2 * delay_mult, 2.4 * delay_mult)),
        LinkedInGuestScraper(delay_range=(1.5 * delay_mult, 2.8 * delay_mult)),
        RemoteBoardsScraper(delay_range=(0.8 * delay_mult, 1.5 * delay_mult)),
        OptionalAPIsScraper(delay_range=(0.8 * delay_mult, 1.4 * delay_mult)),
    ]

    raw_listings: list[JobListing] = []
    sources_succeeded = 0

    for scraper in scrapers:
        elapsed_mins = (time.monotonic() - start_ts) / 60.0
        if elapsed_mins >= max_scrape_mins - 6.0 and not quick:
            logger.info("Approaching max scrape budget (%.1f min); moving to verification phase", elapsed_mins)
            break
        try:
            logger.info("Running scraper: %s", scraper.name)
            items = scraper.scrape(settings)
            raw_listings.extend(items)
            sources_succeeded += 1
        except Exception as exc:
            logger.warning("Scraper %s failed: %s", scraper.name, exc)

    logger.info("Total raw listings scraped: %d", len(raw_listings))

    # Deduplicate against seen_jobs.json and cross-board duplicates
    dedup = Deduplicator(DATA_DIR / "seen_jobs.json")
    unseen_listings = dedup.deduplicate_batch(raw_listings)
    logger.info("After deduplication (never-seen only): %d listings", len(unseen_listings))

    # Pre-filter by location & basic batch/title eligibility before deep URL fetching
    pre_eligible: list[JobListing] = []
    for job in unseen_listings:
        ok, _ = is_eligible(job, profile)
        if ok:
            job.compensation = evaluate_compensation(job, profile, companies_cfg)
            if job.compensation.passed:
                score_listing(job, profile)
                pre_eligible.append(job)

    # Round-robin diversify across platforms (highest preliminary score first per platform)
    buckets: dict[str, list[JobListing]] = {}
    for job in pre_eligible:
        family = job.source.split("(")[0].strip()
        buckets.setdefault(family, []).append(job)
    for b in buckets.values():
        b.sort(key=lambda j: j.confidence_score, reverse=True)

    diversified: list[JobListing] = []
    while any(buckets.values()):
        for fam in list(buckets.keys()):
            if buckets[fam]:
                diversified.append(buckets[fam].pop(0))
            else:
                del buckets[fam]

    pre_eligible = diversified
    logger.info("Pre-eligible (India/Remote + 2027/Junior + initial comp): %d listings across platforms", len(pre_eligible))

    # Deep verification pass: check HTTP 200, non-closed status, full JD enrichment, and deadline >= expected_send_ist
    verifier = LinkVerifier()
    verified_candidates: list[JobListing] = []
    # Cap verification requests reasonably so we stay within max_scrape_mins
    max_to_verify = 200 if not quick else 50
    for idx, job in enumerate(pre_eligible[:max_to_verify], 1):
        elapsed_mins = (time.monotonic() - start_ts) / 60.0
        if elapsed_mins >= max_scrape_mins - 1.5 and not quick:
            logger.info("Reached verification time cap at %d/%d candidates", idx, len(pre_eligible))
            break

        valid, reason = verifier.verify_and_enrich(job, expected_send_time_ist=expected_send_ist)
        if not valid:
            logger.debug("Link rejected (%s - %s): %s", job.company, job.title, reason)
            continue

        # Re-run eligibility on full enriched JD (catches hidden "3+ years" or "2025 batch only")
        still_ok, elig_reason = is_eligible(job, profile)
        if not still_ok:
            logger.debug("Post-enrichment ineligible (%s - %s): %s", job.company, job.title, elig_reason)
            continue

        # Re-evaluate strict compensation rules & re-score on full enriched JD
        comp = evaluate_compensation(job, profile, companies_cfg)
        job.compensation = comp
        if not comp.passed:
            logger.debug("Compensation rejected (%s - %s): %s", job.company, job.title, comp.rejection_reason)
            continue

        job.short_summary = ""  # Rebuild summary cleanly from enriched description
        score_listing(job, profile)
        if job.confidence_score >= int(profile["thresholds"]["min_confidence_to_send"]):
            verified_candidates.append(job)

        if not quick:
            time.sleep(0.5)

    # If scraping + verification completed earlier than min_scrape_mins (30-40 min requirement),
    # run a fresh second pass on fast-moving boards (Unstop + LinkedIn Guest) and pace out cleanly.
    if not quick:
        elapsed_mins = (time.monotonic() - start_ts) / 60.0
        if elapsed_mins < min_scrape_mins:
            logger.info(
                "Elapsed %.1f min < target %.1f min; running second freshness sweep & polite pacing",
                elapsed_mins,
                min_scrape_mins,
            )
            extra_raw: list[JobListing] = []
            for extra_scraper in (UnstopScraper(delay_range=(1.5, 2.5)), LinkedInGuestScraper(delay_range=(2.0, 3.5))):
                if (time.monotonic() - start_ts) / 60.0 >= min_scrape_mins:
                    break
                try:
                    extra_raw.extend(extra_scraper.scrape(settings))
                except Exception:
                    pass

            # Check any brand-new hits discovered in second pass
            already_urls = {j.url for j in pre_eligible}
            extra_unseen = [j for j in dedup.deduplicate_batch(extra_raw) if j.url not in already_urls]
            for job in extra_unseen[:40]:
                if (time.monotonic() - start_ts) / 60.0 >= max_scrape_mins - 1.0:
                    break
                ok, _ = is_eligible(job, profile)
                if not ok:
                    continue
                valid, _ = verifier.verify_and_enrich(job, expected_send_time_ist=expected_send_ist)
                if not valid:
                    continue
                ok2, _ = is_eligible(job, profile)
                if not ok2:
                    continue
                comp = evaluate_compensation(job, profile, companies_cfg)
                job.compensation = comp
                if not comp.passed:
                    continue
                score_listing(job, profile)
                if job.confidence_score >= int(profile["thresholds"]["min_confidence_to_send"]):
                    verified_candidates.append(job)

            remaining_secs = (min_scrape_mins * 60.0) - (time.monotonic() - start_ts)
            if remaining_secs > 0:
                logger.info("Completing remaining %.1f min of 30-40 min scraping window...", remaining_secs / 60.0)
                time.sleep(remaining_secs)

    # Sort highest confidence first, cap to max_listings_per_email
    verified_candidates.sort(key=lambda j: j.confidence_score, reverse=True)
    max_send = int(profile["thresholds"]["max_listings_per_email"])
    final_jobs = verified_candidates[:max_send]

    # Optional LLM enrichment on top listings if GEMINI_API_KEY / GROQ_API_KEY is set
    final_jobs = enrich_top_listings_with_llm(final_jobs, env, max_items=20)

    total_secs = time.monotonic() - start_ts
    now_done_ist = datetime.now(IST)
    stats = {
        "event": gh_event,
        "date_ist": now_done_ist.strftime("%Y-%m-%d"),
        "timestamp_ist": now_done_ist.isoformat(),
        "raw_scraped": len(raw_listings),
        "unseen_after_dedup": len(unseen_listings),
        "pre_eligible": len(pre_eligible),
        "final_sent": len(final_jobs),
        "sources_count": sources_succeeded,
        "duration_seconds": round(total_secs, 1),
        "duration_str": _format_duration(total_secs),
    }

    preview_path = (BASE_DIR / "preview_email.html") if env["dry_run"] else None
    send_digest_email(final_jobs, stats, env, preview_path=preview_path)

    if not env["dry_run"]:
        dedup.mark_sent(final_jobs)
        dedup.save()
        _save_run_history(stats)
        logger.info("Saved %d sent jobs to seen_jobs.json", len(final_jobs))

    logger.info("Pipeline finished in %s. Sent %d verified jobs.", stats["duration_str"], len(final_jobs))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="2027 CSE Job & Internship Finder")
    parser.add_argument("--quick", action="store_true", help="Skip 30-40 min pacing window for fast local testing")
    parser.add_argument("--dry-run", action="store_true", help="Write preview_email.html without sending email or updating seen_jobs.json")
    parser.add_argument("--min-minutes", type=float, default=None, help="Override minimum scrape duration in minutes")
    parser.add_argument("--skip-if-scheduled-today", action="store_true", help="Exit cleanly if a scheduled run already succeeded today (IST)")
    args = parser.parse_args()
    return run_pipeline(
        quick=args.quick,
        dry_run=args.dry_run,
        min_minutes_override=args.min_minutes,
        skip_if_scheduled_today=args.skip_if_scheduled_today,
    )


if __name__ == "__main__":
    raise SystemExit(main())
