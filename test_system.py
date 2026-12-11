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
