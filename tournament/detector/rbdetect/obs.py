"""A small obs-websocket v5 client (the protocol OBS 28+ has built in): authentication, requests, and events.

Requests block until OBS answers. Events (CustomEvent carries the overlay's messages) arrive on a reader thread and
are passed to `on_event(event_type, event_data)`.
"""
import base64
import hashlib
import itertools
import json
import threading

import websocket  # websocket-client

OP_HELLO, OP_IDENTIFY, OP_IDENTIFIED, OP_EVENT, OP_REQUEST, OP_RESPONSE = 0, 1, 2, 5, 6, 7
EVENTS_GENERAL = 1  # the General category carries CustomEvent

RB_TAG = 'tournament'
SENDER = 'detector'


class ObsError(Exception):
    pass


def obs_auth(password, salt, challenge):
    """obs-websocket v5: base64(sha256(base64(sha256(password + salt)) + challenge))."""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode('utf-8')).digest()).decode('ascii')
    return base64.b64encode(hashlib.sha256((secret + challenge).encode('utf-8')).digest()).decode('ascii')


def tournament_message(msg_type, **fields):
    """The eventData of a BroadcastCustomEvent the overlay understands (see tournament/shared.js)."""
    return {'rb': RB_TAG, 'type': msg_type, 'from': SENDER, **fields}


def read_tournament_message(event_type, event_data):
    """The overlay's message inside an OBS event, or None. Our own broadcasts come back to us too; they're dropped."""
    if event_type != 'CustomEvent' or not isinstance(event_data, dict):
        return None
    if event_data.get('rb') != RB_TAG or not isinstance(event_data.get('type'), str):
        return None
    if event_data.get('from') == SENDER:
        return None
    return event_data


class ObsClient:
    def __init__(self, host, port, password, on_event=None):
        self.url = f'ws://{host}:{port}'
        self.password = password or ''
        self.on_event = on_event
        self.connected = False
        self._ws = None
        self._pending = {}
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._ids = itertools.count(1)

    def connect(self, timeout=5):
        try:
            ws = websocket.create_connection(self.url, timeout=timeout, subprotocols=['obswebsocket.json'])
        except (OSError, websocket.WebSocketException) as e:
            raise ObsError(f"can't reach OBS at {self.url} ({e}). Is OBS running, with Tools > WebSocket Server "
                           'Settings > "Enable WebSocket server" ticked?') from e
        try:
            hello = json.loads(ws.recv())
            if hello.get('op') != OP_HELLO:
                raise ObsError('OBS sent something unexpected when connecting')
            identify = {'rpcVersion': 1, 'eventSubscriptions': EVENTS_GENERAL}
            auth = hello['d'].get('authentication')
            if auth:
                if not self.password:
                    raise ObsError('OBS asks for a password, but obsPassword in tournament/config.js is empty')
                identify['authentication'] = obs_auth(self.password, auth['salt'], auth['challenge'])
            ws.send(json.dumps({'op': OP_IDENTIFY, 'd': identify}))
            try:
                raw = ws.recv()
            except websocket.WebSocketConnectionClosedException:
                raw = ''
            if not raw:
                raise ObsError('OBS refused the connection: check obsPassword in tournament/config.js')
            if json.loads(raw).get('op') != OP_IDENTIFIED:
                raise ObsError('OBS did not accept the connection')
        except Exception:
            ws.close()
            raise
        ws.settimeout(None)
        self._ws = ws
        self.connected = True
        threading.Thread(target=self._read, name='obs-reader', daemon=True).start()

    def _read(self):
        ws = self._ws
        while True:
            try:
                raw = ws.recv()
            except Exception:
                break
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            op, d = msg.get('op'), msg.get('d') or {}
            if op == OP_RESPONSE:
                with self._lock:
                    slot = self._pending.pop(d.get('requestId'), None)
                if slot:
                    slot[1] = d
                    slot[0].set()
            elif op == OP_EVENT and self.on_event:
                try:
                    self.on_event(d.get('eventType'), d.get('eventData') or {})
                except Exception as e:  # a bad handler mustn't kill the connection
                    print(f'[detector] event handler failed: {e!r}')
        self.connected = False
        with self._lock:
            pending, self._pending = self._pending, {}
        for slot in pending.values():
            slot[0].set()

    def request(self, request_type, data=None, timeout=10):
        if not self.connected:
            raise ObsError('not connected to OBS')
        rid = f'{SENDER}-{next(self._ids)}'
        slot = [threading.Event(), None]
        with self._lock:
            self._pending[rid] = slot
        payload = {'op': OP_REQUEST, 'd': {'requestType': request_type, 'requestId': rid, 'requestData': data or {}}}
        try:
            with self._send_lock:
                self._ws.send(json.dumps(payload))
        except Exception as e:
            with self._lock:
                self._pending.pop(rid, None)
            self.connected = False
            raise ObsError(f'lost the connection to OBS ({e})') from e
        if not slot[0].wait(timeout):
            with self._lock:
                self._pending.pop(rid, None)
            raise ObsError(f'OBS took more than {timeout}s to answer {request_type}')
        d = slot[1]
        if d is None:
            raise ObsError('lost the connection to OBS')
        status = d.get('requestStatus') or {}
        if not status.get('result'):
            raise ObsError(f"{request_type} failed: {status.get('comment') or 'code ' + str(status.get('code'))}")
        return d.get('responseData') or {}

    def broadcast(self, event_data):
        return self.request('BroadcastCustomEvent', {'eventData': event_data})

    def close(self):
        self.connected = False
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
