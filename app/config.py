import os
from dotenv import load_dotenv

load_dotenv()

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", os.environ.get("OPENAI_MODEL", "claude-sonnet-4-6"))
OPENAI_GEN_MODEL = os.environ.get("OPENAI_GEN_MODEL", "gpt-4o")
USE_LLM = bool(ANTHROPIC_API_KEY)

TEAM_NAME = "Vera AI Challenge — Hybrid Engine"
TEAM_MEMBERS = ["Ansh Gupta"]
VERSION = "1.0.0"
CONTACT_EMAIL = "anshguptasjs@gmail.com"
SUBMITTED_AT = "2026-04-29T00:00:00Z"
MODEL_USED = ANTHROPIC_MODEL if USE_LLM else "hybrid-rule-engine-v1"

MAX_ACTIONS_PER_TICK = 20
LLM_TIMEOUT_SECONDS = 20
