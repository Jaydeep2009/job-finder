from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class JobType(str, Enum):
    JOB = "job"
    INTERNSHIP = "internship"
    INTERN_PPO = "intern_ppo"


@dataclass
class CompensationInfo:
    job_type: JobType
    is_explicit: bool = False
    ctc_lpa_min: Optional[float] = None
    ctc_lpa_max: Optional[float] = None
    stipend_inr_min: Optional[int] = None
    stipend_inr_max: Optional[int] = None
    ppo_lpa_min: Optional[float] = None
    ppo_lpa_max: Optional[float] = None
    is_top_company_tier: bool = False
    display_label: str = "Not Disclosed"
    passed: bool = False
    rejection_reason: Optional[str] = None


@dataclass
class JobListing:
    title: str
    company: str
    url: str
    source: str
    location: str = "India"
    description: str = ""
    job_type: JobType = JobType.JOB
    posted_at: Optional[datetime] = None
    deadline: Optional[datetime] = None
    deadline_raw: Optional[str] = None
    salary_raw: Optional[str] = None
    stipend_raw: Optional[str] = None
    experience_raw: Optional[str] = None
    batch_raw: Optional[str] = None
    skills: list[str] = field(default_factory=list)
    is_remote: bool = False
    is_ppo: bool = False

    # Populated during pipeline processing
    compensation: Optional[CompensationInfo] = None
    link_verified: bool = False
    final_url: Optional[str] = None
    confidence_score: int = 0
    score_breakdown: dict[str, int] = field(default_factory=dict)
    matched_keywords: list[str] = field(default_factory=list)
    short_summary: str = ""
    urgent_deadline: bool = False
    raw_meta: dict = field(default_factory=dict)
