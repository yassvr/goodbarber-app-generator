import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)  # le .env du projet gagne sur les variables Windows

RUNS_DIR = Path(os.getenv("RUNS_DIR", ROOT / "runs"))
RUNS_DIR.mkdir(parents=True, exist_ok=True)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5-5")  # modèle Claude principal (si ANTHROPIC_API_KEY)
ANTHROPIC_EFFORT = os.getenv("ANTHROPIC_EFFORT", "medium")  # low | medium | high : réflexion et coût
ANTHROPIC_MAX_CHARS = int(os.getenv("ANTHROPIC_MAX_CHARS", "40000"))  # taille max de la consigne envoyée
# Gemini (Google AI Studio) : utilisé si ANTHROPIC_API_KEY est vide, ou si LLM_PROVIDER=gemini
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "") or os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
# modèle de secours si le principal est surchargé (503) ou renvoie un JSON invalide
# (plusieurs, séparés par des virgules, essayés dans l'ordre)
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash,gemini-3-flash-preview")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "")  # anthropic | gemini | openai | vide = automatique
# OpenAI (ChatGPT) : principal si c'est la seule clé, sinon secours quand Gemini est indisponible
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
# n'importe quel service compatible OpenAI (OpenRouter, Mistral, Ollama local...) : changer l'adresse et le modèle
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
# Groq : gratuit (avec limites), compatible OpenAI ; secours conseillé quand Gemini est indisponible
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# modèles Groq de secours si le principal rend une réponse vide ou est saturé (séparés par des virgules)
GROQ_FALLBACK_MODELS = os.getenv("GROQ_FALLBACK_MODELS", "qwen/qwen3.8-27b,openai/gpt-oss-20b")
# limite gratuite de Groq en jetons par minute (consigne + réponse demandée) ; ajustée d'après les refus
GROQ_TPM = int(os.getenv("GROQ_TPM", "8000"))
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")

# Mistral (offre gratuite « Experiment », clé sur console.mistral.ai) : juge IA
# OpenRouter (API compatible OpenAI) : modèles gratuits « :free ». Vide = le meilleur modèle gratuit du moment
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "")
OPENROUTER_FALLBACK_MODELS = os.getenv("OPENROUTER_FALLBACK_MODELS", "")
JUDGE_OPENROUTER_MODEL = os.getenv("JUDGE_OPENROUTER_MODEL", "")
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY", "")
MISTRAL_BASE_URL = os.getenv("MISTRAL_BASE_URL", "https://api.mistral.ai/v1").rstrip("/")

# LLM-as-a-judge : panel de juges gratuits (ceux dont la clé manque sont ignorés)
JUDGES = os.getenv("JUDGES", "claude,gemini,llama,mistral,gptoss,openrouter")
JUDGE_CLAUDE_MODEL = os.getenv("JUDGE_CLAUDE_MODEL", "claude-haiku-5-5")  # juge Claude (économique)
JUDGE_GEMINI_MODEL = os.getenv("JUDGE_GEMINI_MODEL", GEMINI_MODEL)
# second juge Groq : un modèle ouvert (Qwen, Llama...) ; s'il n'est pas servi, le meilleur disponible est pris
JUDGE_LLAMA_MODEL = os.getenv("JUDGE_LLAMA_MODEL", "qwen/qwen3.8-27b")
JUDGE_MISTRAL_MODEL = os.getenv("JUDGE_MISTRAL_MODEL", "mistral-small-latest")
JUDGE_GPTOSS_MODEL = os.getenv("JUDGE_GPTOSS_MODEL", "openai/gpt-oss-120b")
JUDGE_TIMEOUT = int(os.getenv("JUDGE_TIMEOUT", "60"))  # secondes max par juge (ils tournent en parallèle)
JUDGE_MAX_CHARS = int(os.getenv("JUDGE_MAX_CHARS", "24000"))  # taille du dossier envoyé à chaque juge
# 1 => les juges contrôlent et corrigent l'app avant chaque publication (étape 5 du pipeline)
JUDGE_GATE = os.getenv("JUDGE_GATE", "1") == "1"
# 1 => après corrections, les juges renotent l'app (note avant / après)
JUDGE_REJUDGE = os.getenv("JUDGE_REJUDGE", "1") == "1"

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
SERPER_API_KEY = os.getenv("SERPER_API_KEY", "")
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "")

# GoodBarber via le serveur MCP officiel (OAuth : python gb_mcp.py login)
GOODBARBER_MCP = os.getenv("GOODBARBER_MCP", "auto").lower()  # auto (si connecté) | on | off (dry-run)
# 1 => crée une app neuve à chaque run (myapp_propose + myapp_create) : adresse générique obligatoire
GOODBARBER_CREATE_APP = os.getenv("GOODBARBER_CREATE_APP", "0") == "1"
GOODBARBER_APP_ID = "" if GOODBARBER_CREATE_APP else os.getenv("GOODBARBER_APP_ID", "").strip()
# Avec un id d'app, on utilise l'adresse propre à l'app (celle du back-office) : les outils n'y
# prennent pas d'argument `app`. Sans id : adresse générique, l'app est choisie à l'exécution.
GOODBARBER_MCP_URL = os.getenv("GOODBARBER_MCP_URL", "").strip() or (
    f"https://mcp.goodbarber.dev/v2/{GOODBARBER_APP_ID}/mcp" if GOODBARBER_APP_ID
    else "https://mcp.goodbarber.dev/v2/mcp")
# Vrai si l'adresse désigne déjà une seule app (…/v2/<app_id>/mcp)
GOODBARBER_MCP_PER_APP = bool(re.search(r"/v2/[0-9]+/mcp/?$", GOODBARBER_MCP_URL))
# Un fichier de jetons par adresse de serveur (les jetons OAuth sont liés à l'adresse)
GOODBARBER_TOKEN_FILE = os.getenv("GOODBARBER_TOKEN_FILE", "") or str(
    ROOT / (f".goodbarber_oauth_{GOODBARBER_APP_ID}.json" if GOODBARBER_MCP_PER_APP and GOODBARBER_APP_ID
            else ".goodbarber_oauth.json"))
GOODBARBER_OAUTH_PORT = int(os.getenv("GOODBARBER_OAUTH_PORT", "8765"))
GOODBARBER_GENERATED_STATUS = os.getenv("GOODBARBER_GENERATED_STATUS", "published")  # published | draft
GOODBARBER_MARK_PROVENANCE = os.getenv("GOODBARBER_MARK_PROVENANCE", "1") == "1"
# 1 => masque les pages et blocs d'accueil du modèle de départ qui ne viennent pas du plan
GOODBARBER_HIDE_TEMPLATE = os.getenv("GOODBARBER_HIDE_TEMPLATE", "1") == "1"
GOODBARBER_MAX_ITEMS = int(os.getenv("GOODBARBER_MAX_ITEMS", "12"))

HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))
USER_AGENT = "Mozilla/5.0 (compatible; AppGenBot/0.1; hackathon prototype)"
MAX_PAGES = int(os.getenv("MAX_PAGES", "12"))
