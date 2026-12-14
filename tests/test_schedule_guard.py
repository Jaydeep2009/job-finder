import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import main as main_mod
from src.models import JobListing

IST = timezone(timedelta(hours=5, minutes=30))


def test_targets_status_check():
    jobs = [JobListing(title=f"Role {i}", company="Co", url=f"https://ex.com/{i}", source="Test", confidence_score=85 if i < 20 else 65) for i in range(30)]
    met, hc, tot = main_mod._targets_status(jobs, min_high_conf=20, high_conf_cutoff=80, min_total=30)
    assert met and hc == 20 and tot == 30

    # Only 19 at 80%+ -> NOT met even with 30 total
    jobs[0].confidence_score = 79
    met2, hc2, tot2 = main_mod._targets_status(jobs, min_high_conf=20, high_conf_cutoff=80, min_total=30)
    assert not met2 and hc2 == 19 and tot2 == 30

    # 20 at 80%+ but only 25 total -> NOT met
    jobs[0].confidence_score = 85
    met3, hc3, tot3 = main_mod._targets_status(jobs[:25], min_high_conf=20, high_conf_cutoff=80, min_total=30)
    assert not met3 and hc3 == 20 and tot3 == 25


def test_already_ran_scheduled_today(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(main_mod, "DATA_DIR", tmp_path)
    now_ist = datetime(2026, 12, 12, 6, 43, tzinfo=IST)

    # Only workflow_dispatch ran yesterday -> should NOT skip
    (tmp_path / "run_history.json").write_text(
        json.dumps({"runs": [{"event": "workflow_dispatch", "date_ist": "2026-12-11"}]}),
        encoding="utf-8",
    )
    assert not main_mod._already_ran_scheduled_today(now_ist)

    # Manual dispatch today -> should NOT skip scheduled cron either
    (tmp_path / "run_history.json").write_text(
        json.dumps({"runs": [{"event": "workflow_dispatch", "date_ist": "2026-12-12"}]}),
        encoding="utf-8",
    )
    assert not main_mod._already_ran_scheduled_today(now_ist)

    # Scheduled run already succeeded today -> SHOULD skip backup cron
    (tmp_path / "run_history.json").write_text(
        json.dumps({"runs": [{"event": "schedule", "date_ist": "2026-12-12"}]}),
        encoding="utf-8",
    )
    assert main_mod._already_ran_scheduled_today(now_ist)
