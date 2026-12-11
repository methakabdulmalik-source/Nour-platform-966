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
import verifier
import dispatcher
import session
import whatsapp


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


class VerificationTests(unittest.TestCase):
    def valid(self):
        data = demo()
        guide = solver.build_study_guide(data, 'DEMO', 'Gravity', retriever=lambda *a: [
            {'page': 4, 'text': data['pages'][3]['text']}])
        return data, guide

    def test_verified_copy(self):
        data, guide = self.valid()
        result = verifier.verify_guide(data, 'DEMO', 'Gravity', guide)
        self.assertEqual(result, guide)
        guide['excerpts'][0]['text'] = 'tampered'
        self.assertNotEqual(result, guide)

    def test_reject_fabrication(self):
        data, guide = self.valid()
        guide['excerpts'][0]['text'] += ' invented'
        with self.assertRaises(ValueError):
            verifier.verify_guide(data, 'DEMO', 'Gravity', guide)

    def test_reject_unapproved_and_exam_pages(self):
        data, guide = self.valid()
        for n in (5, 6, 99, True):
            with self.subTest(n=n), self.assertRaises(ValueError):
                guide['excerpts'] = [{'page': n, 'text': 'Gravity'}]
                verifier.verify_guide(data, 'DEMO', 'Gravity', guide)

    def test_reject_mismatch(self):
        data, guide = self.valid()
        for course, topic in [('OTHER', 'Gravity'), ('DEMO', 'Writing')]:
            with self.subTest(course=course, topic=topic), self.assertRaises(ValueError):
                verifier.verify_guide(data, course, topic, guide)

    def test_reject_extra_answer_and_prompts(self):
        data, guide = self.valid()
        for patch in ({'answer': 'invented'}, {'study_prompts': ['invented']}, {'status': 'NO_MATCH'}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                verifier.verify_guide(data, 'DEMO', 'Gravity', dict(guide, **patch))

    def test_reject_duplicate_excerpt(self):
        data, guide = self.valid()
        guide['excerpts'] *= 2
        with self.assertRaises(ValueError):
            verifier.verify_guide(data, 'DEMO', 'Gravity', guide)

    def test_reject_bad_page_count(self):
        data, guide = self.valid()
        data['total_pages'] = 99
        with self.assertRaises(ValueError):
            verifier.verify_guide(data, 'DEMO', 'Gravity', guide)

    def test_no_approved_sources(self):
        data = {'course_id': 'DEMO', 'pages': [page(1, 'Gravity', False)]}
        guide = solver.build_study_guide(data, 'DEMO', 'Gravity', retriever=never)
        self.assertEqual(verifier.verify_guide(data, 'DEMO', 'Gravity', guide)['status'], 'NO_APPROVED_SOURCE')


class DispatcherTests(unittest.TestCase):
    def load(self, course):
        return {'course_id': course, 'pages': [page(1, f'{course} Gravity')]}

    def build(self, data, course, topic):
        return solver.build_study_guide(data, course, topic, retriever=lambda *a: [
            {'page': 1, 'text': data['pages'][0]['text']}])

    def make(self, **kw):
        defaults = dict(loader=self.load, builder=self.build)
        defaults.update(kw)
        return dispatcher.Dispatcher({'alice': ['A'], 'bob': ['B'], 'carol': ['A']}, **defaults)

    def req(self, course='A', request_id='r1', mode='review', topic='Gravity'):
        return dispatcher.StudyRequest(request_id, course, topic, mode)

    def test_authorization(self):
        with self.make(loader=never) as d:
            for principal, request in [('stranger', self.req()), ('alice', self.req('B')),
                                       ('alice', self.req(mode='live_exam')), ('alice', self.req(topic=' ')),
                                       ('alice', self.req('../A')), ('alice', self.req(request_id=' '))]:
                with self.subTest(principal=principal, request=request), self.assertRaises(dispatcher.RequestRejected):
                    d.submit(principal, request)

    def test_parallel_course_isolation(self):
        from threading import Barrier
        gate = Barrier(2, timeout=5)
        def builder(data, course, topic):
            gate.wait()
            return self.build(data, course, topic)
        with self.make(builder=builder) as d:
            a = d.submit('alice', self.req())
            b = d.submit('bob', self.req('B', mode='practice'))
            ra, rb = a.result(6), b.result(6)
            self.assertEqual(ra['guide']['excerpts'][0]['text'], 'A Gravity')
            self.assertEqual(rb['guide']['excerpts'][0]['text'], 'B Gravity')
            self.assertEqual(rb['mode'], 'practice')

    def test_busy_duplicate_and_capacity(self):
        from threading import Event
        gate, started = Event(), Event()
        def builder(data, course, topic):
            started.set()
            if not gate.wait(5):
                raise TimeoutError()
            return self.build(data, course, topic)
        with self.make(builder=builder, max_workers=1, max_pending=2) as d:
            try:
                a = d.submit('alice', self.req())
                self.assertTrue(started.wait(3))
                with self.assertRaisesRegex(dispatcher.RequestRejected, 'DUPLICATE'):
                    d.submit('alice', self.req())
                with self.assertRaisesRegex(dispatcher.RequestRejected, 'BUSY'):
                    d.submit('alice', self.req(request_id='r2'))
                b = d.submit('bob', self.req('B'))
                with self.assertRaisesRegex(dispatcher.RequestRejected, 'QUEUE FULL'):
                    d.submit('carol', self.req())
                self.assertTrue(b.cancel())
                c = d.submit('carol', self.req())
            finally:
                gate.set()
            self.assertEqual(a.result(6)['status'], 'REVIEW_READY')
            self.assertEqual(c.result(6)['status'], 'REVIEW_READY')
            self.assertEqual(d.submit('alice', self.req(request_id='r3')).result(6)['status'], 'REVIEW_READY')

    def test_error_isolated_and_redacted(self):
        def loader(course):
            if course == 'A':
                raise RuntimeError('PRIVATE DATA')
            return self.load(course)
        with self.make(loader=loader) as d:
            a = d.submit('alice', self.req()).result(5)
            b = d.submit('bob', self.req('B')).result(5)
            self.assertEqual(a['status'], 'ERROR')
            self.assertIsNone(a['guide'])
            self.assertNotIn('PRIVATE DATA', str(a))
            self.assertEqual(b['status'], 'REVIEW_READY')
            self.assertEqual(d.submit('alice', self.req()).result(5)['status'], 'ERROR')

    def test_reject_builder_source_mutation(self):
        def builder(data, course, topic):
            data['pages'][0]['text'] = 'fabricated'
            return self.build(data, course, topic)
        with self.make(builder=builder) as d:
            self.assertEqual(d.submit('alice', self.req()).result(5)['status'], 'ERROR')

    def test_closed(self):
        d = self.make()
        d.close()
        with self.assertRaisesRegex(dispatcher.RequestRejected, 'CLOSED'):
            d.submit('alice', self.req())

    def test_default_solver_wiring(self):
        from unittest.mock import patch
        data = {'course_id': 'A', 'pages': [page(1, 'Gravity', False)]}
        with patch.object(solver, 'load_course', return_value=data) as loader:
            with dispatcher.Dispatcher({'alice': ['A']}) as d:
                self.assertEqual(d.submit('alice', self.req()).result(5)['status'], 'NO_APPROVED_SOURCE')
            loader.assert_called_once_with('A')

    def test_permissions_snapshot(self):
        rules = {'alice': ['A']}
        with dispatcher.Dispatcher(rules, loader=self.load, builder=self.build) as d:
            rules['alice'].append('B')
            with self.assertRaises(dispatcher.RequestRejected):
                d.submit('alice', self.req('B'))

    def test_bad_capacity(self):
        for kw in ({'max_workers': 0}, {'max_pending': 1}, {'max_workers': True}, {'max_pending': 129}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.make(**kw)


class RealDispatcherTests(unittest.TestCase):
    def test_local_model_through_dispatcher(self):
        with dispatcher.Dispatcher({'learner': ['DEMO']}, loader=lambda c: demo()) as d:
            req = dispatcher.StudyRequest('model-1', 'DEMO', 'Gravity', 'practice')
            result = d.submit('learner', req).result(130)
            self.assertEqual(result['status'], 'REVIEW_READY')
            self.assertEqual(result['guide']['excerpts'], [{'page': 4, 'text': demo()['pages'][3]['text']}])


class WhatsAppTests(unittest.TestCase):
    SECRET = 'synthetic-test-secret-12345'
    NOW = 1700000000
    USER = '967700000001'  # synthetic fixture, never sent to any service

    def event(self, **changes):
        message = {'from': self.USER, 'id': 'wamid.synthetic1', 'timestamp': str(self.NOW),
                   'type': 'text', 'text': {'body': '/review DEMO Gravity'}}
        message.update(changes)
        return {'object': 'whatsapp_business_account', 'entry': [{'id': '100', 'changes': [
            {'field': 'messages', 'value': {'messaging_product': 'whatsapp',
             'metadata': {'phone_number_id': '200'}, 'messages': [message]}}]}]}

    def signed(self, payload):
        import hashlib, hmac, json
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return body, 'sha256=' + hmac.new(self.SECRET.encode(), body, hashlib.sha256).hexdigest()

    def parse(self, payload):
        return whatsapp.parse_events(*self.signed(payload), self.SECRET, '100', '200', now=self.NOW)

    def adapter(self, active):
        return whatsapp.SandboxAdapter(active, app_secret=self.SECRET, waba_id='100',
                                      phone_id='200', clock=lambda: self.NOW)

    def build(self, data, course, topic):
        return solver.build_study_guide(data, course, topic, retriever=lambda *args: [
            {'page': 4, 'text': data['pages'][3]['text']}])

    def test_challenge(self):
        query = {'hub.mode': 'subscribe', 'hub.verify_token': self.SECRET, 'hub.challenge': '123'}
        self.assertEqual(whatsapp.verify_challenge(query, self.SECRET), '123')
        query['hub.verify_token'] = 'wrong'
        self.assertIsNone(whatsapp.verify_challenge(query, self.SECRET))

    def test_valid_signature(self):
        body, sig = self.signed(self.event())
        self.assertTrue(whatsapp.signature_valid(body, sig, self.SECRET))
        self.assertFalse(whatsapp.signature_valid(body + b' ', sig, self.SECRET))
        self.assertFalse(whatsapp.signature_valid(body, sig, 'another-test-secret'))
        with self.assertRaisesRegex(ValueError, 'SIGNATURE'):
            whatsapp.parse_events(body, 'sha256=' + '0'*64, self.SECRET, '100', '200')

    def test_valid_message(self):
        self.assertEqual(self.parse(self.event()), [whatsapp.Inbound(self.USER, 'wamid.synthetic1', self.NOW, '/review DEMO Gravity')])

    def test_wrong_account(self):
        event = self.event()
        event['entry'][0]['id'] = '999'
        with self.assertRaisesRegex(ValueError, 'ACCOUNT MISMATCH'):
            self.parse(event)

    def test_wrong_phone(self):
        event = self.event()
        event['entry'][0]['changes'][0]['value']['metadata']['phone_number_id'] = '999'
        with self.assertRaisesRegex(ValueError, 'PHONE MISMATCH'):
            self.parse(event)

    def test_stale_and_future(self):
        for stamp in (self.NOW - 86400, self.NOW + 1):
            self.assertEqual(self.parse(self.event(timestamp=str(stamp))), [])

    def test_groups_media_status(self):
        self.assertEqual(self.parse(self.event(group_id='g')), [])
        self.assertEqual(self.parse(self.event(type='image')), [])
        self.assertEqual(self.parse(self.event(context={'group_id': 'g'})), [])
        event = self.event()
        del event['entry'][0]['changes'][0]['value']['messages']
        self.assertEqual(self.parse(event), [])

    def test_bad_payloads(self):
        for body in (b'{', b'{"object":1,"object":2}', b'\xff', b'x'*(whatsapp.MAX_BODY+1)):
            with self.subTest(length=len(body)), self.assertRaises(ValueError):
                self.parse(body)
        with self.assertRaises(ValueError):
            self.parse(self.event(**{'from': 'bad'}))

    def test_event_limit(self):
        event = self.event()
        messages = event['entry'][0]['changes'][0]['value']['messages']
        messages *= whatsapp.MAX_EVENTS + 1
        with self.assertRaisesRegex(ValueError, 'EVENT LIMIT'):
            self.parse(event)

    def test_preview_and_no_send(self):
        event = self.parse(self.event())[0]
        payload = whatsapp.preview_support_payload(event, now=self.NOW)
        self.assertEqual(payload['to'], self.USER)
        self.assertEqual(payload['text']['body'], whatsapp.HELP_TEXT)
        self.assertFalse(whatsapp.LIVE_SEND_ENABLED)
        with self.assertRaises(RuntimeError):
            whatsapp.send_message(payload)
        with self.assertRaises(ValueError):
            whatsapp.preview_support_payload(event, now=self.NOW+86400)

    def test_end_to_end_simulation(self):
        with dispatcher.Dispatcher({self.USER: ['DEMO']}, loader=lambda c: demo(), builder=self.build) as d:
            s = session.Session(d)
            s.start()
            a = self.adapter(s)
            result = a.simulate(*self.signed(self.event()))[0]
            self.assertEqual(result['status'], 'REVIEW_READY')
            self.assertEqual(result['guide']['excerpts'][0]['page'], 4)
            self.assertEqual(a.simulate(*self.signed(self.event()))[0]['status'], 'DUPLICATE')
            s.close()

    def test_unauthorized_and_modes(self):
        with dispatcher.Dispatcher({}, loader=never) as d:
            s = session.Session(d)
            s.start()
            a = self.adapter(s)
            self.assertEqual(a.simulate(*self.signed(self.event()))[0]['status'], 'REJECTED')
            self.assertEqual(a.simulate(*self.signed(self.event(text={'body':'/live_exam DEMO Gravity'})))[0]['status'], 'IGNORED')
            s.close()

    def test_unapproved_course(self):
        data = {'course_id':'DEMO','pages':[page(1,'Gravity',False)]}
        with dispatcher.Dispatcher({self.USER:['DEMO']}, loader=lambda c:data) as d:
            s = session.Session(d)
            s.start()
            r = self.adapter(s).simulate(*self.signed(self.event()))[0]
            self.assertEqual(r['status'], 'NO_APPROVED_SOURCE')
            self.assertEqual(r['guide']['excerpts'], [])
            s.close()


class SessionTests(unittest.TestCase):
    def make(self):
        return dispatcher.Dispatcher({'alice':['DEMO']}, loader=lambda c:{'course_id':'DEMO','pages':[page(1,'Gravity',False)]})

    def request(self, n='r1'):
        return dispatcher.StudyRequest(n, 'DEMO', 'Gravity')

    def test_manual_lifecycle(self):
        with self.make() as d:
            s = session.Session(d)
            self.assertFalse(s.active)
            self.assertEqual(s.process('alice',self.request())['status'],'STOPPED')
            s.start()
            self.assertTrue(s.active)
            self.assertEqual(s.process('alice',self.request())['status'],'NO_APPROVED_SOURCE')
            s.stop()
            self.assertEqual(s.process('alice',self.request('r2'))['status'],'STOPPED')
            s.start()
            self.assertEqual(s.process('alice',self.request())['status'],'DUPLICATE')
            s.close()
            with self.assertRaises(RuntimeError): s.start()

    def test_replay_capacity_and_expiry(self):
        now = [100]
        with self.make() as d:
            s = session.Session(d, clock=lambda:now[0], replay_limit=1, replay_ttl=10)
            s.start()
            self.assertEqual(s.process('alice',self.request())['status'],'NO_APPROVED_SOURCE')
            self.assertEqual(s.process('alice',self.request('r2'))['status'],'REPLAY CAPACITY')
            now[0] += 10
            self.assertEqual(s.process('alice',self.request('r2'))['status'],'NO_APPROVED_SOURCE')
            s.close()

    def test_stop_during_work(self):
        from threading import Event
        from concurrent.futures import ThreadPoolExecutor
        gate, started = Event(), Event()
        def load(course):
            started.set()
            if not gate.wait(5): raise TimeoutError()
            return {'course_id':'DEMO','pages':[page(1,'Gravity',False)]}
        with dispatcher.Dispatcher({'alice':['DEMO']},loader=load) as d, ThreadPoolExecutor(1) as pool:
            s = session.Session(d)
            s.start()
            f = pool.submit(s.process,'alice',self.request())
            try:
                self.assertTrue(started.wait(3))
                s.stop()
                s.start()
            finally:
                gate.set()
            self.assertEqual(f.result(5),{'status':'STOPPED','guide':None})
            s.close()

    def test_invalid_limits(self):
        with self.make() as d:
            for kwargs in ({'replay_limit':0},{'replay_ttl':0},{'result_timeout':True}):
                with self.assertRaises(ValueError): session.Session(d,**kwargs)


class RealWhatsAppSandboxTests(WhatsAppTests):
    # The inherited cases run in the central suite only; this class is not
    # included directly in the real-model suite (see main).
    def test_local_model_through_signed_simulation(self):
        with dispatcher.Dispatcher({self.USER:['DEMO']}, loader=lambda c:demo()) as d:
            s = session.Session(d)
            s.start()
            r = self.adapter(s).simulate(*self.signed(self.event()))[0]
            self.assertEqual(r['status'],'REVIEW_READY')
            self.assertEqual(r['guide']['excerpts'],[{'page':4,'text':demo()['pages'][3]['text']}])
            s.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--unit-only', action='store_true')
    group.add_argument('--real-model', action='store_true')
    args = parser.parse_args()
    classes = [RealModelTests, RealDispatcherTests] if args.real_model else [VisionTests, StudyTests, VerificationTests, DispatcherTests, WhatsAppTests, SessionTests]
    if not args.unit_only and not args.real_model:
        classes.append(RepositoryTests)
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in classes)
    if args.real_model:
        suite.addTest(RealWhatsAppSandboxTests('test_local_model_through_signed_simulation'))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print('CENTRAL TESTS:', 'PASS' if result.wasSuccessful() else 'FAIL')
    print('SCIENTIFIC REVIEW: PENDING; PRODUCTION: NOT APPROVED')
    return 0 if result.wasSuccessful() else 1

if __name__ == '__main__':
    raise SystemExit(main())
