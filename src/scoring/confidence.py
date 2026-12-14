from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from src.models import JobListing, JobType


def _keyword_present(kw: str, text: str) -> bool:
    kw_l = kw.lower().strip()
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(kw_l) + r"(?![a-z0-9])", text))


def _build_concise_description(job: JobListing, matched_skills: list[str]) -> str:
    import html as html_lib
    raw = html_lib.unescape(html_lib.unescape(job.description or ""))
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    raw = re.sub(r"^(?:about\s+(?:the\s+)?(?:job|role|company|opportunity|us)\s*[:\-–]?\s*)", "", raw, flags=re.I)

    sentences = re.split(r"(?<=[.!?])\s+", raw)
    picked: list[str] = []
    char_count = 0
    for s in sentences:
        s_clean = s.strip()
        if len(s_clean) < 25:
            continue
        sl = s_clean.lower()
        if any(skip in sl for skip in (
            "equal opportunity employer", "privacy policy", "cookie", "eeo statement",
            "about us at ", "founded in ", "join or sign in", "forgot password",
            "sign in with email", "new to linkedin", "back to all jobs", "apply now",
        )):
            continue
        picked.append(s_clean)
        char_count += len(s_clean)
        if len(picked) >= 2 or char_count >= 240:
            break

    summary = " ".join(picked)
    if len(summary) > 280:
        summary = summary[:277].rsplit(" ", 1)[0] + "..."
    if not summary:
        summary = f"{job.title} opening at {job.company} ({job.location})."

    if matched_skills:
        top_skills = ", ".join(matched_skills[:6])
        return f"{summary} [Matches your resume: {top_skills}]"
    return summary


def score_listing(job: JobListing, profile: dict[str, Any]) -> JobListing:
    title_l = job.title.lower()
    desc_l = (job.description or "").lower()
    combined = f"{title_l} {desc_l}"

    # 1. Skill & Role Match (max 45)
    core_kws = profile["resume_skills"]["core_high_weight"]
    sec_kws = profile["resume_skills"]["secondary_weight"]

    matched_core = [kw for kw in core_kws if _keyword_present(kw, combined)]
    matched_sec = [kw for kw in sec_kws if _keyword_present(kw, combined)]
    matched_all = matched_core + [k for k in matched_sec if k not in matched_core]

    skill_pts = min(32, len(matched_core) * 6) + min(10, len(matched_sec) * 3)
    role_title_bonus = 6 if any(
        k in title_l for k in ("software", "sde", "backend", "full stack", "fullstack", "java", "kotlin", "android", "developer", "engineer", "ai", "llm")
    ) else 0
    skill_total = min(45, skill_pts + role_title_bonus)

    # 2. 2027 Batch & Eligibility Confidence (max 20)
    if "2027" in combined:
        elig_pts = 20
    elif any(k in combined for k in ("fresher", "new grad", "university graduate", "graduate engineer trainee", "campus", "0-1 year", "0 - 1 year")):
        elig_pts = 17
    elif job.job_type in (JobType.INTERNSHIP, JobType.INTERN_PPO):
        elig_pts = 16
    else:
        elig_pts = 12

    # 3. Compensation Fit (max 20)
    comp = job.compensation
    comp_pts = 5
    if comp:
        if comp.is_explicit and comp.passed:
            comp_pts = 20
        elif comp.is_top_company_tier:
            comp_pts = 16
        else:
            comp_pts = 5

    # 4. Location & Verification Freshness (max 15)
    loc_l = (job.location or "").lower()
    if "pune" in loc_l or job.is_remote or "remote" in loc_l or "work from home" in loc_l:
        loc_pts = 8
    elif any(city in loc_l for city in ("bengaluru", "bangalore", "hyderabad", "mumbai", "gurgaon", "gurugram", "noida", "chennai")):
        loc_pts = 6
    else:
        loc_pts = 5

    fresh_pts = 5 if job.link_verified else 2
    if job.posted_at is not None:
        now_utc = datetime.now(timezone.utc)
        posted_utc = job.posted_at if job.posted_at.tzinfo else job.posted_at.replace(tzinfo=timezone.utc)
        age_days = (now_utc - posted_utc).total_seconds() / 86400.0
        if age_days <= 3:
            fresh_pts = 7
        elif age_days <= 7:
            fresh_pts = 6

    total_score = max(0, min(100, skill_total + elig_pts + comp_pts + loc_pts + fresh_pts))

    job.confidence_score = total_score
    job.matched_keywords = matched_all
    job.score_breakdown = {
        "skills_role": skill_total,
        "batch_eligibility": elig_pts,
        "compensation": comp_pts,
        "location_verified": loc_pts + fresh_pts,
    }
    if not job.short_summary:
        job.short_summary = _build_concise_description(job, matched_all)

    return job
