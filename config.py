
from pathlib import Path
import argparse
import hashlib
import re

# ==================================================
# NOUR PLATFORM 966
# VERSION: 5.1
# STAGE: A.1
# CENTRAL CONFIGURATION
# ==================================================

PROJECT_NAME = "Nour-platform-966"
VERSION = "5.1"
STAGE = "A.1"

# ==================================================
# PROJECT DIRECTORIES
# ==================================================

BASE_DIR = Path(__file__).resolve().parent
COURSES_DIR = BASE_DIR / "courses"

RUNTIME_DIR = Path.home() / ".nour-platform-966"
CACHE_DIR = RUNTIME_DIR / "cache"
DATABASE_DIR = RUNTIME_DIR / "database"
LOGS_DIR = RUNTIME_DIR / "logs"

# ==================================================
# COMBINED PDF STORAGE
# ==================================================

SOURCE_FORMAT = "PDF"

COURSE_STORAGE_MODE = "combined"
COURSE_PDF_DIRECTORY = "combined"
COURSE_PDF_FILENAME = "complete_course.pdf"

DEFAULT_COURSE_ID = "SLM183"

# Logical categories inside the combined PDF

SOURCE_PRIORITY = (
    "previous_exams",
    "textbook",
)

AUTO_CLASSIFY_PDF = True
REQUIRE_CLASSIFICATION_REVIEW = True

REQUIRE_SOURCE_EVIDENCE = True
ALLOW_EXTERNAL_SOURCES = False
ALLOW_INTERNET_SEARCH = False
ALLOW_UNSUPPORTED_ANSWERS = False

# ==================================================
# LOCAL AI CONFIGURATION
# ==================================================

AI_BACKEND = "local"

ALLOW_PAID_AI = False

SUPPORTED_LANGUAGES = ("ar", "en")

AUTHORIZED_USE_ONLY = True

# ==================================================
# SYSTEM CONFIGURATION
# ==================================================

BOT_COUNT = 1
SESSION_TIMEOUT_SECONDS = None

# ==================================================
# COURSE PDF PATH
# ==================================================

def get_course_pdf(course_id):
    if not re.fullmatch(
        r"[A-Za-z0-9_-]+", course_id
    ):
        raise ValueError("Invalid course ID")

    return (
        COURSES_DIR
        / course_id
        / COURSE_PDF_DIRECTORY
        / COURSE_PDF_FILENAME
    )


# ==================================================
# LOCAL RUNTIME DIRECTORIES
# ==================================================

def initialize_runtime():
    for directory in (
        RUNTIME_DIR,
        CACHE_DIR,
        DATABASE_DIR,
        LOGS_DIR,
    ):
        directory.mkdir(
            parents=True,
            exist_ok=True
        )


# ==================================================
# FILE INTEGRITY
# ==================================================

def calculate_sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for block in iter(
            lambda: file.read(65536), b""
        ):
            digest.update(block)

    return digest.hexdigest()


# ==================================================
# PDF VALIDATION
# ==================================================

def check_course(course_id):
    from pypdf import PdfReader

    pdf_path = get_course_pdf(course_id)

    if not pdf_path.is_file():
        raise FileNotFoundError(
            f"PDF not found: {pdf_path}"
        )

    if pdf_path.stat().st_size == 0:
        raise ValueError("PDF file is empty")

    with pdf_path.open("rb") as file:
        if file.read(5) != b"%PDF-":
            raise ValueError("Invalid PDF header")

    reader = PdfReader(
        str(pdf_path),
        strict=False
    )

    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")

    page_count = len(reader.pages)

    if page_count < 1:
        raise ValueError("PDF contains no pages")

    for page in reader.pages:
        _ = page.mediabox

    checksum = calculate_sha256(pdf_path)

    print("-" * 50)
    print("COURSE:", course_id)
    print("FILE:", pdf_path.name)
    print("STORAGE MODE:", COURSE_STORAGE_MODE)
    print("PAGES:", page_count)
    print("SIZE BYTES:", pdf_path.stat().st_size)
    print("SHA256:", checksum)
    print("PDF STRUCTURE CHECK: PASS")
    print("CONTENT CLASSIFICATION: PENDING A.2")
    print("-" * 50)

    return True


# ==================================================
# CONFIGURATION VALIDATION
# ==================================================

def validate_config():
    checks = {
        "PROJECT NAME":
            PROJECT_NAME == "Nour-platform-966",

        "VERSION":
            VERSION == "5.1",

        "BOT COUNT":
            BOT_COUNT == 1,

        "PDF FORMAT":
            SOURCE_FORMAT == "PDF",

        "COMBINED PDF":
            COURSE_STORAGE_MODE == "combined",

        "PDF FILENAME":
            COURSE_PDF_FILENAME
            == "complete_course.pdf",

        "SOURCE ORDER":
            SOURCE_PRIORITY
            == ("previous_exams", "textbook"),

        "LOCAL AI":
            AI_BACKEND == "local",

        "PAID AI DISABLED":
            not ALLOW_PAID_AI,

        "EXTERNAL SOURCES DISABLED":
            not ALLOW_EXTERNAL_SOURCES,

        "INTERNET SEARCH DISABLED":
            not ALLOW_INTERNET_SEARCH,

        "SOURCE EVIDENCE REQUIRED":
            REQUIRE_SOURCE_EVIDENCE,

        "UNSUPPORTED ANSWERS DISABLED":
            not ALLOW_UNSUPPORTED_ANSWERS,

        "AUTHORIZED USE":
            AUTHORIZED_USE_ONLY,

        "MANUAL SESSION STOP":
            SESSION_TIMEOUT_SECONDS is None,
    }

    print("=" * 50)
    print(PROJECT_NAME)
    print("VERSION:", VERSION)
    print("STAGE:", STAGE)
    print("=" * 50)

    for name, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        print(f"{name}: {status}")

    if not all(checks.values()):
        raise RuntimeError(
            "Configuration validation failed"
        )

    print("=" * 50)
    print("A.1 CONFIG CHECK: PASS")
    print("=" * 50)

    return True


# ==================================================
# MAIN ENTRY POINT
# ==================================================

def main():
    parser = argparse.ArgumentParser(
        description="Nour Platform 966 - Stage A.1"
    )

    parser.add_argument(
        "--check-course",
        metavar="COURSE_ID"
    )

    parser.add_argument(
        "--check-all",
        action="store_true"
    )

    args = parser.parse_args()

    try:
        validate_config()
        initialize_runtime()

        if args.check_all:

            if not COURSES_DIR.is_dir():
                raise FileNotFoundError(
                    "Courses directory not found"
                )

            courses = sorted(
                path.name
                for path in COURSES_DIR.iterdir()
                if path.is_dir()
            )

            if not courses:
                raise ValueError(
                    "No courses found"
                )

            for course_id in courses:
                check_course(course_id)

            print("ALL COURSE PDF CHECKS: PASS")

        elif args.check_course:
            check_course(args.check_course)

        else:
            check_course(DEFAULT_COURSE_ID)

        print("A.1 LOCAL CHECKS: PASS")
        return 0

    except Exception as error:
        print("A.1 LOCAL CHECKS: FAIL")
        print("ERROR:", error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
