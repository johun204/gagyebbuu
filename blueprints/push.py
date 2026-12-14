import json
import logging
from concurrent.futures import ThreadPoolExecutor
from flask import Blueprint, request, jsonify
from pywebpush import webpush, WebPushException
from sqlalchemy.exc import IntegrityError

import config
from models import db, User, PushSubscription, PushLog
from helpers import json_error

push_bp = Blueprint('push', __name__)
log = logging.getLogger(__name__)

# 초. 푸시 서버가 느려도 거래 등록 응답이 오래 막히지 않도록 (Vercel 함수 제한 10초 안에 끝나야 한다)
_PUSH_TIMEOUT = 2
_MAX_WORKERS = 8


def _send_one(sub, payload):
    """구독 하나에 보낸다. 돌려주는 값은 실패한 구독을 정리할 때 쓰는 상태 코드 (성공/모름이면 None)."""
    try:
        webpush(
            subscription_info={
                'endpoint': sub.endpoint,
                'keys': {'p256dh': sub.p256dh, 'auth': sub.auth}
            },
            data=payload,
            vapid_private_key=config.VAPID_PRIVATE_KEY,
            vapid_claims={'sub': config.VAPID_CLAIM_EMAIL},
            timeout=_PUSH_TIMEOUT
        )
        return None
    except WebPushException as e:
        return getattr(e.response, 'status_code', None)
    except Exception:
        log.exception('web push failed')
        return None


def _send_all(subs, payload):
    """구독 전체에 병렬로 보낸다. 순차 전송은 구독이 2~4개만 돼도 함수 제한을 넘겨 504 가 났다(→ 거래 중복 등록)."""
    if not subs:
        return {}
    with ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(subs))) as pool:
        results = list(pool.map(lambda s: _send_one(s, payload), subs))
    return {sub.id: status for sub, status in zip(subs, results)}


def notify_partner(ledger_id, actor_user_id, title, body, url='/home'):
    """상대방에게 웹 푸시를 보내고 알림 목록(PushLog)에 남긴다. 거래 저장(commit) 이후에 호출되며,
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
        if not config.VAPID_PRIVATE_KEY:
            return

        subs = PushSubscription.query.filter(PushSubscription.user_id.in_(partner_ids)).all()
        payload = json.dumps({'title': title, 'body': body, 'url': url})
        statuses = _send_all(subs, payload)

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
