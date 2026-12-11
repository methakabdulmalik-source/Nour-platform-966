#!/usr/bin/env bash
# Nour-platform-966 V5.1 | A.3 integrated installer
# Run from the repository root. Default: write files only; --push: commit and push.
set -euo pipefail
mode="${1:-}"
if [[ "$mode" != "" && "$mode" != "--push" ]]; then echo "Usage: bash $0 [--push]"; exit 2; fi
cd "$(git rev-parse --show-toplevel)"
remote="$(git remote get-url origin)"
case "$remote" in
  https://github.com/methakabdulmalik-source/Nour-platform-966|https://github.com/methakabdulmalik-source/Nour-platform-966.git|git@github.com:methakabdulmalik-source/Nour-platform-966.git|ssh://git@github.com/methakabdulmalik-source/Nour-platform-966.git) ;;
  *) echo "STOP: wrong repository"; exit 1;;
esac
[[ "$(git branch --show-current)" == main ]] || { echo "STOP: expected main branch"; exit 1; }
git diff --quiet && git diff --cached --quiet || { echo "STOP: save existing tracked changes first"; exit 1; }
for f in config.py knowledge.py retrieval.py; do
  [[ -f "$f" ]] || { echo "STOP: missing $f"; exit 1; }
done
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/.github/workflows"
cat > "$tmp/vision.py" <<'NOUR_END_FILE_0_A3'
"""Local OCR for authorized study material. No automatic answering or sending."""
import argparse
import csv
import io
import json
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from PIL import Image, ImageOps

STAGE = 'A.3'
MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 20_000_000
LANGUAGES = {'ar': 'ara', 'en': 'eng', 'mixed': 'eng+ara'}

@dataclass(frozen=True)
class OCRResult:
    text: str
    mean_word_confidence: float | None
    word_count: int
    needs_review: bool = True


def parse_tsv(raw: str) -> OCRResult:
    reader = csv.DictReader(io.StringIO(raw), delimiter='\t')
    required = {'level', 'block_num', 'par_num', 'line_num', 'conf', 'text'}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError('INVALID OCR OUTPUT')
    lines, confidence = {}, []
    for row in reader:
        if row['level'] != '5' or not row['text'] or not row['text'].strip():
            continue
        score = float(row['conf'])
        if not 0 <= score <= 100:
            continue
        key = (row['block_num'], row['par_num'], row['line_num'])
        lines.setdefault(key, []).append(row['text'].strip())
        confidence.append(score)
    text = '\n'.join(' '.join(words) for words in lines.values())
    return OCRResult(text, round(sum(confidence)/len(confidence), 2) if confidence else None,
                     len(confidence))


