from __future__ import annotations

import re
from typing import Any

from src.models import JobListing, JobType


def check_location_eligible(job: JobListing, profile: dict[str, Any]) -> tuple[bool, str]:
    loc_cfg = profile["locations"]
    india_cities = [c.lower() for c in loc_cfg["india_cities"]]
    remote_kws = [k.lower() for k in loc_cfg["remote_keywords"]]
    reject_locs = [r.lower() for r in loc_cfg["non_india_reject_locations"]]

    loc_l = (job.location or "").lower()
    desc_head = (job.description or "")[:600].lower()
    combined = f"{loc_l} {job.title.lower()}"

    has_foreign_loc = any(r in loc_l for r in reject_locs)
    has_india_loc = any(c in combined for c in india_cities)
    has_india = has_india_loc or ("india" in desc_head and not has_foreign_loc)
    has_remote = job.is_remote or any(k in loc_l for k in remote_kws)

    us_eu_restricted = bool(
        re.search(
            r"\b(?:us\s+citizens?\s+only|authorized\s+to\s+work\s+in\s+the\s+u\.?s\.?|must\s+reside\s+in\s+(?:the\s+)?(?:us|usa|uk|canada|eu|europe))\b",
            desc_head,
        )
    )

    if us_eu_restricted and not has_india:
        return False, "Requires US/EU local work authorization"

    if has_india:
        return True, "India"

    if has_remote and not has_foreign_loc:
        # Global / Anywhere / APAC remote
        if any(k in loc_l for k in ("worldwide", "anywhere", "global", "apac", "asia", "remote")):
            return True, "Remote / WFH"

    if has_foreign_loc:
        return False, f"Non-India location: {job.location}"

    if has_remote:
        return True, "Remote / WFH"

    return False, f"Location not confirmed India/Remote: {job.location}"


