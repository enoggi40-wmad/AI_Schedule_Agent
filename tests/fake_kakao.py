"""A made-up Kakao for tests, on this computer only: login page, token and user number. Nothing here talks to the real one.

/login?n=숫자 decides who logs in next; n=0 means the person presses cancel. mode: ok, down, badkey, slowcode, odd.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import sys
from urllib.parse import parse_qs, urlencode, urlsplit

STATE = {'n': 1001, 'mode': 'ok', 'codes': {}, 'tokens': {}, 'seen': []}
KEY, SECRET = 'fake-rest-api-key-0001', 'fake-client-secret-0001'


class Kakao(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def answer(self, status, body=None, location=None):
        self.send_response(status)
        if location:
            self.send_header('Location', location)
        data = json.dumps(body or {}).encode()
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        sent = {k: v[0] for k, v in parse_qs(url.query).items()}
        STATE['seen'].append((url.path, sorted(sent)))
        if url.path == '/set':
            STATE.update(n=int(sent.get('n', STATE['n'])), mode=sent.get('mode', 'ok'))
            return self.answer(200)
        if url.path == '/oauth/authorize':
            if sent.get('client_id') != KEY or sent.get('response_type') != 'code':
                return self.answer(400, {'error_code': 'KOE101'})
            back = {'state': sent['state']}
            if STATE['n']:
                code = secrets.token_urlsafe(40)
                STATE['codes'][code] = (STATE['n'], sent['redirect_uri'])
                back['code'] = code
            else:
                back |= {'error': 'access_denied', 'error_description': 'User denied access'}
            return self.answer(302, location=sent['redirect_uri'] + '?' + urlencode(back))
        if url.path == '/v2/user/me':
            number = STATE['tokens'].get(self.headers.get('Authorization', '').removeprefix('Bearer '))
            if STATE['mode'] == 'odd':
                return self.answer(200, {'id': '1001'})
            return self.answer(200, {'id': number}) if number else self.answer(401, {'code': -401})
        return self.answer(404)

    def do_POST(self):
        sent = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode()).items()}
        if self.path != '/oauth/token':
            return self.answer(404)
        if STATE['mode'] == 'down':
            return self.answer(503)
        if STATE['mode'] == 'badkey' or (sent.get('client_id'), sent.get('client_secret')) != (KEY, SECRET):
            return self.answer(401, {'error': 'invalid_client', 'error_code': 'KOE010'})
        number, uri = STATE['codes'].pop(sent.get('code'), (None, None))
        if sent.get('grant_type') != 'authorization_code' or number is None or uri != sent.get('redirect_uri'):
            return self.answer(400, {'error': 'invalid_grant', 'error_code': 'KOE320'})
        token = secrets.token_urlsafe(40)
        STATE['tokens'][token] = number
        return self.answer(200, {'access_token': token, 'refresh_token': secrets.token_urlsafe(40), 'token_type': 'bearer', 'expires_in': 21599})


def serve(port=0):
    return ThreadingHTTPServer(('127.0.0.1', port), Kakao)


if __name__ == '__main__':
    serve(int(sys.argv[1])).serve_forever()
