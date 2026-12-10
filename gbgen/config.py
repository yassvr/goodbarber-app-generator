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

# GoodBarber via le serveur MCP officiel (OAuth : python gb_mcp.py login)
GOODBARBER_MCP = os.getenv("GOODBARBER_MCP", "auto").lower()  # auto (si connecté) | on | off (dry-run)
GOODBARBER_MCP_URL = os.getenv("GOODBARBER_MCP_URL", "https://mcp.goodbarber.dev/v2/mcp")
GOODBARBER_APP_ID = os.getenv("GOODBARBER_APP_ID", "")
GOODBARBER_TOKEN_FILE = os.getenv("GOODBARBER_TOKEN_FILE", str(ROOT / ".goodbarber_oauth.json"))
GOODBARBER_OAUTH_PORT = int(os.getenv("GOODBARBER_OAUTH_PORT", "8765"))
GOODBARBER_CREATE_APP = os.getenv("GOODBARBER_CREATE_APP", "0") == "1"
GOODBARBER_GENERATED_STATUS = os.getenv("GOODBARBER_GENERATED_STATUS", "published")  # published | draft
GOODBARBER_MARK_PROVENANCE = os.getenv("GOODBARBER_MARK_PROVENANCE", "1") == "1"
GOODBARBER_MAX_ITEMS = int(os.getenv("GOODBARBER_MAX_ITEMS", "12"))

HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))
USER_AGENT = "Mozilla/5.0 (compatible; AppGenBot/0.1; hackathon prototype)"
MAX_PAGES = int(os.getenv("MAX_PAGES", "8"))
