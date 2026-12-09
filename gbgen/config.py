import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RUNS_DIR = Path(os.getenv("RUNS_DIR", ROOT / "runs"))
RUNS_DIR.mkdir(parents=True, exist_ok=True)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5-5")

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
SERPER_API_KEY = os.getenv("SERPER_API_KEY", "")
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "")

GOODBARBER_API_KEY = os.getenv("GOODBARBER_API_KEY", "")
GOODBARBER_APP_ID = os.getenv("GOODBARBER_APP_ID", "")
GOODBARBER_API_BASE = os.getenv("GOODBARBER_API_BASE", "https://api.goodbarber.net")

HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))
USER_AGENT = "Mozilla/5.0 (compatible; AppGenBot/0.1; hackathon prototype)"
MAX_PAGES = int(os.getenv("MAX_PAGES", "8"))
