from src.config_loader import load_settings
from src.filters.compensation import evaluate_compensation
from src.models import JobListing, JobType


def _settings():
    return load_settings()


def test_job_7_lpa_pass_and_fail():
    cfg = _settings()
    profile, companies = cfg["profile"], cfg["companies"]

    low_job = JobListing(
        title="Junior Software Developer",
        company="Some Startup",
        url="https://example.com/1",
        source="Test",
        description="CTC: 4.5 LPA - 5.5 LPA for freshers.",
        job_type=JobType.JOB,
    )
    res_low = evaluate_compensation(low_job, profile, companies)
    assert not res_low.passed

    ok_job = JobListing(
        title="Software Engineer (Java)",
        company="Some Startup",
        url="https://example.com/2",
        source="Test",
        description="Compensation: ₹8,00,000 - ₹12,00,000 per annum.",
        job_type=JobType.JOB,
    )
    res_ok = evaluate_compensation(ok_job, profile, companies)
    assert res_ok.passed
    assert res_ok.ctc_lpa_min == 8.0


def test_internship_15k_pass_and_fail():
    cfg = _settings()
    profile, companies = cfg["profile"], cfg["companies"]

    low_intern = JobListing(
        title="Java Intern",
        company="Random Agency",
        url="https://example.com/3",
        source="Internshala",
        stipend_raw="₹10,000 /month",
        job_type=JobType.INTERNSHIP,
    )
    assert not evaluate_compensation(low_intern, profile, companies).passed

    ok_intern = JobListing(
        title="Backend Intern",
        company="Random Agency",
        url="https://example.com/4",
        source="Internshala",
        stipend_raw="₹15,000 - ₹25,000 /month",
        job_type=JobType.INTERNSHIP,
    )
    assert evaluate_compensation(ok_intern, profile, companies).passed


def test_intern_ppo_focus_on_7_lpa_ppo():
    cfg = _settings()
    profile, companies = cfg["profile"], cfg["companies"]

    low_ppo = JobListing(
        title="SDE Intern + PPO",
        company="Acme Corp",
        url="https://example.com/5",
        source="Unstop",
        description="Stipend: ₹20,000/month. Pre-Placement Offer (PPO) of 5 LPA after 6 months.",
        job_type=JobType.INTERN_PPO,
        is_ppo=True,
    )
    res_low = evaluate_compensation(low_ppo, profile, companies)
    assert not res_low.passed

    good_ppo = JobListing(
        title="SDE Intern + PPO",
        company="Acme Corp",
        url="https://example.com/6",
        source="Unstop",
        description="Stipend: ₹25,000/month. Full-time conversion PPO: 9-12 LPA.",
        job_type=JobType.INTERN_PPO,
        is_ppo=True,
    )
    res_good = evaluate_compensation(good_ppo, profile, companies)
    assert res_good.passed


def test_top_company_unlisted_ctc_allowed():
    cfg = _settings()
    profile, companies = cfg["profile"], cfg["companies"]

    msft = JobListing(
        title="Software Engineer Intern",
        company="Microsoft",
        url="https://jobs.careers.microsoft.com/123",
        source="Microsoft Careers",
        description="Join Microsoft India as a Software Engineering Intern.",
        job_type=JobType.INTERNSHIP,
    )
    res = evaluate_compensation(msft, profile, companies)
    assert res.passed
    assert res.is_top_company_tier


def test_annual_salary_on_internship_converted_to_monthly():
    cfg = _settings()
    profile, companies = cfg["profile"], cfg["companies"]

    low_apprentice = JobListing(
        title="Apprentice Software Engineer",
        company="Some Co",
        url="https://www.naukri.com/1",
        source="Naukri",
        salary_raw="INR 50000-125000/year",
        job_type=JobType.INTERNSHIP,
    )
    assert not evaluate_compensation(low_apprentice, profile, companies).passed

    good_intern_yr = JobListing(
        title="Software Developer Intern",
        company="Some Co",
        url="https://www.naukri.com/2",
        source="Naukri",
        salary_raw="INR 240000-300000/year",
        job_type=JobType.INTERNSHIP,
    )
    assert evaluate_compensation(good_intern_yr, profile, companies).passed
