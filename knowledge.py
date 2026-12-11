
import argparse
import json
import re
import unicodedata
from collections import Counter

import pymupdf
from pypdf import PdfReader

from config import (
    PROJECT_NAME,
    CACHE_DIR,
    DEFAULT_COURSE_ID,
    get_course_pdf,
    initialize_runtime,
    calculate_sha256,
)

STAGE = "A.2.3"
REVISION = "A.2.3.1"


def normalize_text(text):

    text = unicodedata.normalize("NFKC", text)

    text = "".join(
        char for char in text
        if unicodedata.category(char) != "Cf"
    )

    text = re.sub(r"[\u064B-\u065F]", "", text)

    text = text.replace("\u0640", "")

    return re.sub(r"\s+", " ", text).strip()


def compact_text(text):

    text = normalize_text(text)

    text = text.translate(str.maketrans({
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
    }))

    return re.sub(r"\s+", "", text)


def classify_page(text):

    normalized = normalize_text(text)

    if not normalized:
        return "unknown"

    header = normalized[:250]

    compact_header = compact_text(header)

    reference_headers = (
        "المرجع الأساسي للمقرر",
        "المراجع الأساسية",
        "المراجع والمصادر",
    )

    if any(
        compact_text(word) in compact_header
        for word in reference_headers
    ):
        return "references"

    numbered_lines = len(re.findall(
        r"(?m)^\s*[-–]?\s*\d{1,4}\s*[-–.)]",
        text
    ))

    question_markers = len(re.findall(
        r"[؟?]|\b(?:صح|خطأ|خطا)\b",
        normalized
    ))

    option_markers = len(re.findall(
        r"(?:^|\s)[أابجد]\s*[-.)]",
        normalized
    ))

    if (
        numbered_lines >= 3
        or option_markers >= 6
        or question_markers >= 5
    ):
        return "previous_exams"

    textbook_headers = (
        "مقدمة عامة",
        "الفصل الأول",
        "الوحدة الأولى",
        "أهداف المقرر",
    )

    if any(
        compact_text(word) in compact_header
        for word in textbook_headers
    ):
        return "textbook"

    return "unknown"


def inspect_visual_content(page):

    return {
        "drawing_count": len(page.get_drawings()),
        "image_count": len(page.get_images()),
        "annotation_count": sum(
            1 for _ in (page.annots() or [])
        ),
    }


def extract_course(course_id):

    initialize_runtime()

    pdf_path = get_course_pdf(course_id)

    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)

    reader = PdfReader(str(pdf_path))

    if reader.is_encrypted:
        raise ValueError("Encrypted PDF")

    pages = []
    categories = Counter()

    with pymupdf.open(str(pdf_path)) as document:

        if len(document) != len(reader.pages):
            raise ValueError("Page count mismatch")

        for index, page in enumerate(document):

            primary_text = ""
            extraction_error = None

            try:

                primary_text = (
                    reader.pages[index].extract_text()
                    or ""
                ).strip()

            except Exception as exc:

                extraction_error = type(exc).__name__

            secondary_text = (
                page.get_text("text") or ""
            ).strip()

            text = primary_text or secondary_text

            normalized = normalize_text(text)

            classification = classify_page(text)

            visual = inspect_visual_content(page)

            arabic_chars = len(re.findall(
                r"[\u0621-\u064A]",
                normalized
            ))

            english_chars = len(re.findall(
                r"[A-Za-z]",
                normalized
            ))

            flags = []

            if len(normalized) < 40:
                flags.append("LOW_TEXT")

            if extraction_error:
                flags.append("EXTRACTION_ERROR")

            if classification == "unknown":
                flags.append("UNKNOWN_CATEGORY")

            if "\ufffd" in text:
                flags.append("INVALID_CHARACTERS")

            if visual["image_count"] > 0:
                flags.append("IMAGE_REVIEW")

            if visual["drawing_count"] > 0:
                flags.append("VISUAL_REVIEW")

            categories[classification] += 1

            pages.append({

                "page": index + 1,

                "text": text,

                "normalized_text": normalized,

                "characters": len(text),

                "arabic_characters": arabic_chars,

                "english_characters": english_chars,

                "classification": classification,

                "classification_verified": False,

                "visual_content": visual,

                "review_flags": flags,

                "needs_review": True,

                "extraction_error": extraction_error,

            })

            print(
                f"PAGE {index + 1}: "
                f"type={classification} | "
                f"characters={len(text)} | "
                f"drawings={visual['drawing_count']} | "
                f"flags={len(flags)}"
            )

    if not pages:
        raise ValueError("No pages extracted")

    result = {

        "project": PROJECT_NAME,

        "stage": STAGE,

        "revision": REVISION,

        "course_id": course_id,

        "source_file": pdf_path.name,

        "sha256": calculate_sha256(pdf_path),

        "total_pages": len(pages),

        "pages_needing_review": len(pages),

        "classification_summary": dict(categories),

        "classification_status": "PENDING_REVIEW",

        "pages": pages,

    }

    output = CACHE_DIR / (
        f"{course_id}_knowledge.json"
    )

    temporary = output.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    temporary.replace(output)

    print("=" * 50)

    print("PROJECT:", PROJECT_NAME)

    print("STAGE:", STAGE)

    print("REVISION:", REVISION)

    print("COURSE:", course_id)

    print("TOTAL PAGES:", len(pages))

    print("CLASSIFICATION SUMMARY:")

    for category, count in sorted(
        categories.items()
    ):

        print(f"{category}: {count}")

    print(
        "UNKNOWN PAGES:",
        categories.get("unknown", 0)
    )

    print("HUMAN REVIEW: REQUIRED")

    print("OUTPUT:", output)

    print("A.2.3 PDF AUDIT: COMPLETE")

    print("=" * 50)

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--course",
        default=DEFAULT_COURSE_ID
    )

    args = parser.parse_args()

    try:

        extract_course(args.course)

        return 0

    except Exception as exc:

        print("A.2.3 PDF AUDIT: FAIL")

        print("ERROR:", exc)

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
