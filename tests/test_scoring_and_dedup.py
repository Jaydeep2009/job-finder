from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.config_loader import load_settings
from src.filters.compensation import evaluate_compensation
from src.filters.deduplicator import Deduplicator
from src.filters.link_verifier import IST, parse_deadline_from_text
from src.models import JobListing, JobType
from src.scoring.confidence import score_listing


def test_dedup_prevents_repeat_and_cross_board_dups(tmp_path: Path):
    state_file = tmp_path / "seen.json"
    dedup = Deduplicator(state_file)

    j1 = JobListing(
        title="Software Engineer Intern",
        company="PhonePe",
        url="https://boards.greenhouse.io/phonepe/jobs/123?utm_source=linkedin",
        source="Greenhouse (PhonePe)",
    )
    j2 = JobListing(
        title="Software Engineer Intern",
        company="PhonePe Pvt Ltd",
        url="https://www.linkedin.com/jobs/view/999",
        source="LinkedIn",
    )

    batch = dedup.deduplicate_batch([j2, j1])
    assert len(batch) == 1
    assert batch[0].source.startswith("Greenhouse")  # Official ATS prioritized

    dedup.mark_sent(batch)
    dedup.save()

    dedup2 = Deduplicator(state_file)
    assert dedup2.deduplicate_batch([j1, j2]) == []


def test_deadline_parsing_and_scoring():
    cfg = load_settings()
    dl, raw = parse_deadline_from_text("Apply by: 25 Dec 2026 for 2027 batch")
    assert dl is not None
    assert dl.year == 2026 and dl.month == 12 and dl.day == 25

    job = JobListing(
        title="Backend Engineer (Java / Spring Boot)",
        company="Razorpay",
        url="https://boards.greenhouse.io/razorpay/1",
        source="Greenhouse (Razorpay)",
        location="Pune, India",
        description="2027 batch fresher opening. Skills: Java, Spring Boot, PostgreSQL, REST APIs, Microservices, Kafka, Docker. CTC: 14 LPA.",
        job_type=JobType.JOB,
        posted_at=datetime.now(timezone.utc) - timedelta(days=1),
        link_verified=True,
    )
    job.compensation = evaluate_compensation(job, cfg["profile"], cfg["companies"])
    score_listing(job, cfg["profile"])
    assert job.confidence_score >= 85
    assert "java" in job.matched_keywords
