"""A.4 bounded, authorized, in-process study request dispatcher.

Only a trusted adapter may call submit with an authenticated principal.
No transport, public endpoint, live-exam answer mode, or persistent queue.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import re
from threading import RLock
from types import MappingProxyType
from copy import deepcopy
import solver
import verifier

STAGE = 'A.4'
MODES = frozenset({'review', 'practice'})


class RequestRejected(ValueError):
    """Safe rejection code for trusted callers."""


def valid_principal(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_:@.+-]{1,128}', value) is not None


@dataclass(frozen=True)
class StudyRequest:
    request_id: str
    course: str
    topic: str
    mode: str = 'review'


class Dispatcher:
    def __init__(self, permissions, *, max_workers=2, max_pending=16,
                 loader=None, builder=None):
        if (type(max_workers) is not int or type(max_pending) is not int
                or not 1 <= max_workers <= max_pending <= 128):
            raise ValueError('INVALID CAPACITY')
        if not isinstance(permissions, dict):
            raise ValueError('INVALID PERMISSIONS')
        allowed = {}
        for principal, courses in permissions.items():
            if not valid_principal(principal) or not isinstance(courses, (list, tuple, set, frozenset)):
                raise ValueError('INVALID PERMISSIONS')
            if not all(verifier.valid_course(c) for c in courses):
                raise ValueError('INVALID COURSE PERMISSION')
            allowed[principal] = frozenset(courses)
        self._allowed = MappingProxyType(allowed)
        self._loader = loader if loader is not None else solver.load_course
        self._builder = builder if builder is not None else solver.build_study_guide
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix='nour-study')
        self._max_pending = max_pending
        self._lock = RLock()
        self._active = set()
        self._ids = set()
        self._closed = False

    def submit(self, principal, request):
        """Return a Future to the trusted caller; never send or share it publicly."""
        if not valid_principal(principal) or principal not in self._allowed:
            raise RequestRejected('UNAUTHORIZED')
        if not isinstance(request, StudyRequest) or not valid_principal(request.request_id):
            raise RequestRejected('INVALID REQUEST')
        if not verifier.valid_course(request.course) or request.course not in self._allowed[principal]:
            raise RequestRejected('COURSE NOT ALLOWED')
        if not isinstance(request.mode, str) or request.mode not in MODES:
            raise RequestRejected('MODE NOT ALLOWED')
        if not verifier.valid_topic(request.topic):
            raise RequestRejected('INVALID TOPIC')
        key = (principal, request.request_id)
        with self._lock:
            if self._closed:
                raise RequestRejected('DISPATCHER CLOSED')
            if key in self._ids:
                raise RequestRejected('DUPLICATE ACTIVE REQUEST')
            if principal in self._active:
                raise RequestRejected('STUDENT BUSY')
            if len(self._active) >= self._max_pending:
                raise RequestRejected('QUEUE FULL')
            self._active.add(principal)
            self._ids.add(key)
            try:
                future = self._executor.submit(self._run, principal, key, request)
            except BaseException:
                self._active.discard(principal)
                self._ids.discard(key)
                raise
            future.add_done_callback(lambda f: self._release(principal, key) if f.cancelled() else None)
            return future

    def _release(self, principal, key):
        with self._lock:
            self._active.discard(principal)
            self._ids.discard(key)

    def _run(self, principal, key, request):
        try:
            return self._process(request)
        finally:
            self._release(principal, key)

    def _process(self, request):
        result = {'request_id': request.request_id, 'course': request.course,
                  'mode': request.mode, 'status': 'ERROR', 'guide': None}
        try:
            data = deepcopy(self._loader(request.course))
            verifier.approved_pages(data, request.course)
            guide = self._builder(deepcopy(data), request.course, request.topic)
            verified = verifier.verify_guide(data, request.course, request.topic, guide)
            result.update(status=verified['status'], guide=verified)
        except Exception:
            # Do not disclose paths, source contents, student information or model errors.
            pass
        return result

    def close(self, *, cancel_pending=False):
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=True, cancel_futures=cancel_pending)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
