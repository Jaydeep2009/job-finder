from __future__ import annotations

import re
from typing import Any, Optional

from src.models import CompensationInfo, JobListing, JobType

USD_TO_INR = 84.0


def _parse_number(raw: str) -> Optional[float]:
    cleaned = raw.replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_lpa_values(text: str) -> list[float]:
    values: list[float] = []
    # 1) "7 LPA", "7.5 - 12 LPA", "10-14 Lakhs per annum", "7L - 10L"
    for m in re.finditer(
        r"(\d+(?:\.\d+)?)\s*(?:[-–to]+\s*(\d+(?:\.\d+)?)\s*)?(?:lpa|lakhs?\s*(?:per\s*annum|p\.?a\.?|/\s*yr|/\s*year)?|lac(?:s)?\s*(?:p\.?a\.?)?|l\s*p\.?a\.?)",
        text,
        re.I,
    ):
        v1 = _parse_number(m.group(1))
        if v1 is not None and 1.0 <= v1 <= 120.0:
            values.append(v1)
        if m.group(2):
            v2 = _parse_number(m.group(2))
            if v2 is not None and 1.0 <= v2 <= 120.0:
                values.append(v2)

    # 2) Annual INR numbers like "₹7,00,000 - ₹12,00,000" or "INR 800000 / year"
    for m in re.finditer(
        r"(?:₹|rs\.?|inr)\s*(\d[\d,]{5,9})(?:\s*[-–to]+\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]{5,9}))?\s*(?:/\s*(?:yr|year|annum)|per\s*annum|p\.?a\.?)?",
        text,
        re.I,
    ):
        v1 = _parse_number(m.group(1))
        if v1 is not None and v1 >= 200_000:
            values.append(round(v1 / 100_000.0, 2))
        if m.group(2):
            v2 = _parse_number(m.group(2))
            if v2 is not None and v2 >= 200_000:
                values.append(round(v2 / 100_000.0, 2))

    # 3) Annual USD salary like "$50,000 - $80,000/yr" or "$60k"
    for m in re.finditer(
        r"\$\s*(\d[\d,]{3,6}|(?:\d+(?:\.\d+)?)\s*[kK])\s*(?:[-–to]+\s*\$?\s*(\d[\d,]{3,6}|(?:\d+(?:\.\d+)?)\s*[kK]))?\s*(?:/\s*(?:yr|year)|per\s*year|annually)?",
        text,
    ):
        for g in (m.group(1), m.group(2)):
            if not g:
                continue
            g_l = g.lower().strip()
            if g_l.endswith("k"):
                num = _parse_number(g_l[:-1])
                usd = num * 1000.0 if num else None
            else:
                usd = _parse_number(g_l)
            if usd and usd >= 8000:
                lpa = round((usd * USD_TO_INR) / 100_000.0, 2)
                values.append(lpa)

    return values


def _extract_monthly_stipend(text: str) -> list[int]:
    values: list[int] = []
    # Match "₹15,000 - ₹25,000 /month", "15k - 25k/mo", "Rs. 20000 per month", "Stipend: 18000"
    for m in re.finditer(
        r"(?:₹|rs\.?|inr|stipend\s*:?\s*)?\s*(\d[\d,]{3,6}|\d+(?:\.\d+)?\s*[kK])\s*"
        r"(?:[-–to]+\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]{3,6}|\d+(?:\.\d+)?\s*[kK]))?\s*"
        r"(?:/\s*(?:month|mo|m)|per\s*month|p\.?m\.?|monthly)",
        text,
        re.I,
    ):
        for g in (m.group(1), m.group(2)):
            if not g:
                continue
            gl = g.lower().strip()
            if gl.endswith("k"):
                num = _parse_number(gl[:-1])
                val = int(num * 1000) if num else None
            else:
                num = _parse_number(gl)
                val = int(num) if num else None
            if val and 1000 <= val <= 500_000:
                values.append(val)

    # Also handle "$500 - $1500 / month"
    for m in re.finditer(
        r"\$\s*(\d[\d,]{2,5})\s*(?:[-–to]+\s*\$?\s*(\d[\d,]{2,5}))?\s*(?:/\s*(?:month|mo)|per\s*month|monthly)",
        text,
        re.I,
    ):
        for g in (m.group(1), m.group(2)):
            if not g:
                continue
            usd = _parse_number(g)
            if usd and 100 <= usd <= 25_000:
                values.append(int(usd * USD_TO_INR))

    return values