def check_batch_and_experience(
    job: JobListing,
    profile: dict[str, Any],
    is_pre_filter: bool = False,
) -> tuple[bool, str]:
    title_l = job.title.lower()
    desc_l = (job.description or "").lower()
    # Scan full description so requirements near the bottom aren't missed
    combined = f"{title_l} {desc_l}"

    # 1. Exclude senior/non-target titles
    for ex_kw in profile["target_roles"]["exclude_title_keywords"]:
        pattern = r"(?<![a-z0-9])" + re.escape(ex_kw.strip().lower()) + r"(?![a-z0-9])"
        if re.search(pattern, title_l):
            return False, f"Excluded role keyword in title: {ex_kw}"

    # 2. Must match at least one software/CS/engineering role keyword in the job title itself
    include_kws = [k.lower() for k in profile["target_roles"]["include_keywords"]]
    if not any(kw in title_l for kw in include_kws):
        return False, "Title not a target CS/Software role"

    # Also reject non-software titles like "Customer Engineer" / "Compliance Specialist" / "Deal Intelligence"
    if any(bad in title_l for bad in ("customer engineer", "sales engineer", "solutions architect", "compliance", "deal intelligence", "support engineer")):
        return False, "Customer/Sales/Support/Compliance role excluded"

    # 3. Graduation year / passout batch check strictly for 2027 passout student
    # Catch patterns like "2025/2026 batch", "batch of 2025, 2026", "2026 passout", "class of 2026", "graduating in 2026"
    batch_context_matches = re.finditer(
        r"(?:batch(?:\s*of)?|pass\s*-?\s*out(?:\s*year)?|graduat(?:es?|ing|ion)(?:\s*(?:in|year|batch|class))?|class\s*of|eligible\s*years?)\s*[:\-–]?\s*((?:\b202[2-9]\b[\s,/&-]*)+)|"
        r"((?:\b202[2-9]\b[\s,/&-]*)+)\s*(?:batch|pass\s*-?\s*outs?|graduates?|graduating|class|only|students?|be/b\.?tech)",
        combined,
    )
    mentioned_years: set[str] = set()
    for m in batch_context_matches:
        span = (m.group(1) or m.group(2) or "")
        mentioned_years.update(re.findall(r"202[2-9]", span))

    if mentioned_years and "2027" not in mentioned_years:
        return False, f"Targets batch {sorted(mentioned_years)}, not 2027"

    # Reject explicit post-graduation / earlier-batch-only phrasing when 2027 isn't supported
    if re.search(
        r"\b(?:already\s+graduated|must\s+have\s+graduated|completed\s+(?:your\s+)?degree|immediate\s+joiner\s+only)\b",
        combined,
    ) and "2027" not in combined:
        return False, "Requires already-graduated candidate (not 2027 passout)"

    # 4. Experience requirement check (Jaydeep is 2027 passout with 6 months internship exp)
    # Reject roles requiring >= 1+ years full-time experience (including 1-3, 2+, two years, etc.)
    exp_matches = re.finditer(
        r"(\d+)\s*(?:(\+|plus)\s*|[-–to]+\s*(\d+)\s*)?(?:years?|yrs?)\s*(?:of)?\s*(?:[a-z]+\s+){0,3}(?:experience|exp|development|engineering|industry)?",
        combined,
    )
    for match_obj in exp_matches:
        try:
            yrs_min = int(match_obj.group(1))
            has_plus = bool(match_obj.group(2))
            yrs_max = int(match_obj.group(3)) if match_obj.group(3) else yrs_min

            if yrs_min >= 15:
                continue

            start_w = max(0, match_obj.start() - 35)
            end_w = min(len(combined), match_obj.end() + 35)
            window = combined[start_w:end_w]

            is_exp_ctx = any(
                cue in window
                for cue in (
                    "experience", "exp", "minimum", "min ", "at least", "require",
                    "proficient", "proven", "track record", "background", "hands-on",
                    "industry", "+ years", "+ yrs", "work exp",
                )
            )
            if not is_exp_ctx:
                continue

            # Reject 2+ years, or 1+ years, or ranges like 1-3 / 2-5 (while allowing 0-1 / 0-2 fresher ranges)
            if yrs_min >= 2 or (yrs_min == 1 and (has_plus or yrs_max >= 2)):
                if re.search(rf"(?:0\s*[-–to]+\s*{yrs_max}|up\s*to\s*{yrs_max}|under\s*{yrs_max}|less\s*than\s*{yrs_max})", window):
                    continue
                return False, f"Requires {yrs_min}+ years experience (ineligible for 2027 passout)"
        except ValueError:
            continue

    # Catch spelled-out experience like "minimum two years of experience"
    if re.search(
        r"\b(?:minimum|at\s+least|requires?)\s+(?:two|three|four|five|six)\s+years?\s+(?:of\s+)?(?:experience|work)\b",
        combined,
    ):
        return False, "Requires multi-year experience (ineligible for 2027 passout)"

    # 5. For Full-Time Jobs, require explicit 2027 / New Grad / Fresher / Campus / Entry-Level signal
    # so generic experienced full-time roles don't slip through!
    # During pre-filtering on short search-card snippets (e.g. LinkedIn Guest before full JD fetch),
    # defer this check until LinkVerifier fetches the full job description.
    if job.job_type == JobType.JOB:
        if is_pre_filter and len(desc_l) < 220:
            return True, "Pre-filter deferred full-JD 2027 check"
        fresher_2027_cues = (
            "2027",
            "fresher",
            "freshers",
            "new grad",
            "new graduate",
            "university graduate",
            "campus",
            "graduate engineer",
            "graduate trainee",
            "get ",
            "trainee",
            "entry level",
            "entry-level",
            "junior",
            "jr.",
            "associate software",
            "associate engineer",
            "associate developer",
            "sde-1",
            "sde 1",
            "sde i",
            "apprentice",
            "0-1 year",
            "0 - 1 year",
            "0-1 yr",
            "0 years",
            "0+ years",
            "final year",
        )
        if not any(cue in combined for cue in fresher_2027_cues):
            return False, "Full-time job lacks explicit 2027/fresher/new-grad/entry-level eligibility"
        if "2027" in combined:
            return True, "Explicitly open to 2027 batch"
        return True, "Entry-level / Fresher / New Grad role eligible for 2027 passout"

    # Internships & Intern+PPO are student roles (already verified not restricted to non-2027 batch)
    if "2027" in combined:
        return True, "Internship / Intern+PPO explicitly for 2027 batch"
    return True, "Internship / Intern+PPO eligible for 2027 student"


def is_eligible(job: JobListing, profile: dict[str, Any], is_pre_filter: bool = False) -> tuple[bool, str]:
    loc_ok, loc_reason = check_location_eligible(job, profile)
    if not loc_ok:
        return False, loc_reason
    exp_ok, exp_reason = check_batch_and_experience(job, profile, is_pre_filter=is_pre_filter)
    if not exp_ok:
        return False, exp_reason
    return True, f"{loc_reason} | {exp_reason}"
