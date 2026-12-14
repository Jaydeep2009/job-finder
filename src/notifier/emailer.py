from __future__ import annotations

import html
import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

import requests

from src.models import JobListing, JobType

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def _badge_color(score: int) -> tuple[str, str]:
    if score >= 80:
        return "#065f46", "#d1fae5"  # Green
    if score >= 65:
        return "#1e40af", "#dbeafe"  # Blue
    return "#92400e", "#fef3c7"      # Amber


def _render_job_card(job: JobListing) -> str:
    fg, bg = _badge_color(job.confidence_score)
    apply_url = html.escape(job.final_url or job.url, quote=True)
    title = html.escape(job.title)
    company = html.escape(job.company)
    location = html.escape(job.location)
    source = html.escape(job.source)
    comp_label = html.escape(job.compensation.display_label if job.compensation else "Not Disclosed")
    summary = html.escape(job.short_summary or "")

    if job.deadline:
        dl_str = job.deadline.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
        dl_badge = f"<span style='color:#b91c1c;font-weight:600;'>⏰ Closing Soon: {html.escape(dl_str)}</span>" if job.urgent_deadline else f"Apply by: {html.escape(dl_str)}"
    else:
        dl_badge = "Active / Rolling (Verified Open)"

    return f"""
    <div style="border:1px solid #e5e7eb;border-radius:10px;padding:16px;margin-bottom:14px;background:#ffffff;">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;">
        <div>
          <a href="{apply_url}" style="font-size:16px;font-weight:700;color:#111827;text-decoration:none;">{title}</a>
          <div style="font-size:14px;color:#374151;margin-top:3px;"><strong>{company}</strong> &bull; {location} &bull; <span style="color:#6b7280;font-size:12px;">via {source}</span></div>
        </div>
        <span style="background:{bg};color:{fg};font-weight:700;font-size:13px;padding:4px 10px;border-radius:999px;white-space:nowrap;">
          {job.confidence_score}% Match
        </span>
      </div>
      <div style="margin-top:10px;font-size:13px;color:#1f2937;">
        <span style="background:#f3f4f6;padding:3px 8px;border-radius:6px;font-weight:600;margin-right:8px;">💰 {comp_label}</span>
        <span style="color:#4b5563;">📅 {dl_badge}</span>
      </div>
      <p style="margin:10px 0 12px 0;font-size:13.5px;line-height:1.5;color:#4b5563;">{summary}</p>
      <div>
        <a href="{apply_url}" style="display:inline-block;background:#2563eb;color:#ffffff;font-size:13px;font-weight:600;padding:8px 14px;border-radius:6px;text-decoration:none;">
          Apply Now &rarr;
        </a>
      </div>
    </div>
    """


def render_email_html(
    jobs: list[JobListing],
    stats: dict[str, Any],
) -> str:
    now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")
    job_board_sources = {"Naukri", "Indeed", "Glassdoor"}
    board_jobs = [j for j in jobs if j.source in job_board_sources]
    other_jobs = [j for j in jobs if j.source not in job_board_sources]

    ppo_jobs = [j for j in other_jobs if j.job_type == JobType.INTERN_PPO]
    fte_jobs = [j for j in other_jobs if j.job_type == JobType.JOB]
    intern_jobs = [j for j in other_jobs if j.job_type == JobType.INTERNSHIP]

    def section(heading: str, items: list[JobListing]) -> str:
        if not items:
            return ""
        cards = "\n".join(_render_job_card(j) for j in items)
        return f"""
        <h2 style="font-size:17px;color:#111827;border-bottom:2px solid #e5e7eb;padding-bottom:6px;margin-top:24px;">
          {heading} ({len(items)})
        </h2>
        {cards}
        """

    empty_banner = ""
    if not jobs:
        empty_banner = """
        <div style="background:#f9fafb;border:1px dashed #d1d5db;border-radius:10px;padding:20px;text-align:center;color:#4b5563;margin-top:16px;">
          No brand-new unseen openings passed all 2027 batch, 7+ LPA / 15k+ stipend, and deadline filters today. All previously sent jobs were skipped so you never see duplicates.
        </div>
        """

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <div style="max-width:720px;margin:20px auto;background:#f9fafb;border-radius:12px;overflow:hidden;border:1px solid #e5e7eb;">
    <div style="background:linear-gradient(135deg,#1e3a8a,#2563eb);color:#ffffff;padding:22px 24px;">
      <h1 style="margin:0;font-size:20px;">Daily 2027 CSE Job &amp; Internship Digest</h1>
      <p style="margin:6px 0 0 0;font-size:13px;opacity:0.9;">
        Curated for Jaydeep Gaikwad &bull; {now_ist}
      </p>
    </div>
    <div style="padding:18px 24px;">
      <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:8px;padding:12px 16px;font-size:13px;color:#374151;">
        <strong>Run Summary:</strong> Found <strong>{len(jobs)}</strong> new verified openings
        (<strong>{stats.get('high_conf_80_plus', 0)}</strong> at 80%+ match &bull; {len(ppo_jobs)} Intern+PPO, {len(fte_jobs)} Full-Time 7+ LPA, {len(intern_jobs)} Internships 15k+, {len(board_jobs)} Naukri/Indeed/Glassdoor) &bull;
        Scanned <strong>{stats.get('raw_scraped', 0)}</strong> listings across <strong>{stats.get('waves_run', 1)}</strong> search wave(s) in <strong>{stats.get('duration_str', '0m')}</strong>.
        {'<div style="margin-top:6px;color:#065f46;font-weight:600;">✅ Target Met: &ge;20 opportunities at 80%+ match and &ge;30 total opportunities.</div>' if stats.get('targets_met') else '<div style="margin-top:6px;color:#92400e;">ℹ️ Completed all search waves up to safety limit; sending all verified unseen opportunities found so far.</div>'}
      </div>
      {empty_banner}
      {section("🚀 Internship + PPO (Focus: 7+ LPA PPO)", ppo_jobs)}
      {section("💼 Full-Time Jobs (7+ LPA / Top Tier)", fte_jobs)}
      {section("🎓 Internships (₹15,000+/month)", intern_jobs)}
      {section("🔍 Naukri, Indeed &amp; Glassdoor Openings", board_jobs)}
      <p style="margin-top:26px;font-size:12px;color:#6b7280;text-align:center;">
        All links verified active prior to delivery &bull; Duplicates filtered automatically &bull; Job Finder Workflow
      </p>
    </div>
  </div>
