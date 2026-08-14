from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"
REPORTS_DIR = REPO_ROOT / "reports"
SCHEMAS_DIR = REPO_ROOT / "schemas"

CONTROL_SIGNAL_PATH = CONFIG_DIR / "control_signal.json"
SYSTEM_PARAMS_PATH = CONFIG_DIR / "system_params.json"
RISK_GUARDRAILS_PATH = CONFIG_DIR / "risk_guardrails.json"
EVENTS_PATH = CONFIG_DIR / "events.json"

REPORTS_4H_DIR = REPORTS_DIR / "4h"
REPORTS_DAILY_DIR = REPORTS_DIR / "daily"
REPORTS_WEEKLY_DIR = REPORTS_DIR / "weekly"
ALL_TIME_DIR = REPORTS_DIR / "all_time"
SUMMARY_PATH = ALL_TIME_DIR / "summary.json"
EVOLUTION_LOG_PATH = ALL_TIME_DIR / "evolution_log.json"
README_PATH = REPO_ROOT / "README.md"


def ensure_report_dirs() -> None:
    for path in (REPORTS_4H_DIR, REPORTS_DAILY_DIR, REPORTS_WEEKLY_DIR, ALL_TIME_DIR):
        path.mkdir(parents=True, exist_ok=True)