def _extract_ppo_lpa(text: str) -> list[float]:
    values: list[float] = []
    for m in re.finditer(
        r"(?:ppo|pre[- ]placement\s*offer|post\s*conversion|after\s*conversion|full[- ]time\s*(?:ctc|package|conversion)|ctc\s*(?:post|after)\s*intern(?:ship)?)"
        r"[^.\n]{0,60}?(\d+(?:\.\d+)?)\s*(?:[-–to]+\s*(\d+(?:\.\d+)?)\s*)?(?:lpa|lakhs?|l\b)",
        text,
        re.I,
    ):
        v1 = _parse_number(m.group(1))
        if v1 is not None and 1.0 <= v1 <= 120.0:
            values.append(v1)
        if m.group(2):
            v2 = _parse_number(m.group(2))
            if v2 is not None and 1.0 <= v2 <= 120.0:
                values.append(v2)
    return values


def is_verified_high_pay_company(company: str, companies_cfg: dict[str, Any]) -> bool:
    comp_l = (company or "").lower().strip()
    verified_list = [c.lower() for c in companies_cfg.get("verified_high_pay_companies", [])]
    return any(v in comp_l for v in verified_list)


def evaluate_compensation(
    job: JobListing,
    profile: dict[str, Any],
    companies_cfg: dict[str, Any],
) -> CompensationInfo:
    thresholds = profile["thresholds"]
    min_job_lpa = float(thresholds["min_job_ctc_lpa"])
    min_intern_stipend = int(thresholds["min_intern_stipend_inr"])
    min_ppo_lpa = float(thresholds["min_ppo_ctc_lpa"])

    combined_text = " ".join(
        p for p in (job.salary_raw or "", job.stipend_raw or "", job.title, job.description) if p
    )
    is_top_co = is_verified_high_pay_company(job.company, companies_cfg)

    # Check unpaid explicit rejection
    if re.search(r"\bunpaid\b|\bno\s+stipend\b|\bperformance[- ]based\s+only\b", combined_text, re.I):
        return CompensationInfo(
            job_type=job.job_type,
            is_explicit=True,
            is_top_company_tier=is_top_co,
            display_label="Unpaid / Performance-only",
            passed=False,
            rejection_reason="Unpaid internship/role rejected",
        )

    lpas = _extract_lpa_values(combined_text)
    stipends = _extract_monthly_stipend(combined_text)
    ppo_lpas = _extract_ppo_lpa(combined_text)

    # Handle structured Internshala / Unstop raw numbers when no "LPA" or "/month" suffix was captured
    if job.stipend_raw and not stipends:
        nums = [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]{3,6}", job.stipend_raw)]
        stipends.extend(n for n in nums if 1000 <= n <= 400_000)
    if job.salary_raw and not lpas:
        nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]{5,8}", job.salary_raw)]
        for n in nums:
            if n >= 100_000:
                lpas.append(round(n / 100_000.0, 2))

    info = CompensationInfo(job_type=job.job_type, is_top_company_tier=is_top_co)

    if lpas:
        info.ctc_lpa_min = min(lpas)
        info.ctc_lpa_max = max(lpas)
    if stipends:
        info.stipend_inr_min = min(stipends)
        info.stipend_inr_max = max(stipends)
    if ppo_lpas:
        info.ppo_lpa_min = min(ppo_lpas)
        info.ppo_lpa_max = max(ppo_lpas)

    # === Case 1: Intern + PPO (Focus on PPO >= 7 LPA!) ===
    if job.job_type == JobType.INTERN_PPO:
        # Use explicit PPO LPA first, fallback to LPA values in JD (excluding stipend converted mistakenly)
        effective_ppo = ppo_lpas or lpas
        if effective_ppo:
            info.is_explicit = True
            ppo_max = max(effective_ppo)
            ppo_min = min(effective_ppo)
            stip_str = f"Stipend ₹{info.stipend_inr_min:,}/mo + " if info.stipend_inr_min else ""
            ppo_str = f"PPO {ppo_min:g}-{ppo_max:g} LPA" if ppo_min != ppo_max else f"PPO {ppo_max:g} LPA"
            info.display_label = f"{stip_str}{ppo_str}"
            if ppo_max < min_ppo_lpa:
                info.passed = False
                info.rejection_reason = f"PPO {ppo_max:g} LPA < {min_ppo_lpa:g} LPA minimum"
                return info
            info.passed = True
            return info

        # PPO CTC not explicitly mentioned — check stipend & company tier
        if info.stipend_inr_max is not None:
            info.is_explicit = True
            info.display_label = f"₹{info.stipend_inr_min:,}/mo + PPO (CTC unlisted)"
            if info.stipend_inr_max < min_intern_stipend and not is_top_co:
                info.passed = False
                info.rejection_reason = f"Intern+PPO stipend ₹{info.stipend_inr_max:,}/mo < ₹{min_intern_stipend:,} & PPO unlisted"
                return info
            info.passed = True
            return info

        if is_top_co:
            info.display_label = "Intern + PPO (Top Tier Co. — 7+ LPA Expected)"
            info.passed = True
            return info

        info.display_label = "Intern + PPO (Compensation Unlisted — Verify PPO)"
        info.passed = True
        return info

    # === Case 2: Internship (>= ₹15,000/month) ===
    if job.job_type == JobType.INTERNSHIP:
        if info.stipend_inr_max is not None:
            info.is_explicit = True
            if info.stipend_inr_min != info.stipend_inr_max:
                info.display_label = f"₹{info.stipend_inr_min:,} - ₹{info.stipend_inr_max:,}/mo"
            else:
                info.display_label = f"₹{info.stipend_inr_max:,}/mo"

            if info.stipend_inr_max < min_intern_stipend:
                info.passed = False
                info.rejection_reason = f"Stipend ₹{info.stipend_inr_max:,}/mo < ₹{min_intern_stipend:,}/mo"
                return info
            info.passed = True
            return info

        # Handle annual pay listed on an internship/apprentice (e.g. INR 1,20,000/yr = ₹10,000/mo)
        if info.ctc_lpa_max is not None:
            monthly_equiv = int((info.ctc_lpa_max * 100_000.0) / 12.0)
            info.is_explicit = True
            info.stipend_inr_max = monthly_equiv
            info.display_label = f"₹{monthly_equiv:,}/mo (~{info.ctc_lpa_max:g} LPA)"
            if monthly_equiv < min_intern_stipend:
                info.passed = False
                info.rejection_reason = f"Annual intern pay ~₹{monthly_equiv:,}/mo < ₹{min_intern_stipend:,}/mo"
                return info
            info.passed = True
            return info

        if is_top_co:
            info.display_label = "Stipend Unlisted (Verified High-Pay Company)"
            info.passed = True
            return info

        # On Internshala, if stipend wasn't parsed or missing, reject to stay strict
        if job.source == "Internshala":
            info.passed = False
            info.rejection_reason = "Internshala listing missing >= 15k stipend"
            return info

        info.display_label = "Stipend Not Disclosed (Verify)"
        info.passed = True
        return info

    # === Case 3: Full-Time Job (>= 7 LPA) ===
    if info.ctc_lpa_max is not None:
        info.is_explicit = True
        if info.ctc_lpa_min != info.ctc_lpa_max:
            info.display_label = f"₹{info.ctc_lpa_min:g} - {info.ctc_lpa_max:g} LPA"
        else:
            info.display_label = f"₹{info.ctc_lpa_max:g} LPA"

        if info.ctc_lpa_max < min_job_lpa:
            info.passed = False
            info.rejection_reason = f"CTC {info.ctc_lpa_max:g} LPA < {min_job_lpa:g} LPA minimum"
            return info
        info.passed = True
        return info

    # Monthly salary given for full-time job (e.g., ₹25,000/month = 3 LPA -> Reject!)
    if info.stipend_inr_max is not None:
        annual_lpa = round((info.stipend_inr_max * 12.0) / 100_000.0, 2)
        info.is_explicit = True
        info.ctc_lpa_max = annual_lpa
        info.display_label = f"₹{info.stipend_inr_max:,}/mo (~{annual_lpa:g} LPA)"
        if annual_lpa < min_job_lpa:
            info.passed = False
            info.rejection_reason = f"Monthly FTE pay ~{annual_lpa:g} LPA < {min_job_lpa:g} LPA"
            return info
        info.passed = True
        return info

    if is_top_co:
        info.display_label = "CTC Unlisted (Verified 7+ LPA / Top Company)"
        info.passed = True
        return info

    if job.source == "Internshala":
        info.passed = False
        info.rejection_reason = "Internshala job missing >= 7 LPA CTC"
        return info

    info.display_label = "CTC Not Disclosed (Verify >= 7 LPA)"
    info.passed = True
    return info