</body>
</html>"""


def render_email_text(jobs: list[JobListing], stats: dict[str, Any]) -> str:
    lines = [
        f"Daily 2027 CSE Job & Internship Digest ({len(jobs)} new openings)",
        f"Scanned {stats.get('raw_scraped', 0)} listings in {stats.get('duration_str', '0m')}",
        "=" * 60,
    ]
    for i, j in enumerate(jobs, 1):
        comp = j.compensation.display_label if j.compensation else "Not Disclosed"
        dl = j.deadline.astimezone(IST).strftime("%d %b %Y") if j.deadline else "Rolling / Active"
        lines.append(
            f"{i}. [{j.confidence_score}%] {j.title} - {j.company}\n"
            f"   Type: {j.job_type.value} | Comp: {comp} | Loc: {j.location} | Deadline: {dl}\n"
            f"   Summary: {j.short_summary}\n"
            f"   Apply: {j.final_url or j.url}\n"
        )
    return "\n".join(lines)


def send_digest_email(
    jobs: list[JobListing],
    stats: dict[str, Any],
    env: dict[str, Any],
    preview_path: Path | None = None,
) -> bool:
    html_body = render_email_html(jobs, stats)
    text_body = render_email_text(jobs, stats)
    today_str = datetime.now(IST).strftime("%d %b %Y")
    subject = f"🎯 [7 AM Digest] {len(jobs)} Verified 2027 Jobs & Internships — {today_str}"

    if preview_path is not None:
        preview_path.write_text(html_body, encoding="utf-8")
        logger.info("Wrote HTML email preview to %s", preview_path)

    if env.get("dry_run"):
        logger.info("DRY_RUN enabled; skipping live email send.")
        return True

    recipient = env.get("recipient_email")
    smtp_user = env.get("smtp_user")
    smtp_pass = env.get("smtp_pass")
    resend_key = env.get("resend_api_key")

    if smtp_user and smtp_pass:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"Job Finder Bot <{smtp_user}>"
        msg["To"] = recipient
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        with smtplib.SMTP(env["smtp_host"], env["smtp_port"], timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_user, [recipient], msg.as_string())
        logger.info("Sent email digest via SMTP to %s (%d listings)", recipient, len(jobs))
        return True

    if resend_key:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
            json={
                "from": "Job Finder <onboarding@resend.dev>",
                "to": [recipient],
                "subject": subject,
                "html": html_body,
                "text": text_body,
            },
            timeout=20,
        )
        if resp.status_code in (200, 201):
            logger.info("Sent email digest via Resend to %s (%d listings)", recipient, len(jobs))
            return True
        raise RuntimeError(f"Resend API failed ({resp.status_code}): {resp.text}")

    raise RuntimeError(
        "No email credentials configured! Set SMTP_USER + SMTP_PASS (Gmail App Password) or RESEND_API_KEY."
    )
