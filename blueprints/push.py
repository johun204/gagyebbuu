import json
import logging
from concurrent.futures import ThreadPoolExecutor
from flask import Blueprint, request, jsonify
from pywebpush import webpush, WebPushException
from sqlalchemy.exc import IntegrityError

import config
import fcm
from models import db, User, PushSubscription, PushLog
from helpers import json_error

push_bp = Blueprint('push', __name__)
log = logging.getLogger(__name__)

# 초. 푸시 서버가 느려도 거래 등록 응답이 오래 막히지 않도록 (Vercel 함수 제한 10초 안에 끝나야 한다)
_PUSH_TIMEOUT = 2
_MAX_WORKERS = 8
# 기기가 꺼져 있거나 절전 중일 때 푸시 서버가 보관해 주는 시간(초). 지정하지 않으면 0 이라 바로 전달하지 못한 알림이 버려진다.
_PUSH_TTL = 24 * 60 * 60
# 안드로이드 앱(FCM) 구독은 endpoint 를 'fcm:<토큰>' 으로 저장해 웹 푸시 구독과 같은 표에서 관리한다
_FCM_PREFIX = 'fcm:'


def _can_send(sub):
    return bool(config.FCM_SERVICE_ACCOUNT if sub.endpoint.startswith(_FCM_PREFIX) else config.VAPID_PRIVATE_KEY)


def _send_one(sub, message):
    """구독 하나에 보낸다. 돌려주는 값은 실패한 구독을 정리할 때 쓰는 상태 코드 (성공/모름이면 None)."""
    try:
        if sub.endpoint.startswith(_FCM_PREFIX):
            return fcm.send(sub.endpoint[len(_FCM_PREFIX):], message, _PUSH_TTL, _PUSH_TIMEOUT)
        webpush(
            subscription_info={
                'endpoint': sub.endpoint,
                'keys': {'p256dh': sub.p256dh, 'auth': sub.auth}
            },
            data=json.dumps(message),
            vapid_private_key=config.VAPID_PRIVATE_KEY,
            vapid_claims={'sub': config.VAPID_CLAIM_EMAIL},
            timeout=_PUSH_TIMEOUT,
            ttl=_PUSH_TTL,
            headers={'Urgency': 'high'}  # 절전(Doze) 중에도 바로 전달
        )
        return None
    except WebPushException as e:
        status = getattr(e.response, 'status_code', None)
        if status not in (404, 410):  # 만료된 구독은 정상적인 일이라 기록하지 않는다
            log.warning('웹 푸시 실패 (구독 %s): %s %s', sub.id, status, str(e)[:300])
        return status
    except Exception:
        log.exception('push failed')
        return None


def _send_all(subs, message):
    """구독 전체에 병렬로 보낸다. 순차 전송은 구독이 2~4개만 돼도 함수 제한을 넘겨 504 가 났다(→ 거래 중복 등록)."""
    if not subs:
        return {}
    with ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(subs))) as pool:
        results = list(pool.map(lambda s: _send_one(s, message), subs))
    return {sub.id: status for sub, status in zip(subs, results)}


def notify_partner(ledger_id, actor_user_id, title, body, url='/home'):
    """상대방에게 푸시(웹 푸시·앱 FCM)를 보내고 알림 목록(PushLog)에 남긴다. 거래 저장(commit) 이후에 호출되며,
    여기서 어떤 오류가 나도 원래 요청은 성공으로 끝나야 하므로 예외를 밖으로 내보내지 않는다.

    url 은 알림을 눌렀을 때 열릴 주소다. 등록·수정 알림은 그 내역(/transactions?...&tx=ID)으로,
    삭제 알림은 그 달의 내역으로 보내 '무엇이 등록됐는지' 바로 확인할 수 있게 한다.
    """
    url = url if isinstance(url, str) and url.startswith('/') else '/home'
    try:
        partner_ids = [u.id for u in User.query.filter(
            User.ledger_id == ledger_id, User.id != actor_user_id
        ).all()]
        if not partner_ids:
            return
        for pid in partner_ids:
            db.session.add(PushLog(user_id=pid, title=title[:100], body=body[:255], url=url[:255]))
        db.session.commit()

        subs = PushSubscription.query.filter(PushSubscription.user_id.in_(partner_ids)).all()
        subs = [sub for sub in subs if _can_send(sub)]
        statuses = _send_all(subs, {'title': title, 'body': body, 'url': url})

        expired = [sub for sub in subs if statuses.get(sub.id) in (404, 410)]
        for sub in expired:  # 만료된 구독 정리
            db.session.delete(sub)
        if expired:
            db.session.commit()
    except Exception:
        db.session.rollback()
        log.exception('notify_partner failed')


@push_bp.route('/api/push/vapid_public_key')
def vapid_public_key():
    return jsonify({'key': config.VAPID_PUBLIC_KEY})


@push_bp.route('/api/push/subscribe', methods=['POST'])
def subscribe():
    data = request.get_json(silent=True) or {}
    fcm_token = data.get('fcm_token')
    if isinstance(fcm_token, str) and fcm_token:  # 안드로이드 앱. 암호화 키는 웹 푸시에만 필요하다
        endpoint, p256dh, auth = _FCM_PREFIX + fcm_token, '-', '-'
    else:
        endpoint = data.get('endpoint')
        keys = data.get('keys') or {}
        p256dh = keys.get('p256dh')
        auth = keys.get('auth')
    if not all(isinstance(v, str) and v for v in (endpoint, p256dh, auth)):
        return json_error('잘못된 구독 정보입니다.')
    if len(endpoint) > 500 or len(p256dh) > 255 or len(auth) > 255:
        return json_error('잘못된 구독 정보입니다.')
    if not db.session.get(User, request.user_id):
        return json_error('Unauthorized', 401)

    sub = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if not sub:
        sub = PushSubscription(endpoint=endpoint)
        db.session.add(sub)
    sub.user_id = request.user_id
    sub.p256dh = p256dh
    sub.auth = auth
    try:
        db.session.commit()
    except IntegrityError:
        # 같은 기기가 동시에 두 번 구독하면 endpoint 유니크 제약에 걸린다. 먼저 들어간 행을 갱신해 마무리한다.
        db.session.rollback()
        sub = PushSubscription.query.filter_by(endpoint=endpoint).first()
        if not sub:
            return json_error('구독 정보를 저장하지 못했습니다.', 500)
        sub.user_id = request.user_id
        sub.p256dh = p256dh
        sub.auth = auth
        db.session.commit()
    return jsonify({'success': True})


@push_bp.route('/api/push/unsubscribe', methods=['POST'])
def unsubscribe():
    data = request.get_json(silent=True) or {}
    endpoint = data.get('endpoint')
    if isinstance(endpoint, str) and endpoint:
        PushSubscription.query.filter_by(endpoint=endpoint, user_id=request.user_id).delete()
        db.session.commit()
    return jsonify({'success': True})
