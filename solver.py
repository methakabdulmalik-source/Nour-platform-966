"""Offline study guide for a manually selected topic, not an exam answer service."""
import argparse
import json

STAGE = 'A.3'


def validate_course_data(data, course):
    if data.get('course_id') != course:
        raise ValueError('COURSE MISMATCH')
    pages = data['pages']
    if not isinstance(pages, list):
        raise ValueError('INVALID PAGES')
    numbers = [p['page'] for p in pages]
    if any(type(n) is not int or n < 1 for n in numbers) or len(set(numbers)) != len(numbers):
        raise ValueError('INVALID PAGE NUMBERS')
    return {p['page']: p['text'] for p in pages
            if p.get('classification') == 'textbook'
            and p.get('classification_verified') is True
            and p.get('needs_review') is False
            and isinstance(p.get('text'), str) and p['text'].strip()}


def build_study_guide(data, course, topic, *, retriever=None):
    """Only exact source excerpts; topic is manually entered after reviewing OCR."""
    if not isinstance(topic, str) or not 0 < len(topic.strip()) <= 200:
        raise ValueError('INVALID STUDY TOPIC')
    approved = validate_course_data(data, course)
    output = {'course': course, 'topic': topic.strip(), 'status': 'NO_APPROVED_SOURCE',
              'excerpts': [], 'study_prompts': []}
    if not approved:
        return output
    if retriever is None:
        from retrieval import study_material
        retriever = study_material
    rows = retriever(data, course, topic.strip())
    if not isinstance(rows, list) or len(rows) > 3:
        raise ValueError('INVALID RETRIEVAL OUTPUT')
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'page', 'text'}:
            raise ValueError('INVALID EXCERPT')
        number, text = row['page'], row['text']
        if (type(number) is not int or number in seen or number not in approved
                or not isinstance(text, str) or not text.strip()
                or text != approved[number][:1800]):
            raise ValueError('UNSUPPORTED EXCERPT')
        seen.add(number)
        output['excerpts'].append({'page': number, 'text': text})
    output['status'] = 'REVIEW_READY' if rows else 'NO_MATCH'
    if rows:
        output['study_prompts'] = [
            'لخص الفكرة بأسلوبك / Summarize in your own words.',
            'اذكر الدليل ورقم الصفحة / Identify evidence and page number.',
            'اكتب سؤالًا تدريبيًا لنفسك / Write a practice question.'
        ]
    return output


def load_course(course):
    from config import CACHE_DIR, get_course_pdf, calculate_sha256
    pdf = get_course_pdf(course)  # validates course ID before constructing cache path
    data = json.loads((CACHE_DIR / f'{course}_knowledge.json').read_text(encoding='utf-8'))
    if data.get('sha256') != calculate_sha256(pdf):
        raise ValueError('STALE KNOWLEDGE CACHE')
    validate_course_data(data, course)
    if data.get('total_pages') != len(data['pages']):
        raise ValueError('PAGE COUNT MISMATCH')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', default='SLM183')
    parser.add_argument('--study-topic', required=True)
    args = parser.parse_args()
    try:
        result = build_study_guide(load_course(args.course), args.course, args.study_topic)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print('STUDY GUIDE ERROR:', type(exc).__name__)
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