def transcribe(path, language='mixed') -> OCRResult:
    if language not in LANGUAGES:
        raise ValueError('UNSUPPORTED LANGUAGE')
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError('INVALID IMAGE SIZE OR PATH')
    # Decode only still images, never arbitrary document formats.
    with Image.open(path) as source:
        if source.format not in {'PNG', 'JPEG', 'WEBP'}:
            raise ValueError('UNSUPPORTED IMAGE FORMAT')
        if source.width * source.height > MAX_PIXELS or getattr(source, 'n_frames', 1) != 1:
            raise ValueError('IMAGE LIMIT EXCEEDED')
        image = ImageOps.exif_transpose(source).convert('RGBA')
        white = Image.new('RGBA', image.size, 'white')
        white.alpha_composite(image)
        image = ImageOps.autocontrast(ImageOps.grayscale(white.convert('RGB')))
    with tempfile.TemporaryDirectory(prefix='nour-ocr-') as directory:
        clean = Path(directory) / 'scan.png'
        image.save(clean)
        for segmentation in (('11', '6') if language == 'mixed' else ('6', '11')):
            result = subprocess.run(
                ['tesseract', str(clean), 'stdout', '-l', LANGUAGES[language],
                 '--psm', segmentation, 'tsv'], capture_output=True, text=True,
                encoding='utf-8', timeout=45, check=False)
            if result.returncode != 0:
                raise RuntimeError('LOCAL OCR FAILED; check Tesseract and language packs')
            if len(result.stdout) > 2_000_000:
                raise ValueError('OCR OUTPUT TOO LARGE')
            parsed = parse_tsv(result.stdout)
            if parsed.text:
                return parsed
        return parsed



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image')
    parser.add_argument('--language', choices=LANGUAGES, default='mixed')
    args = parser.parse_args()
    try:
        print(json.dumps(asdict(transcribe(args.image, args.language)), ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, Image.DecompressionBombError) as exc:
        print('OCR ERROR:', type(exc).__name__)
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
NOUR_END_FILE_0_A3
cat > "$tmp/solver.py" <<'NOUR_END_FILE_1_A3'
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
NOUR_END_FILE_1_A3
cat > "$tmp/test_system.py" <<'NOUR_END_FILE_2_A3'
"""Central regression suite. Extend tests here rather than rewriting CI."""
import argparse
import statistics
import tempfile
import time
import unittest
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import vision
import solver


def page(n, text, verified=True, category='textbook'):
    return {'page': n, 'text': text, 'classification': category,
            'classification_verified': verified, 'needs_review': not verified}


def demo():
    return {'course_id': 'DEMO', 'pages': [
        page(1, 'التخطيط يساعد على تنظيم الأفكار قبل الكتابة.'),
        page(2, 'Photosynthesis is a process used by plants.'),
        page(3, 'التبخر تحول الماء إلى بخار.'),
        page(4, 'Gravity attracts objects toward Earth.'),
        page(5, 'التخطيط Photosynthesis', False),
        page(6, 'Gravity', True, 'previous_exams'),
    ]}


def never(*args):
    raise AssertionError('Unexpected call')


class VisionTests(unittest.TestCase):
    def image_text(self, text, language):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'sample.png'
            im = Image.new('RGB', (1300, 240), 'white')
            font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 78)
            ImageDraw.Draw(im).text((650, 120), text, font=font, fill='black', anchor='mm')
            im.save(p)
            return vision.transcribe(p, language)

    def test_english(self):
        r = self.image_text('Writing skills', 'en')
        self.assertIn('writing skills', r.text.lower())
        self.assertTrue(r.needs_review)
        self.assertGreater(r.word_count, 0)

    def test_arabic(self):
        r = self.image_text('الكتابة', 'ar')
        self.assertIn('الكتابة', r.text)
        self.assertTrue(r.needs_review)

    def test_mixed(self):
        r = self.image_text('Writing 123', 'mixed')
        self.assertIn('writing', r.text.lower())
        self.assertIn('123', r.text)

    def test_bilingual_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'bilingual.png'
            im = Image.new('RGB', (1300, 400), 'white')
            font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 78)
            draw = ImageDraw.Draw(im)
            draw.text((650, 100), 'Writing skills', font=font, fill='black', anchor='mm')
            draw.text((650, 280), 'الكتابة', font=font, fill='black', anchor='mm')
            im.save(p)
            r = vision.transcribe(p, 'mixed')
            self.assertIn('writing skills', r.text.lower())
            self.assertIn('الكتابة', r.text)
            self.assertTrue(r.needs_review)

    def test_blank(self):
        r = self.image_text('', 'en')
        self.assertEqual(r.text, '')
        self.assertIsNone(r.mean_word_confidence)
        self.assertTrue(r.needs_review)

    def test_invalid_file(self):
        with self.assertRaises(ValueError):
            vision.transcribe('/nonexistent/nour.png')

    def test_unsupported_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'test.gif'
            Image.new('RGB', (20, 20)).save(p)
            with self.assertRaises(ValueError):
                vision.transcribe(p)

    def test_invalid_language(self):
        with self.assertRaises(ValueError):
            vision.transcribe('any', 'xx')

    def test_invalid_tsv(self):
        with self.assertRaises(ValueError):
            vision.parse_tsv('bad\n')


