from src.config_loader import load_settings
from src.filters.eligibility import is_eligible
from src.models import JobListing, JobType


def test_2027_batch_and_location_eligibility():
    profile = load_settings()["profile"]

    eligible_job = JobListing(
        title="Software Engineer Intern (2027 Batch)",
        company="Razorpay",
        url="https://example.com/1",
        source="Greenhouse",
        location="Bengaluru, India",
        description="Looking for final year 2027 passout students skilled in Java, Spring Boot, REST APIs.",
        job_type=JobType.INTERNSHIP,
    )
    ok, _ = is_eligible(eligible_job, profile)
    assert ok

    wrong_batch = JobListing(
        title="Software Engineer - Campus",
        company="Some Co",
        url="https://example.com/2",
        source="Unstop",
        location="Pune, India",
        description="Strictly open only for 2025 batch and 2026 batch graduates.",
        job_type=JobType.JOB,
    )
    ok_batch, _ = is_eligible(wrong_batch, profile)
    assert not ok_batch

    senior_role = JobListing(
        title="Senior Software Engineer - Java",
        company="Some Co",
        url="https://example.com/3",
        source="LinkedIn",
        location="Pune, India",
        description="Requires 5+ years of experience in Java.",
        job_type=JobType.JOB,
    )
    ok_sr, _ = is_eligible(senior_role, profile)
    assert not ok_sr

    us_only = JobListing(
        title="Software Engineer New Grad",
        company="US Startup",
        url="https://example.com/4",
        source="Greenhouse",
        location="San Francisco, CA, United States",
        description="Must reside in the US and be authorized to work in the US.",
        job_type=JobType.JOB,
    )
    ok_us, _ = is_eligible(us_only, profile)
    assert not ok_us

    remote_global = JobListing(
        title="Backend Developer (Java / Node.js)",
        company="Remote Co",
        url="https://example.com/5",
        source="Remotive",
        location="Remote (Worldwide)",
        description="Fresher / 0-1 years experience welcome.",
        job_type=JobType.JOB,
        is_remote=True,
    )
    ok_rem, _ = is_eligible(remote_global, profile)
    assert ok_rem

    dublin_boilerplate = JobListing(
        title="Software Engineer 3, Enterprise",
        company="MongoDB",
        url="https://example.com/6",
        source="Greenhouse",
        location="Dublin, Ireland",
        description="Our engineering teams across Europe and India collaborate daily.",
        job_type=JobType.JOB,
    )
    ok_dublin, _ = is_eligible(dublin_boilerplate, profile)
    assert not ok_dublin

    avp_role = JobListing(
        title="Backend Developer, AVP",
        company="Deutsche Bank",
        url="https://example.com/7",
        source="Workday",
        location="Bangalore, India",
        description="Java Spring Boot backend role.",
        job_type=JobType.JOB,
    )
    ok_avp, _ = is_eligible(avp_role, profile)
    assert not ok_avp

    generic_experienced = JobListing(
        title="Software Engineer - Java",
        company="Cisco",
        url="https://example.com/8",
        source="Workday",
        location="Bengaluru, India",
        description="Build scalable microservices in Java and Spring Boot for enterprise networking.",
        job_type=JobType.JOB,
    )
    ok_generic, _ = is_eligible(generic_experienced, profile)
    assert not ok_generic

    batch_2026_slash = JobListing(
        title="Software Engineer - Campus",
        company="Acme",
        url="https://example.com/9",
        source="Unstop",
        location="Pune, India",
        description="Open for 2025/2026 passout batch freshers only.",
        job_type=JobType.JOB,
    )
    ok_2026, _ = is_eligible(batch_2026_slash, profile)
    assert not ok_2026

    exp_1_plus = JobListing(
        title="Junior Software Developer",
        company="Startup",
        url="https://example.com/10",
        source="LinkedIn",
        location="Pune, India",
        description="Fresher / Junior welcome, must have 1+ years of full-time experience in Java.",
        job_type=JobType.JOB,
    )
    ok_1plus, _ = is_eligible(exp_1_plus, profile)
    assert not ok_1plus

    batch_2027_newgrad = JobListing(
        title="Software Engineer - University Graduate 2027",
        company="Adobe",
        url="https://example.com/11",
        source="Workday",
        location="Noida, India",
        description="Hiring 2027 batch B.E./B.Tech graduates skilled in Java, DSA, and REST APIs.",
        job_type=JobType.JOB,
    )
    ok_2027, _ = is_eligible(batch_2027_newgrad, profile)
    assert ok_2027

    # LinkedIn short card snippet passes pre-filter so LinkVerifier can fetch full JD,
    # then gets strictly checked post-enrichment
    short_card = JobListing(
        title="Software Engineer",
        company="Flipkart",
        url="https://in.linkedin.com/jobs/view/123",
        source="LinkedIn",
        location="Bengaluru, India",
        description="Software Engineer at Flipkart (Bengaluru, India)",
        job_type=JobType.JOB,
    )
    assert is_eligible(short_card, profile, is_pre_filter=True)[0]
    assert not is_eligible(short_card, profile, is_pre_filter=False)[0]
