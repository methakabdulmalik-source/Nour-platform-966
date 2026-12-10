
from pathlib import Path

# ==================================================
# NOUR PLATFORM 966
# VERSION: 5.0
# STAGE: A.1
# ==================================================

PROJECT_NAME = "Nour-platform-966"
VERSION = "5.0"

BASE_DIR = Path(__file__).resolve().parent
COURSES_DIR = BASE_DIR / "courses"

RUNTIME_DIR = Path.home() / ".nour-platform-966"

# Educational reference configuration

SOURCE_FORMAT = "PDF"

SOURCE_PRIORITY = (
    "previous_exams",
    "textbook",
)

SUPPORTED_LANGUAGES = ("ar", "en")

ALLOW_EXTERNAL_SOURCES = False
ALLOW_INTERNET_SEARCH = False
ALLOW_PAID_AI = False

AI_BACKEND = "local"

AUTHORIZED_USE_ONLY = True
REQUIRE_SOURCE_EVIDENCE = True

BOT_COUNT = 1

# Basic configuration validation

def validate_config():
    assert PROJECT_NAME == "Nour-platform-966"
    assert BOT_COUNT == 1
    assert SOURCE_FORMAT == "PDF"
    assert AI_BACKEND == "local"
    assert not ALLOW_PAID_AI
    assert not ALLOW_EXTERNAL_SOURCES
    assert not ALLOW_INTERNET_SEARCH
    assert AUTHORIZED_USE_ONLY
    assert REQUIRE_SOURCE_EVIDENCE

    print("=" * 45)
    print(PROJECT_NAME)
    print("VERSION:", VERSION)
    print("STAGE: A.1")
    print("SOURCE FORMAT:", SOURCE_FORMAT)
    print("AI BACKEND:", AI_BACKEND)
    print("PAID AI: DISABLED")
    print("EXTERNAL SOURCES: DISABLED")
    print("A.1 CONFIG CHECK: PASS")
    print("=" * 45)


if __name__ == "__main__":
    validate_config()
  
