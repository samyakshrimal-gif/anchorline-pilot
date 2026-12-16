"""Static configuration and environment for the Anchorline pilot.

Anything that Karthik may change during the pilot lives in state/rules.json
(see DEFAULT_RULES). Everything here is plumbing.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"

# ---- Pilot window -----------------------------------------------------------
# Set as GitHub repository variables PILOT_START / PILOT_END if the test window moves.
PILOT_START = os.getenv("PILOT_START") or "2026-12-16"   # window moved: starts 16 Dec
# Open-ended until told otherwise: the end date can be set by the repository variable
# PILOT_END or by the investment head by email (rule `pilot_end_date`).
PILOT_END = os.getenv("PILOT_END") or ""
TIMEZONE_MARKET = "America/New_York"
TIMEZONE_FIRM = "Asia/Kolkata"
STARTING_CAPITAL = 100_000.0

# ---- Who may change the rules -----------------------------------------------
AUTHORISED_SENDERS = [
    s.strip().lower()
    for s in os.getenv("AUTHORISED_SENDERS", "squad_1@pg27.mesaschool.co").split(",")
    if s.strip()
]

# ---- Secrets (GitHub Actions secrets) ---------------------------------------
ALPACA_KEY = os.getenv("ALPACA_API_KEY", "")
ALPACA_SECRET = os.getenv("ALPACA_SECRET_KEY", "")
ALPACA_TRADING_URL = "https://paper-api.alpaca.markets"   # paper ONLY, hard-coded on purpose
ALPACA_DATA_URL = "https://data.alpaca.markets"

GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")

# LLM: any OpenAI-compatible endpoint. Presets for free tiers.
LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or "gemini").lower()
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
_PRESETS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "openrouter": ("https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct:free"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
}
_base, _model = _PRESETS.get(LLM_PROVIDER, _PRESETS["gemini"])
LLM_BASE_URL = os.getenv("LLM_BASE_URL") or _base
LLM_MODEL = os.getenv("LLM_MODEL") or _model
# List price per 1M tokens (input, output) in USD, used to show what the run
# *would* cost on a paid tier. Free tier actual spend is $0.
LLM_PRICE_PER_M = (
    float(os.getenv("LLM_PRICE_IN", "0.30")),
    float(os.getenv("LLM_PRICE_OUT", "2.50")),
)

SEC_USER_AGENT = os.getenv("SEC_USER_AGENT") or "AnchorlinePilot research anchorline.pilot.research@gmail.com"
DASHBOARD_URL = os.getenv("DASHBOARD_URL") or "https://anchorline-pilot-eight.vercel.app"

DRY_RUN = os.getenv("DRY_RUN", "0") == "1"   # no orders, no emails

# ---- Rules Karthik can change by email --------------------------------------
DEFAULT_RULES = {
    "max_position_pct": 10.0,        # hard cap per stock, % of equity
    "target_position_pct": 6.0,      # what we buy at entry (room to drift under the cap)
    "min_cash_pct": 10.0,            # never let cash fall below this
    "max_hold_trading_days": 3,      # committee rule
    "planned_hold_trading_days": 2,  # exit on day 2 from late morning, a full day of slack
    "max_new_trades_per_day": 10,
    "max_open_positions": 14,
    "min_conviction": 0.62,          # combined score needed to trade
    "conviction_floor": 0.55,        # never go below this, even when behind on trade count
    "stop_loss_pct": 4.0,
    "take_profit_pct": 7.0,
    "min_price": 5.0,
    # Free Alpaca data is the IEX feed (~2-3% of US volume), so this is IEX-only
    # dollar volume: 500k on IEX is roughly 20M+ consolidated.
    "min_iex_dollar_volume": 500_000,
    "allow_short": False,
    "blocked_symbols": [],
    "allowed_symbols_only": [],      # empty = any
    "blocked_sources": [],
    "trading_paused": False,
    "report_to": ["squad_1@pg27.mesaschool.co"],
    "report_time_et": "08:45",       # = 19:15 IST, before the 20:00 IST open
    "target_completed_trades": 20,
    "extra_instructions": [],        # free-text changes Karthik sends that don't map to a field
    "pilot_end_date": "",            # last trading day (YYYY-MM-DD); empty = run until told to stop
    "trade_target_date": "",         # date by which the 20-trade minimum should be met (pacing only)
}
