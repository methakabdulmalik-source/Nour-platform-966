"""A.4 independent validation of source-grounded study guides."""
import re

STAGE = 'A.4'
PROMPTS = (
    'لخص الفكرة بأسلوبك / Summarize in your own words.',
    'اذكر الدليل ورقم الصفحة / Identify evidence and page number.',
    'اكتب سؤالًا تدريبيًا لنفسك / Write a practice question.',
)


def valid_course(course):
    return isinstance(course, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', course) is not None


def valid_topic(topic):
    return isinstance(topic, str) and 0 < len(topic.strip()) <= 200 and len(topic) <= 200


def approved_pages(data, course):
    if not valid_course(course) or not isinstance(data, dict) or data.get('course_id') != course:
        raise ValueError('COURSE MISMATCH')
    pages = data.get('pages')
    if not isinstance(pages, list) or not pages:
        raise ValueError('INVALID SOURCE PAGES')
    if 'total_pages' in data and (type(data['total_pages']) is not int or data['total_pages'] != len(pages)):
        raise ValueError('PAGE COUNT MISMATCH')
    seen, approved = set(), {}
    for p in pages:
        if not isinstance(p, dict):
            raise ValueError('INVALID SOURCE PAGE')
        n = p.get('page')
        if type(n) is not int or n < 1 or n in seen:
            raise ValueError('INVALID SOURCE NUMBER')
        seen.add(n)
        if (p.get('classification') == 'textbook'
                and p.get('classification_verified') is True
                and p.get('needs_review') is False
                and isinstance(p.get('text'), str) and p['text'].strip()):
            approved[n] = p['text']
    if 'total_pages' in data and seen != set(range(1, len(pages) + 1)):
        raise ValueError('INVALID SOURCE PAGE ORDER')
    return approved


def verify_guide(data, course, topic, guide):
    """Return a new validated result, or raise; no generated answers allowed."""
    if not valid_topic(topic):
        raise ValueError('INVALID TOPIC')
    approved = approved_pages(data, course)
    if not isinstance(guide, dict) or set(guide) != {'course', 'topic', 'status', 'excerpts', 'study_prompts'}:
        raise ValueError('INVALID GUIDE SCHEMA')
    if guide['course'] != course or guide['topic'] != topic.strip():
        raise ValueError('GUIDE REQUEST MISMATCH')
    rows, prompts = guide['excerpts'], guide['study_prompts']
    if not isinstance(rows, list) or len(rows) > 3 or not isinstance(prompts, list):
        raise ValueError('INVALID GUIDE CONTENT')
    expected = 'REVIEW_READY' if rows else ('NO_MATCH' if approved else 'NO_APPROVED_SOURCE')
    if guide['status'] != expected or prompts != (list(PROMPTS) if rows else []):
        raise ValueError('INVALID GUIDE STATUS OR PROMPTS')
    seen, clean = set(), []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'page', 'text'}:
            raise ValueError('INVALID EXCERPT SCHEMA')
        n, text = row['page'], row['text']
        if (type(n) is not int or n in seen or n not in approved
                or not isinstance(text, str) or not text.strip()
                or text != approved[n][:1800]):
            raise ValueError('UNSUPPORTED EXCERPT')
        seen.add(n)
        clean.append({'page': n, 'text': text})
    return {'course': course, 'topic': topic.strip(), 'status': expected,
            'excerpts': clean, 'study_prompts': list(PROMPTS) if clean else []}
