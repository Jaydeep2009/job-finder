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


def check_batch_and_experience(job: JobListing, profile: dict[str, Any]) -> tuple[bool, str]:
    title_l = job.title.lower()
    desc_l = (job.description or "").lower()
    combined = f"{title_l} {desc_l[:3500]}"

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

    # 3. Graduation year / passout batch check for 2027 student
    # Look for explicit batch mentions like "2024/2025/2026/2027/2028 batch" or "Class of 2026"
    batch_years = set(
        re.findall(
            r"\b(202[2-9])\b(?=\s*(?:batch|passout|pass-out|graduates?|graduating|class|only|students?))|"
            r"(?:batch\s*(?:of|:)?\s*|class\s*of\s*|passout\s*|graduating\s*(?:in\s*)?)\b(202[2-9])\b",
            combined,
        )
    )
    mentioned_years = {y for pair in batch_years for y in pair if y}
    if mentioned_years and "2027" not in mentioned_years:
        return False, f"Targets batch {sorted(mentioned_years)}, not 2027"

    # Reject explicit "graduated" / "already completed degree" if paired with non-2027
    if re.search(r"\b(?:2024|2025|2026)\s*(?:graduates?|passouts?)\s*only\b", combined):
        if "2027" not in combined:
            return False, "Explicitly restricted to earlier passout batch"

    # 4. Experience requirement check (Jaydeep is 2027 passout with 6 months internship exp)
    # Reject roles requiring >= 2+ years full-time experience
    exp_matches = re.finditer(
        r"(\d+)\s*(?:\+|plus|to|-|–)?\s*(?:\d+)?\s*(?:years?|yrs?)\s*(?:of)?\s*(?:[a-z]+\s+){0,3}(?:experience|exp|development|engineering|industry)?",
        combined,
    )
    for match_obj in exp_matches:
        try:
            yrs = int(match_obj.group(1))
            if 2 <= yrs <= 15:
                # Look around match window to avoid false positives like "0-2 years" or "company for 10 years"
                start_w = max(0, match_obj.start() - 35)
                end_w = min(len(combined), match_obj.end() + 35)
                window = combined[start_w:end_w]

                if re.search(rf"(?:0\s*[-–to]+\s*{yrs}|up\s*to\s*{yrs}|under\s*{yrs}|less\s*than\s*{yrs})", window):
                    continue
                if any(cue in window for cue in ("experience", "exp", "minimum", "min ", "at least", "require", "proficient", "proven", "track record", "background", "hands-on", "industry", "+ years", "+ yrs")):
                    return False, f"Requires {yrs}+ years experience (ineligible for 2027 passout)"
        except ValueError:
            continue

    # If Internshala / Unstop / Job explicitly states "0 years" / "Fresher" / "Intern", pass
    if job.job_type in (JobType.INTERNSHIP, JobType.INTERN_PPO):
        return True, "Internship / Intern+PPO eligible for 2027 student"

    return True, "Eligible for 2027 passout / fresher"


def is_eligible(job: JobListing, profile: dict[str, Any]) -> tuple[bool, str]:
    loc_ok, loc_reason = check_location_eligible(job, profile)
    if not loc_ok:
        return False, loc_reason
    exp_ok, exp_reason = check_batch_and_experience(job, profile)
    if not exp_ok:
        return False, exp_reason
    return True, f"{loc_reason} | {exp_reason}"
