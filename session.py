"""A.5 local, manually controlled study sessions. No network or persistent PII."""
from concurrent.futures import TimeoutError
from hashlib import sha256
from threading import RLock
import time
import dispatcher

STAGE = 'A.5'


class Session:
    """Owns session state, not the dispatcher. Stop before closing dispatcher."""
    def __init__(self, engine, *, clock=time.time, replay_limit=4096,
                 replay_ttl=86400, result_timeout=130):
        if (type(replay_limit) is not int or not 1 <= replay_limit <= 100000
                or type(replay_ttl) is not int or not 1 <= replay_ttl <= 604800
                or type(result_timeout) is not int or not 1 <= result_timeout <= 300):
            raise ValueError('INVALID SESSION LIMITS')
        self._engine, self._clock = engine, clock
        self._limit, self._ttl, self._timeout = replay_limit, replay_ttl, result_timeout
        self._lock, self._seen = RLock(), {}
        self._running, self._closed, self._generation = False, False, 0
        self._futures = set()

    def start(self):
        with self._lock:
            if self._closed:
                raise RuntimeError('SESSION CLOSED')
            if not self._running:
                self._generation += 1
                self._running = True

    def stop(self):
        with self._lock:
            self._running = False
            self._generation += 1
            for f in tuple(self._futures):
                f.cancel()

    def close(self):
        with self._lock:
            self.stop()
            self._closed = True

    @property
    def active(self):
        with self._lock:
            return self._running

    def process(self, principal, request):
        if (not dispatcher.valid_principal(principal)
                or not isinstance(request, dispatcher.StudyRequest)
                or not dispatcher.valid_principal(request.request_id)):
            return {'status': 'REJECTED', 'guide': None}
        with self._lock:
            if not self._running:
                return {'status': 'STOPPED', 'guide': None}
            now = self._clock()
            self._seen = {k: t for k, t in self._seen.items() if now - t < self._ttl}
            key = sha256((principal + '\x00' + request.request_id).encode()).digest()
            if key in self._seen:
                return {'status': 'DUPLICATE', 'guide': None}
            if len(self._seen) >= self._limit:
                return {'status': 'REPLAY CAPACITY', 'guide': None}
            try:
                f = self._engine.submit(principal, request)
            except dispatcher.RequestRejected:
                return {'status': 'REJECTED', 'guide': None}
            except Exception:
                return {'status': 'ERROR', 'guide': None}
            self._seen[key] = now
            generation = self._generation
            self._futures.add(f)
        try:
            result = f.result(timeout=self._timeout)
        except TimeoutError:
            f.cancel()
            result = {'status': 'TIMEOUT', 'guide': None}
        except Exception:
            result = {'status': 'ERROR', 'guide': None}
        finally:
            with self._lock:
                self._futures.discard(f)
        with self._lock:
            if not self._running or generation != self._generation:
                return {'status': 'STOPPED', 'guide': None}
            return result
