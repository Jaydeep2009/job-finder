import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import main as main_mod

IST = timezone(timedelta(hours=5, minutes=30))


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