class StudyTests(unittest.TestCase):
    def test_exact_excerpt(self):
        data = demo()
        r = solver.build_study_guide(data, 'DEMO', 'Writing', retriever=lambda *a: [
            {'page': 1, 'text': data['pages'][0]['text']}])
        self.assertEqual(r['status'], 'REVIEW_READY')
        self.assertEqual(r['excerpts'][0]['text'], data['pages'][0]['text'])

    def test_block_unapproved(self):
        data = {'course_id': 'DEMO', 'pages': [page(1, 'Writing', False)]}
        self.assertEqual(solver.build_study_guide(data, 'DEMO', 'Writing', retriever=never)['status'],
                         'NO_APPROVED_SOURCE')

    def test_no_match(self):
        self.assertEqual(solver.build_study_guide(demo(), 'DEMO', 'Writing', retriever=lambda *a: [])['status'], 'NO_MATCH')

    def test_cross_course(self):
        with self.assertRaises(ValueError):
            solver.build_study_guide(demo(), 'OTHER', 'Writing', retriever=never)

    def test_invented_text(self):
        with self.assertRaises(ValueError):
            solver.build_study_guide(demo(), 'DEMO', 'Writing', retriever=lambda *a: [{'page': 1, 'text': 'invented'}])

    def test_forbidden_categories(self):
        data = demo()
        for n in (5, 6, 99):
            with self.subTest(page=n), self.assertRaises(ValueError):
                solver.build_study_guide(data, 'DEMO', 'Writing', retriever=lambda *a: [{'page': n, 'text': 'Gravity'}])

    def test_duplicate_page(self):
        data = demo()
        data['pages'].append(data['pages'][0])
        with self.assertRaises(ValueError):
            solver.build_study_guide(data, 'DEMO', 'Writing', retriever=never)

    def test_empty_topic(self):
        with self.assertRaises(ValueError):
            solver.build_study_guide(demo(), 'DEMO', ' ', retriever=never)


class RepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import config
        import knowledge
        cls.config = config
        config.validate_config()
        config.initialize_runtime()
        courses = sorted(p.name for p in config.COURSES_DIR.iterdir() if p.is_dir())
        if not courses:
            raise RuntimeError('No courses')
        cls.sources = {}
        for course in courses:
            config.check_course(course)
            cls.sources[course] = knowledge.extract_course(course)

    def test_pdf_integrity_and_classification(self):
        from collections import Counter
        for course, data in self.sources.items():
            with self.subTest(course=course):
                self.assertEqual(data['sha256'], self.config.calculate_sha256(self.config.get_course_pdf(course)))
                self.assertEqual(data['course_id'], course)
                self.assertEqual([p['page'] for p in data['pages']], list(range(1, data['total_pages']+1)))
                self.assertEqual(dict(Counter(p['classification'] for p in data['pages'])), data['classification_summary'])
                # Exact known regression fixture, only for the original PDF bytes.
                if course == 'SLM183' and data['sha256'] == '2bbe4fec1044d6ece38c2ddaadb1a8911f78f33d2bdaf2816d77ff828dc73348'.lower():
                    self.assertEqual([p['classification'] for p in data['pages']], ['previous_exams']*27+['references','textbook'])

    def test_unapproved_sources(self):
        import retrieval
        for course, data in self.sources.items():
            self.assertTrue(all(p['classification_verified'] is False for p in data['pages']))
            self.assertFalse(retrieval.search(data, course, 'الكتابة'))
            self.assertFalse(retrieval.study_material(data, course, 'الكتابة', never))
            self.assertEqual(solver.build_study_guide(data, course, 'الكتابة', retriever=never)['status'], 'NO_APPROVED_SOURCE')
            self.assertEqual(solver.load_course(course)['sha256'], data['sha256'])

    def test_retrieval_regression(self):
        import retrieval
        retrieval.self_test()
        self.assertEqual(retrieval.MODEL, 'qwen2.5:1.5b')
        self.assertTrue(callable(retrieval.local_select))


class RealModelTests(unittest.TestCase):
    def test_bilingual_study(self):
        import retrieval
        data = demo()
        cases = [('التَّخطيط', 1), ('PHOTOSYNTHESIS', 2), ('التبخر', 3),
                 ('Gravity', 4), ('التخطيط', 1), ('Gravity', 4)]
        times = []
        for topic, expected in cases:
            with self.subTest(topic=topic):
                start = time.perf_counter()
                r = solver.build_study_guide(data, 'DEMO', topic)
                times.append(time.perf_counter()-start)
                self.assertEqual(r['excerpts'], [{'page': expected, 'text': data['pages'][expected-1]['text']}])
        self.assertFalse(retrieval.study_material(data, 'DEMO', 'astronomy', never))
        self.assertFalse(retrieval.study_material(data, 'DEMO', 'المغناطيسية', never))
        print(f'REAL MODEL LATENCY: min={min(times):.3f}s avg={statistics.mean(times):.3f}s max={max(times):.3f}s')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--unit-only', action='store_true')
    group.add_argument('--real-model', action='store_true')
    args = parser.parse_args()
    classes = [RealModelTests] if args.real_model else [VisionTests, StudyTests]
    if not args.unit_only and not args.real_model:
        classes.append(RepositoryTests)
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in classes)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print('CENTRAL TESTS:', 'PASS' if result.wasSuccessful() else 'FAIL')
    print('SCIENTIFIC REVIEW: PENDING; PRODUCTION: NOT APPROVED')
    return 0 if result.wasSuccessful() else 1

