# 2027 CSE Job & Internship Finder (GitHub Actions)

Automated daily job & internship scraper tailored for **Jaydeep Gaikwad** (B.E. Computer Engineering, **2027 Batch**, Java / Spring Boot / React / Node.js / Kotlin / PostgreSQL / Distributed Systems / LLM APIs).

Runs automatically via GitHub Actions every morning starting at **6:15 AM IST (00:45 UTC)**, scrapes and verifies opportunities across **30–40 minutes**, and emails a ranked digest with **Confidence Scores**, descriptions, and verified apply links to **`jaysgaikwad123@gmail.com`** right around **7:00 AM IST**.

## Key Rules Enforced
- **2027 Passout Eligibility**: Filters out senior roles (2+ yrs exp, Senior/Lead/Manager) and batches restricted exclusively to 2024/2025/2026.
- **Location**: **India** (Pune, Bengaluru, Hyderabad, Mumbai, NCR, Chennai, etc.) or **Work From Home / Remote**.
- **Compensation Floors**:
  - Full-time Jobs: **>= 7 LPA** (or verified top product/MNC companies that don't publish CTC)
  - Internships: **>= ₹15,000/month**
  - Internship + PPO: **Focus on PPO >= 7 LPA**
- **Valid Links & Deadlines**: Verifies HTTP 200 status, rejects closed/expired pages, extracts deadlines (including JSON-LD `validThrough`), and drops any listing whose deadline expires before the 7:00 AM IST email arrives.
- **Zero Repeats**: Commits `data/seen_jobs.json` after every run with URL canonicalization + fuzzy `(company, title)` cross-board deduplication.

## Sources Covered
### Built-in (No API Keys Needed)
- **Direct Company ATS APIs (120+ Top Companies)**: Greenhouse, Lever, Ashby, SmartRecruiters, Workday CXS (NVIDIA, Adobe, Salesforce, Cisco, Qualcomm, Mastercard, Barclays, Deutsche Bank, Wells Fargo, PayPal, Intuit, Walmart Global Tech, Razorpay, PhonePe, Groww, CRED, Swiggy, Zepto, Meesho, Postman, BrowserStack, Databricks, Rubrik, Cloudflare, etc.)
- **Big Tech**: Microsoft Careers, Amazon Jobs, Atlassian Careers
- **Indian Student & Job Portals**: Unstop, Internshala, LinkedIn Guest Search
- **Remote / WFH Boards**: Remotive, RemoteOK, Himalayas

### Optional Platform API Keys (Even Wider Coverage)
Add any of these in GitHub Repo **Settings → Secrets and variables → Actions** to unlock extra platforms automatically:

| Secret Name | Platform / Purpose | Free Tier? |
|---|---|---|
| `SMTP_USER` *(Required)* | Gmail address (`jaysgaikwad123@gmail.com`) | Free |
| `SMTP_PASS` *(Required)* | 16-char Gmail App Password (under Google Account → Security → 2FA → App Passwords) | Free |
| `ADZUNA_APP_ID` & `ADZUNA_APP_KEY` | Adzuna India Jobs API | Yes (developer.adzuna.com) |
| `JOOBLE_API_KEY` | Jooble India Jobs API | Yes (jooble.org/api/about) |
| `RAPIDAPI_KEY` | JSearch (Google for Jobs aggregator: LinkedIn, Naukri, Glassdoor, Indeed) | Yes (200–500 req/mo free) |
| `SERPER_API_KEY` | Serper.dev Google Search for fresh 2027 off-campus & ATS links | Yes (2,500 free queries) |
| `GEMINI_API_KEY` or `GROQ_API_KEY` | Optional AI summary & hidden CTC/eligibility verification | Yes (free tier) |

## Local Testing
```bash
pip install -r requirements.txt
pytest
python -m src.main --quick --dry-run
```
This writes `preview_email.html` locally without sending an email or mutating `data/seen_jobs.json`.
