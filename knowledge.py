
def classify_page(text):
    normalized = normalize_text(text)

    if not normalized:
        return "unknown"

    header = normalized[:250]

    compact_header = re.sub(r"\s+", "", header)

    if any(
        re.sub(r"\s+", "", word) in compact_header
        for word in (
            "المرجع الأساسي للمقرر",
            "المراجع الأساسية",
            "المراجع والمصادر",
        )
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

    if any(word in header for word in (
        "مقدمة عامة",
        "الفصل الأول",
        "الوحدة الأولى",
        "أهداف المقرر",
    )):
        return "textbook"

    return "unknown"
