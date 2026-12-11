"""A.5 offline WhatsApp Cloud API protocol adapter.

Synthetic payloads only. No HTTP listener, network sender, QR login or live AI
messaging. Meta eligibility and pricing must be approved before a live adapter.
"""
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import time
from dispatcher import StudyRequest
import verifier

STAGE = 'A.5'
LIVE_SEND_ENABLED = False
MAX_BODY = 262144
MAX_EVENTS = 32
WINDOW = 86400
HELP_TEXT = 'Nour platform: contact your course administrator for authorized study access.'


def phone(value):
    return isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{6,14}', value) is not None


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9]{1,32}', value) is not None


def secret(value):
    return isinstance(value, str) and 16 <= len(value) <= 512 and value.isascii()


def signature_valid(body, signature, app_secret):
    if (not isinstance(body, bytes) or not 0 < len(body) <= MAX_BODY
            or not secret(app_secret) or not isinstance(signature, str)
            or re.fullmatch(r'sha256=[0-9a-f]{64}', signature) is None):
        return False
    expected = 'sha256=' + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_challenge(query, verify_token):
    if not isinstance(query, dict) or not secret(verify_token):
        return None
    token, challenge = query.get('hub.verify_token'), query.get('hub.challenge')
    if (query.get('hub.mode') != 'subscribe' or not isinstance(token, str)
            or not token.isascii() or not isinstance(challenge, str)
            or re.fullmatch(r'[0-9]{1,128}', challenge) is None):
        return None
    return challenge if hmac.compare_digest(token, verify_token) else None


@dataclass(frozen=True)
class Inbound:
    sender: str
    message_id: str
    timestamp: int
    text: str


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('DUPLICATE JSON KEY')
        result[key] = value
    return result


def parse_events(body, signature, app_secret, waba_id, phone_id, *, now=None):
    if not identifier(waba_id) or not identifier(phone_id):
        raise ValueError('INVALID ACCOUNT CONFIG')
    if not signature_valid(body, signature, app_secret):
        raise ValueError('INVALID SIGNATURE')
    now = time.time() if now is None else now
    try:
        root = json.loads(body.decode('utf-8'), object_pairs_hook=_unique)
        if root['object'] != 'whatsapp_business_account' or not isinstance(root['entry'], list):
            raise ValueError('INVALID EVENT')
        events, count = [], 0
        for entry in root['entry']:
            if entry['id'] != waba_id:
                raise ValueError('ACCOUNT MISMATCH')
            for change in entry['changes']:
                if change['field'] != 'messages':
                    continue
                value = change['value']
                if (value['messaging_product'] != 'whatsapp'
                        or value['metadata']['phone_number_id'] != phone_id):
                    raise ValueError('PHONE MISMATCH')
                messages = value.get('messages', [])
                if not isinstance(messages, list):
                    raise ValueError('INVALID MESSAGES')
                for message in messages:
                    count += 1
                    if count > MAX_EVENTS:
                        raise ValueError('EVENT LIMIT')
                    if (message.get('type') != 'text' or 'group_id' in message
                            or 'group_id' in value or 'group_id' in (message.get('context') or {})):
                        continue
                    sender, mid = message['from'], message['id']
                    stamp, content = message['timestamp'], message['text']['body']
                    if (not phone(sender) or not isinstance(mid, str)
                            or re.fullmatch(r'wamid\.[A-Za-z0-9_+/=.-]{1,240}', mid) is None
                            or not isinstance(stamp, str) or re.fullmatch(r'[0-9]{1,12}', stamp) is None
                            or not isinstance(content, str) or not 0 < len(content) <= 400):
                        raise ValueError('INVALID MESSAGE')
                    stamp = int(stamp)
                    if not 0 <= now - stamp < WINDOW:
                        continue
                    events.append(Inbound(sender, mid, stamp, content))
        return events
    except (KeyError, TypeError, AttributeError, UnicodeError, RecursionError) as exc:
        raise ValueError('INVALID EVENT') from exc


def preview_support_payload(event, *, now=None):
    """Fixed support reply preview, not a send operation or billing guarantee."""
    now = time.time() if now is None else now
    if (not isinstance(event, Inbound) or not phone(event.sender)
            or not 0 <= now - event.timestamp < WINDOW):
        raise ValueError('INVALID REPLY WINDOW')
    return {'messaging_product': 'whatsapp', 'recipient_type': 'individual',
            'to': event.sender, 'type': 'text', 'text': {'body': HELP_TEXT}}


class SandboxAdapter:
    """Local integration harness. Do not attach to a public webhook or real data."""
    def __init__(self, session, *, app_secret, waba_id, phone_id, clock=time.time):
        if not secret(app_secret) or not identifier(waba_id) or not identifier(phone_id):
            raise ValueError('INVALID SANDBOX CONFIG')
        self._session, self._secret = session, app_secret
        self._waba, self._phone, self._clock = waba_id, phone_id, clock

    def simulate(self, body, signature):
        events = parse_events(body, signature, self._secret, self._waba,
                              self._phone, now=self._clock())
        results = []
        for event in events:
            parts = event.text.strip().split(maxsplit=2)
            if len(parts) != 3 or parts[0] not in ('/review', '/practice'):
                results.append({'status': 'IGNORED', 'guide': None})
                continue
            mode, course, topic = parts[0][1:], parts[1], parts[2].strip()
            if not verifier.valid_course(course) or not verifier.valid_topic(topic):
                results.append({'status': 'REJECTED', 'guide': None})
                continue
            request_id = hashlib.sha256(event.message_id.encode()).hexdigest()
            result = self._session.process(event.sender, StudyRequest(request_id, course, topic, mode))
            results.append(result)
        return results


def send_message(*args, **kwargs):
    """Fail closed: no network, no charges and no live AI delivery."""
    raise RuntimeError('LIVE WHATSAPP SEND NOT APPROVED')
