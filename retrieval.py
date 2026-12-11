
import argparse
import json
import re
import unicodedata
from collections import Counter

STAGE = "A.2.4"


def tokens(text):

    text = unicodedata.normalize(
        "NFKC", text
    ).casefold()

    text = "".join(
        c for c in text
        if unicodedata.category(c)
        not in ("Cf", "Mn")
    )

    text = text.translate(
        str.maketrans("أإآٱى", "ااااي")
    ).replace("ـ", "")

    return re.findall(
        r"[^\W_]+", text, re.UNICODE
    )


def search(data, course, query, limit=5):

    if data.get("course_id") != course:
        raise ValueError("COURSE MISMATCH")

    terms = set(tokens(query))

    if not terms:
        raise ValueError("EMPTY QUERY")

    results = []

    for page in data["pages"]:

        if (
            page.get("classification") != "textbook"
            or page.get("classification_verified")
            is not True
            or page.get("needs_review")
            is not False
        ):
            continue

        counts = Counter(
            tokens(page["text"])
        )

        matches = terms.intersection(counts)

        if matches:

            results.append({
                "page": page["page"],
                "score": len(matches) / len(terms),
                "text": page["text"],
            })

    return sorted(
        results,
        key=lambda r: (
            -r["score"], r["page"]
        )
    )[:limit]


def self_test():

    data = {
        "course_id": "DEMO",
        "pages": [
            {
                "page": 1,
                "classification": "textbook",
                "classification_verified": True,
                "needs_review": False,
                "text": "التخطيط للكتابة. Writing skills.",
            },
            {
                "page": 2,
                "classification": "textbook",
                "classification_verified": False,
                "needs_review": True,
                "text": "التخطيط Writing",
            },
            {
                "page": 3,
                "classification": "previous_exams",
                "classification_verified": True,
                "needs_review": False,
                "text": "التخطيط Writing",
            },
        ],
    }

    assert [
        r["page"] for r in
        search(data, "DEMO", "التَّخطيط")
    ] == [1]

    assert [
        r["page"] for r in
        search(data, "DEMO", "WRITING")
    ] == [1]

    assert not search(
        data, "DEMO", "astronomy"
    )

    try:
        search(data, "OTHER", "Writing")

    except ValueError:
        pass

    else:
        raise AssertionError(
            "Course isolation failed"
        )

    print("A.2.4 SELF TEST: PASS")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--self-test",
        action="store_true"
    )

    parser.add_argument(
        "--course",
        default="SLM183"
    )

    parser.add_argument("--query")

    args = parser.parse_args()

    if args.self_test:

        self_test()

        return 0

    if not args.query:
        parser.error("--query is required")

    from config import (
        CACHE_DIR,
        get_course_pdf,
        calculate_sha256,
    )

    try:

        pdf = get_course_pdf(args.course)

        path = CACHE_DIR / (
            f"{args.course}_knowledge.json"
        )

        data = json.loads(
            path.read_text(encoding="utf-8")
        )

        if data.get("sha256") != calculate_sha256(pdf):

            raise ValueError(
                "STALE KNOWLEDGE CACHE"
            )

        results = search(
            data,
            args.course,
            args.query
        )

        print(json.dumps(
            results,
            ensure_ascii=False,
            indent=2
        ))

        if not results:
            print("NO APPROVED TEXTBOOK MATCH")

        return 0

    except Exception as exc:

        print("RETRIEVAL ERROR:", exc)

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