if __name__ == '__main__':
    raise SystemExit(main())
NOUR_END_FILE_2_A3
cat > "$tmp/requirements.txt" <<'NOUR_END_FILE_3_A3'
pypdf>=5.0,<7.0
PyMuPDF==1.26.7
Pillow>=11.3,<13
NOUR_END_FILE_3_A3
cat > "$tmp/.github/workflows/ci.yml" <<'NOUR_END_FILE_4_A3'
name: Nour Platform - Central Validation

on:
  push:
    branches: [main]
    paths:
      - '**.py'
      - 'requirements.txt'
      - 'courses/**'
      - '.github/workflows/ci.yml'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: nour-validation-${{ github.ref }}
  cancel-in-progress: true

jobs:
  validate:
    runs-on: ubuntu-latest
    timeout-minutes: 25
    steps:
      - name: Checkout repository
        uses: actions/checkout@v6
        with:
          persist-credentials: false
      - name: Setup Python
        uses: actions/setup-python@v6
        with:
          python-version: '3.11'
      - name: Install dependencies
        run: |
          python -m pip install -r requirements.txt
          python -m pip check
          sudo apt-get update -qq
          sudo apt-get install -y tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng fonts-dejavu-core
          tesseract --list-langs
      - name: Check Python syntax
        run: python -m compileall -q -x '(/\.git/|/courses/)' .
      - name: Central regression and OCR tests
        run: python test_system.py
      - name: Start local model
        run: |
          docker run -d --name nour-ollama -e OLLAMA_NO_CLOUD=1 \
            -p 127.0.0.1:11434:11434 ollama/ollama:latest
          for i in $(seq 1 60); do
            if curl -fsS http://127.0.0.1:11434/api/tags; then exit 0; fi
            sleep 2
          done
          exit 1
      - name: Download model and record version
        run: |
          docker exec nour-ollama ollama pull qwen2.5:1.5b
          docker exec nour-ollama ollama list
          docker image inspect ollama/ollama:latest --format '{{json .RepoDigests}}'
      - name: Real local model regression tests
        run: |
          python retrieval.py --local-smoke-test
          python test_system.py --real-model
      - name: Cleanup local engine
        if: always()
        run: |
          if docker container inspect nour-ollama >/dev/null 2>&1; then
            docker rm -f nour-ollama
          fi
NOUR_END_FILE_4_A3

files=(vision.py solver.py test_system.py requirements.txt .github/workflows/ci.yml)
# Refuse to overwrite unexpected changes; allow the known A.2 versions or identical A.3 files.
for f in "${files[@]}"; do
  if [[ -L "$f" ]]; then echo "STOP: symbolic link $f"; exit 1; fi
  if [[ -e "$f" ]]; then
    cmp -s "$f" "$tmp/$f" && continue
    case "$f" in
      requirements.txt) expected=3c7b7d6adcbb2f399bd8687c371458e68faef87e;;
      .github/workflows/ci.yml) expected=10e350a38e2098bae37b5de5a3cc2d2f505ed1e6;;
      *) echo "STOP: unexpected existing file $f"; exit 1;;
    esac
    [[ "$(git hash-object "$f")" == "$expected" ]] || { echo "STOP: unexpected version of $f"; exit 1; }
  fi
done
[[ ! -L .github && ! -L .github/workflows ]] || { echo "STOP: unexpected workflow path"; exit 1; }
mkdir -p .github/workflows
for f in "${files[@]}"; do
  cp "$tmp/$f" "$f"
  cmp -s "$f" "$tmp/$f"
  echo "READY: $f"
done
if [[ "$mode" == "--push" ]]; then
  git add -- "${files[@]}"
  if ! git diff --cached --quiet; then
    git commit -m "A.3 - Integrated educational vision and central validation"
  fi
  git push origin main
  echo "PUSH COMPLETE: check GitHub Actions for the automatic validation result."
else
  echo "LOCAL FILES READY: no commit or push performed."
fi
