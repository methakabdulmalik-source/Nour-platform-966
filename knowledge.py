
from pathlib import Path
import argparse
import json

from pypdf import PdfReader

from config import (
    PROJECT_NAME,
    CACHE_DIR,
    DEFAULT_COURSE_ID,
    get_course_pdf,
    initialize_runtime,
    calculate_sha256,
)

STAGE = "A.2.1"


def extract_course(course_id):

    initialize_runtime()

    pdf_path = get_course_pdf(course_id)

    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)

    reader = PdfReader(str(pdf_path))

    if reader.is_encrypted:
        raise ValueError("Encrypted PDF")

    pages = []
    review_count = 0

    for number, page in enumerate(
        reader.pages, start=1
    ):
        error = None

        try:
            text = (page.extract_text() or "").strip()
        except Exception as exc:
            text = ""
            error = type(exc).__name__

        needs_review = (
            error is not None or len(text) < 40
        )

        if needs_review:
            review_count += 1

        pages.append({
            "page": number,
            "text": text,
            "characters": len(text),
            "needs_review": needs_review,
            "extraction_error": error,
            "classification": "pending",
        })

        print(
            f"PAGE {number}: "
            f"characters={len(text)} | "
            f"review={needs_review}"
        )

    result = {
        "project": PROJECT_NAME,
        "stage": STAGE,
        "course_id": course_id,
        "source_file": pdf_path.name,
        "sha256": calculate_sha256(pdf_path),
        "total_pages": len(pages),
        "pages_needing_review": review_count,
        "pages": pages,
    }

    output = CACHE_DIR / f"{course_id}_knowledge.json"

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
    print("COURSE:", course_id)
    print("TOTAL PAGES:", len(pages))
    print("PAGES NEEDING REVIEW:", review_count)
    print("CLASSIFICATION: PENDING")
    print("OCR: PENDING")
    print("OUTPUT:", output)
    print("A.2.1 EXTRACTION CHECK: COMPLETE")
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
        print("A.2.1 EXTRACTION CHECK: FAIL")
        print("ERROR:", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
