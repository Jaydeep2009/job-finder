from __future__ import annotations

import json
import logging
from typing import Any

import requests

from src.models import JobListing

logger = logging.getLogger(__name__)


def enrich_top_listings_with_llm(jobs: list[JobListing], env: dict[str, Any], max_items: int = 25) -> list[JobListing]:
    """
    Optional AI enrichment using Gemini or Groq (only runs if GEMINI_API_KEY or GROQ_API_KEY is set).
    Improves short descriptions and verifies 2027 eligibility / hidden compensation notes.
    """
    gemini_key = env.get("gemini_api_key")
    groq_key = env.get("groq_api_key")
    if not gemini_key and not groq_key:
        return jobs

    candidates = jobs[:max_items]
    for job in candidates:
        prompt = (
            "You are screening a job for a 2027 B.E. Computer Engineering student (skills: Java, Spring Boot, "
            "REST APIs, Microservices, PostgreSQL, React, Node.js, Kotlin/Android, Firebase, Kafka, Docker, LLM APIs, 560+ DSA).\n"
            f"Title: {job.title}\nCompany: {job.company}\nLocation: {job.location}\n"
            f"Current Comp Label: {job.compensation.display_label if job.compensation else 'Unknown'}\n"
            f"Description snippet: {job.description[:1400]}\n\n"
            "Return valid JSON only with keys:\n"
            '{"summary": "<2 concise sentences describing the role and why it fits>", '
            '"eligible_2027": true/false, '
            '"detected_comp": "<CTC in LPA or monthly stipend if clearly stated, else empty string>"}'
        )
        try:
            raw_json = None
            if gemini_key:
                raw_json = _call_gemini(gemini_key, prompt)
            elif groq_key:
                raw_json = _call_groq(groq_key, prompt)

            if not raw_json:
                continue
            parsed = json.loads(raw_json)
            if parsed.get("summary"):
                job.short_summary = str(parsed["summary"]).strip()
            if parsed.get("eligible_2027") is False:
                job.confidence_score = max(0, job.confidence_score - 25)
            if parsed.get("detected_comp") and job.compensation and not job.compensation.is_explicit:
                job.compensation.display_label = f"{parsed['detected_comp']} (AI extracted)"
        except Exception as exc:
            logger.debug("LLM enrichment skipped for %s: %s", job.title, exc)

    return jobs


def _call_gemini(api_key: str, prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
    resp = requests.post(
        url,
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        },
        timeout=15,
    )
    if resp.status_code != 200:
        return ""
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"]


def _call_groq(api_key: str, prompt: str) -> str:
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": "llama-3.1-8b-instant",
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        },
        timeout=15,
    )
    if resp.status_code != 200:
        return ""
    return resp.json()["choices"][0]["message"]["content"]
