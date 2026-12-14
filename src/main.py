from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from src.config_loader import BASE_DIR, DATA_DIR, load_settings
from src.filters.compensation import evaluate_compensation
from src.filters.deduplicator import Deduplicator, canonicalize_url, make_fingerprint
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
from src.scrapers.jobspy_board import JobSpyScraper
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


def _targets_status(
    verified: list[JobListing],
    min_high_conf: int,
    high_conf_cutoff: int,
    min_total: int,
) -> tuple[bool, int, int]:
    high_count = sum(1 for j in verified if j.confidence_score >= high_conf_cutoff)
    total_count = len(verified)
    met = (total_count >= min_total) and (high_count >= min_high_conf)
    return met, high_count, total_count


def _diversify_candidates(candidates: list[JobListing]) -> list[JobListing]:
    buckets: dict[str, list[JobListing]] = {}
    for job in candidates:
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
    return diversified


def _process_wave_items(
    raw_items: list[JobListing],
    dedup: Deduplicator,
    checked_urls: set[str],
    checked_fps: set[str],
    verifier: LinkVerifier,
    profile: dict[str, Any],
    companies_cfg: dict[str, Any],
    verified_candidates: list[JobListing],
    start_ts: float,
    safety_max_mins: float,
    quick: bool,
    min_high_conf: int,
    high_conf_cutoff: int,
    min_total: int,
) -> tuple[int, int]:
    """Deduplicates, pre-filters, verifies links, checks full eligibility/comp, and scores new items."""
    unseen = dedup.deduplicate_batch(raw_items)
    fresh_unseen: list[JobListing] = []
    for j in unseen:
        canon = canonicalize_url(j.url)
        fp = make_fingerprint(j.company, j.title)
        if canon in checked_urls or fp in checked_fps:
            continue
        checked_urls.add(canon)
        checked_fps.add(fp)
        fresh_unseen.append(j)

    pre_eligible: list[JobListing] = []
    for job in fresh_unseen:
        ok, _ = is_eligible(job, profile, is_pre_filter=True)
        if not ok:
            continue
        job.compensation = evaluate_compensation(job, profile, companies_cfg)
        if not job.compensation.passed:
            continue
        score_listing(job, profile)
        pre_eligible.append(job)

    pre_eligible = _diversify_candidates(pre_eligible)
    min_conf_send = int(profile["thresholds"]["min_confidence_to_send"])
    max_send = int(profile["thresholds"]["max_listings_per_email"])

    for job in pre_eligible:
        elapsed_mins = (time.monotonic() - start_ts) / 60.0
        if elapsed_mins >= safety_max_mins:
            logger.info("Reached safety max scrape budget (%.1f min) during verification", elapsed_mins)
            break

        expected_send_ist = datetime.now(IST) + timedelta(minutes=10)
        valid, reason = verifier.verify_and_enrich(job, expected_send_time_ist=expected_send_ist)
        if not valid:
            logger.debug("Link rejected (%s - %s): %s", job.company, job.title, reason)
            continue

        # Enforce full strict 2027 eligibility on the enriched description
        still_ok, elig_reason = is_eligible(job, profile, is_pre_filter=False)
        if not still_ok:
            logger.debug("Post-enrichment ineligible (%s - %s): %s", job.company, job.title, elig_reason)
            continue

        comp = evaluate_compensation(job, profile, companies_cfg)
        job.compensation = comp
        if not comp.passed:
            logger.debug("Compensation rejected (%s - %s): %s", job.company, job.title, comp.rejection_reason)
            continue

        job.short_summary = ""
        score_listing(job, profile)
        if job.confidence_score >= min_conf_send:
            verified_candidates.append(job)

        met, hc, tot = _targets_status(verified_candidates, min_high_conf, high_conf_cutoff, min_total)
        if met and tot >= max_send:
            break

        if not quick:
            time.sleep(0.35)

    return len(fresh_unseen), len(pre_eligible)


