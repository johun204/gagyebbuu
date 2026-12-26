"""안드로이드 앱(v2.0+)으로 보내는 푸시: Firebase Cloud Messaging HTTP v1.

앱은 WebView 라 웹 푸시(PushManager)를 받을 수 없고, 웹 푸시 구독은 브라우저에 묶여 브라우저를 바꾸면
끊긴다. FCM 토큰은 앱에 묶이므로 어떤 브라우저를 쓰든 알림이 온다.

서비스 계정 키(JSON 전체)를 환경변수 FCM_SERVICE_ACCOUNT 에 넣어야 동작한다.
"""
import json
import logging
import threading
import time

import jwt
import requests

import config

log = logging.getLogger(__name__)

_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
_TOKEN_URL = 'https://oauth2.googleapis.com/token'
_CHANNEL = 'partner_push'  # 앱의 Notifier.CHANNEL_PARTNER 와 같아야 한다

_lock = threading.Lock()
_access = {'token': None, 'expires': 0}


def _account():
    return json.loads(config.FCM_SERVICE_ACCOUNT)


def _access_token(account, timeout):
    """구글 API 호출용 토큰(1시간). 함수 인스턴스가 살아 있는 동안 돌려쓴다."""
    with _lock:  # 병렬 발송 중에 토큰을 여러 번 받지 않게
        now = int(time.time())
        if _access['token'] and now < _access['expires'] - 60:
            return _access['token']
        assertion = jwt.encode({'iss': account['client_email'], 'scope': _SCOPE, 'aud': _TOKEN_URL,
                                'iat': now, 'exp': now + 3600}, account['private_key'], algorithm='RS256')
        res = requests.post(_TOKEN_URL, timeout=timeout, data={
            'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer', 'assertion': assertion})
        res.raise_for_status()
        data = res.json()
        _access.update(token=data['access_token'], expires=now + int(data.get('expires_in', 3600)))
        return _access['token']


def send(token, message, ttl, timeout):
    """기기 하나에 보낸다. 앱이 지워졌거나 토큰이 바뀌어 더는 쓸 수 없으면 404, 그 밖에는 None."""
    account = _account()
    res = requests.post(
        f"https://fcm.googleapis.com/v1/projects/{account['project_id']}/messages:send",
        headers={'Authorization': f'Bearer {_access_token(account, timeout)}'},
        json={'message': {
            'token': token,
            # notification 이 있으면 앱이 꺼져 있어도 시스템이 바로 띄운다. 누르면 data 가 시작 화면(MainActivity)으로 전달된다.
            'notification': {'title': message['title'], 'body': message['body']},
            'data': {'path': message['url']},
            'android': {'priority': 'HIGH', 'ttl': f'{ttl}s', 'notification': {'channel_id': _CHANNEL}},
        }}, timeout=timeout)
    if res.ok:
        return None
    # 프로젝트 설정이 틀려도 404 가 오므로, 토큰이 죽었다는 표시가 있을 때만 구독을 지우게 한다
    if res.status_code == 404 and 'UNREGISTERED' in res.text:
        return 404
    log.warning('FCM 발송 실패: %s %s', res.status_code, res.text[:300])
    return None