def run_pipeline(
    quick: bool = False,
    dry_run: bool = False,
    max_minutes_override: float | None = None,
    skip_if_scheduled_today: bool = False,
) -> int:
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

    thresholds = profile["thresholds"]
    min_high_conf = int(thresholds.get("min_high_confidence_count", 20))
    high_conf_cutoff = int(thresholds.get("high_confidence_cutoff", 80))
    min_total = int(thresholds.get("min_total_opportunities", 30))
    max_send = int(thresholds.get("max_listings_per_email", 60))

    default_safety = float(os.getenv("MAX_SCRAPE_MINUTES", str(thresholds.get("safety_max_scrape_minutes", 150))))
    if max_minutes_override is not None:
        safety_max_mins = max_minutes_override
    else:
        safety_max_mins = 12.0 if quick else default_safety

    start_ts = time.monotonic()
    logger.info(
        "Starting Target-Driven Job Finder (target: >=%d at %d%%+ AND >=%d total, safety_max=%.1f min, dry_run=%s)",
        min_high_conf,
        high_conf_cutoff,
        min_total,
        safety_max_mins,
        env["dry_run"],
    )

    dedup = Deduplicator(DATA_DIR / "seen_jobs.json")
    verifier = LinkVerifier()
    checked_urls: set[str] = set()
    checked_fps: set[str] = set()
    verified_candidates: list[JobListing] = []

    total_raw_scraped = 0
    total_fresh_unseen = 0
    total_pre_eligible = 0
    waves_run = 0
    delay_mult = 0.25 if quick else 0.9

    # === Progressive Wave Definitions (highest-yield 2027 student sources first) ===
    wave1_scrapers = [
        UnstopScraper(delay_range=(0.7 * delay_mult, 1.2 * delay_mult)),
        InternshalaScraper(delay_range=(0.8 * delay_mult, 1.4 * delay_mult)),
        JobSpyScraper(delay_range=(1.0 * delay_mult, 1.8 * delay_mult)),
        LinkedInGuestScraper(delay_range=(1.0 * delay_mult, 1.8 * delay_mult)),
        BigTechScraper(delay_range=(0.7 * delay_mult, 1.3 * delay_mult)),
        RemoteBoardsScraper(delay_range=(0.6 * delay_mult, 1.1 * delay_mult)),
        OptionalAPIsScraper(delay_range=(0.6 * delay_mult, 1.1 * delay_mult)),
        GreenhouseScraper(delay_range=(0.5 * delay_mult, 1.0 * delay_mult)),
        LeverScraper(delay_range=(0.5 * delay_mult, 1.0 * delay_mult)),
        AshbyScraper(delay_range=(0.5 * delay_mult, 1.0 * delay_mult)),
        SmartRecruitersScraper(delay_range=(0.6 * delay_mult, 1.2 * delay_mult)),
        WorkdayScraper(delay_range=(0.6 * delay_mult, 1.1 * delay_mult)),
    ]

    deep_scrapers = [
        InternshalaScraper(delay_range=(0.9 * delay_mult, 1.6 * delay_mult)),
        UnstopScraper(delay_range=(0.8 * delay_mult, 1.4 * delay_mult)),
        LinkedInGuestScraper(delay_range=(1.1 * delay_mult, 2.0 * delay_mult)),
        JobSpyScraper(delay_range=(1.1 * delay_mult, 2.0 * delay_mult)),
        RemoteBoardsScraper(delay_range=(0.7 * delay_mult, 1.2 * delay_mult)),
    ]

    # Run Wave 1, then Wave 2, then Wave 3 ONLY as needed until targets are met
    for wave_num in (1, 2, 3):
        elapsed_mins = (time.monotonic() - start_ts) / 60.0
        if elapsed_mins >= safety_max_mins:
            logger.info("Safety max time (%.1f min) reached before wave %d", safety_max_mins, wave_num)
            break

        waves_run = wave_num
        scrapers = wave1_scrapers if wave_num == 1 else deep_scrapers
        wave_raw: list[JobListing] = []

        for scraper in scrapers:
            if (time.monotonic() - start_ts) / 60.0 >= safety_max_mins:
                break
            try:
                logger.info("Wave %d - Running scraper: %s", wave_num, scraper.name)
                if wave_num > 1 and scraper.name in ("unstop", "internshala", "linkedin_guest", "jobspy_boards", "remote_boards"):
                    items = scraper.scrape(settings, wave=wave_num)  # type: ignore[call-arg]
                else:
                    items = scraper.scrape(settings)
                wave_raw.extend(items)
            except Exception as exc:
                logger.warning("Wave %d scraper %s failed: %s", wave_num, scraper.name, exc)

        total_raw_scraped += len(wave_raw)
        fresh_cnt, pre_cnt = _process_wave_items(
            wave_raw,
            dedup,
            checked_urls,
            checked_fps,
            verifier,
            profile,
            companies_cfg,
            verified_candidates,
            start_ts,
            safety_max_mins,
            quick,
            min_high_conf,
            high_conf_cutoff,
            min_total,
        )
        total_fresh_unseen += fresh_cnt
        total_pre_eligible += pre_cnt

        met, hc, tot = _targets_status(verified_candidates, min_high_conf, high_conf_cutoff, min_total)
        logger.info(
            "After Wave %d: %d verified total (target %d), %d at %d%%+ (target %d)",
            wave_num, tot, min_total, hc, high_conf_cutoff, min_high_conf,
        )
        if met:
            logger.info("Minimum targets achieved in Wave %d! Stopping search.", wave_num)
            break
        if quick and wave_num >= 2:
            break

    # Wave 4+ Live Polling (only if Waves 1-3 did NOT yet meet minimums and not in quick mode)
    poll_round = 0
    while not quick:
        met, hc, tot = _targets_status(verified_candidates, min_high_conf, high_conf_cutoff, min_total)
        if met:
            break
        elapsed_mins = (time.monotonic() - start_ts) / 60.0
        if elapsed_mins >= safety_max_mins - 3.0:
            logger.info("Reached safety max search limit (%.1f min) with %d total, %d @ %d%%+", elapsed_mins, tot, hc, high_conf_cutoff)
            break

        poll_round += 1
        waves_run += 1
        wait_secs = min(600.0, max(60.0, (safety_max_mins - elapsed_mins - 2.0) * 60.0))
        logger.info(
            "Targets not yet met (%d/%d total, %d/%d at %d%%+). Waiting %.1f min before live poll #%d...",
            tot, min_total, hc, min_high_conf, high_conf_cutoff, wait_secs / 60.0, poll_round,
        )
        time.sleep(wait_secs)

        poll_raw: list[JobListing] = []
        for s in (
            UnstopScraper(delay_range=(1.0, 1.8)),
            InternshalaScraper(delay_range=(1.0, 1.8)),
            LinkedInGuestScraper(delay_range=(1.5, 2.5)),
            JobSpyScraper(delay_range=(1.5, 2.5)),
        ):
            try:
                poll_raw.extend(s.scrape(settings, wave=1))  # type: ignore[call-arg]
            except Exception:
                pass

        total_raw_scraped += len(poll_raw)
        fresh_cnt, pre_cnt = _process_wave_items(
            poll_raw,
            dedup,
            checked_urls,
            checked_fps,
            verifier,
            profile,
            companies_cfg,
            verified_candidates,
            start_ts,
            safety_max_mins,
            quick,
            min_high_conf,
            high_conf_cutoff,
            min_total,
        )
        total_fresh_unseen += fresh_cnt
        total_pre_eligible += pre_cnt

    # Final ranking & email delivery (reserve up to 15 slots for Naukri/Indeed/Glassdoor so they aren't crowded out)
    verified_candidates.sort(key=lambda j: j.confidence_score, reverse=True)
    board_sources = {"Naukri", "Indeed", "Glassdoor"}
    board_picks = [j for j in verified_candidates if j.source in board_sources][:15]
    board_urls = {j.url for j in board_picks}
    other_picks = [j for j in verified_candidates if j.url not in board_urls]
    remaining_slots = max(0, max_send - len(board_picks))
    final_jobs = other_picks[:remaining_slots] + board_picks
    final_jobs.sort(key=lambda j: j.confidence_score, reverse=True)
    final_jobs = enrich_top_listings_with_llm(final_jobs, env, max_items=20)

    met, hc_final, tot_final = _targets_status(final_jobs, min_high_conf, high_conf_cutoff, min_total)
    total_secs = time.monotonic() - start_ts
    now_done_ist = datetime.now(IST)
    stats = {
        "event": gh_event,
        "date_ist": now_done_ist.strftime("%Y-%m-%d"),
        "timestamp_ist": now_done_ist.isoformat(),
        "raw_scraped": total_raw_scraped,
        "unseen_after_dedup": total_fresh_unseen,
        "pre_eligible": total_pre_eligible,
        "final_sent": tot_final,
        "high_conf_80_plus": hc_final,
        "targets_met": met,
        "waves_run": waves_run,
        "sources_count": 12,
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

    logger.info(
        "Pipeline finished in %s across %d wave(s). Sent %d verified jobs (%d >= %d%%, targets_met=%s).",
        stats["duration_str"], waves_run, tot_final, hc_final, high_conf_cutoff, met,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="2027 CSE Job & Internship Finder")
    parser.add_argument("--quick", action="store_true", help="Fast local testing mode with lower safety time cap")
    parser.add_argument("--dry-run", action="store_true", help="Write preview_email.html without sending email or updating seen_jobs.json")
    parser.add_argument("--max-minutes", type=float, default=None, help="Override safety max scrape duration in minutes")
    parser.add_argument("--skip-if-scheduled-today", action="store_true", help="Exit cleanly if a scheduled run already succeeded today (IST)")
    args = parser.parse_args()
    return run_pipeline(
        quick=args.quick,
        dry_run=args.dry_run,
        max_minutes_override=args.max_minutes,
        skip_if_scheduled_today=args.skip_if_scheduled_today,
    )


if __name__ == "__main__":
    raise SystemExit(main())
