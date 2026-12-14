import logging
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, jsonify, g

import clock
from models import db, Category, Transaction, PushLog, DetectedTx
from helpers import (require_ledger, json_error, clean_text, get_or_create_uncategorized, parse_int,
                     TX_TYPES, MAX_TITLE_LEN, MAX_AMOUNT)
from txparse import parse_notification, MAX_RAW_LEN
from blueprints.push import notify_partner

notifications_bp = Blueprint('notifications', __name__)
log = logging.getLogger(__name__)

LOG_KEEP_DAYS = 30        # 알림 목록 보관 기간
DETECTED_KEEP_DAYS = 7    # 감지 내역 유효 기간
_DUP_WINDOW = timedelta(minutes=3)  # 문자와 카드앱이 같은 결제를 각각 알리는 경우를 하나로 본다
_MAX_BULK = 100
_SUGGEST_DAYS = 90        # 자동 분류 추정에 보는 과거 기간 (transactions._SUGGEST_DAYS 와 같게)


def purge_old(user_id):
    now = clock.kst_now()
    PushLog.query.filter(PushLog.user_id == user_id,
                         PushLog.created_at < now - timedelta(days=LOG_KEEP_DAYS)).delete()
    DetectedTx.query.filter(DetectedTx.user_id == user_id,
                            DetectedTx.created_at < now - timedelta(days=DETECTED_KEEP_DAYS)).delete()


def badge_counts(user_id):
    """상단 종 버튼 배지용 (안 읽은 알림 수, 대기 중인 감지 내역 수)."""
    now = clock.kst_now()
    unread = PushLog.query.filter(PushLog.user_id == user_id, PushLog.is_read.is_(False),
                                  PushLog.created_at >= now - timedelta(days=LOG_KEEP_DAYS)).count()
    detected = DetectedTx.query.filter(DetectedTx.user_id == user_id,
                                       DetectedTx.created_at >= now - timedelta(days=DETECTED_KEEP_DAYS)).count()
    return unread, detected


def _valid_detected(user_id):
    since = clock.kst_now() - timedelta(days=DETECTED_KEEP_DAYS)
    return DetectedTx.query.filter(DetectedTx.user_id == user_id, DetectedTx.created_at >= since)


def _serialize_detected(d, cat):
    expires = d.created_at + timedelta(days=DETECTED_KEEP_DAYS)
    return {
        'id': d.id, 'tx_type': d.tx_type, 'amount': d.amount, 'title': d.title,
        'date': d.datetime_val.strftime('%Y-%m-%d'), 'time': d.datetime_val.strftime('%H:%M'),
        'source_label': d.source_label, 'raw_text': d.raw_text,
        'category_id': cat.id if cat else None, 'category': cat.name if cat else None,
        'detected_at': d.created_at.strftime('%Y-%m-%d %H:%M'),
        'days_left': max(0, (expires - clock.kst_now()).days),
    }


def suggested_category_ids(ledger_id, items, uncat_id):
    """감지 내역 여러 건의 자동 분류를 **한 번의 조회**로 추정한다 (id -> category_id).

    예전에는 건마다 suggest_category_id() 를 불러 2~3쿼리씩 더 나갔다(감지 30건이면 +60쿼리).
    제목이 같은 후보를 한 번에 읽어 메모리에서 '제목+금액 일치 → 제목 일치' 순으로 고른다.
    """
    titles = {d.title for d in items if d.tx_type == '지출' and d.title}
    if not titles:
        return {}
    now = clock.kst_now()
    rows = db.session.query(Transaction.title, Transaction.amount, Transaction.category_id) \
        .filter(Transaction.ledger_id == ledger_id,
                Transaction.tx_type == '지출',
                Transaction.title.in_(titles),
                Transaction.category_id != uncat_id,
                Transaction.datetime_val >= now - timedelta(days=_SUGGEST_DAYS),
                Transaction.datetime_val <= now) \
        .order_by(Transaction.datetime_val.desc(), Transaction.id.desc()).all()
    by_title, by_title_amount = {}, {}
    for title, amount, cat_id in rows:  # 최근 순이므로 먼저 만난 값이 그 제목의 최신 내역
        by_title.setdefault(title, cat_id)
        by_title_amount.setdefault((title, amount), cat_id)
    return {d.id: by_title_amount.get((d.title, d.amount)) or by_title.get(d.title)
            for d in items if d.tx_type == '지출' and d.title}


def _categories_by_id(cat_ids):
    if not cat_ids:
        return {}
    return {c.id: c for c in Category.query.filter(Category.id.in_(set(cat_ids))).all()}


def detected_list(user, ledger):
    uncat_id = get_or_create_uncategorized(ledger.id)
    items = _valid_detected(user.id).order_by(DetectedTx.datetime_val.desc()).all()
    hints = suggested_category_ids(ledger.id, items, uncat_id)
    cats = _categories_by_id(hints.values())
    return [_serialize_detected(d, cats.get(hints.get(d.id))) for d in items]


@notifications_bp.route('/notifications')
@require_ledger
def notifications():
    user, ledger = g.user, g.ledger
    purge_old(user.id)
    db.session.commit()
    logs = PushLog.query.filter_by(user_id=user.id).order_by(PushLog.created_at.desc()).limit(300).all()
    log_items = [{'id': l.id, 'title': l.title, 'body': l.body, 'url': l.url, 'is_read': l.is_read,
                  'created_at': l.created_at.strftime('%Y-%m-%d %H:%M')} for l in logs]
    detected = detected_list(user, ledger)
    db.session.commit()  # 미분류 분류가 새로 만들어졌을 수 있다
    return render_template('notifications.html', ledger=ledger, current_user=user,
                           logs=log_items, detected=detected,
                           log_keep_days=LOG_KEEP_DAYS, detected_keep_days=DETECTED_KEEP_DAYS)


@notifications_bp.route('/api/notifications/read_all', methods=['POST'])
@require_ledger
def read_all():
    PushLog.query.filter_by(user_id=g.user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return jsonify({'success': True})


@notifications_bp.route('/api/me')
@require_ledger
def me():
    """안드로이드 앱이 받은 로그인 토큰이 누구의 것인지 확인할 때 쓴다 (계정 연결 확인 화면)."""
    return jsonify({'user_id': g.user.id, 'nickname': g.user.nickname, 'ledger': g.ledger.name})


@notifications_bp.route('/api/notifications/poll')
@require_ledger
def poll():
    """안드로이드 앱이 주기적으로 불러 새 알림(상대방의 등록/수정/삭제)을 기기 알림으로 띄운다.
    앱(WebView)은 웹 푸시를 받을 수 없어서 쓰는 방식. after 보다 큰 id 의 안 읽은 알림을 돌려준다."""
    user_id = g.user.id
    last = db.session.query(db.func.max(PushLog.id)).filter(PushLog.user_id == user_id).scalar() or 0
    after = parse_int(request.args.get('after'))
    if after is None or after < 0:  # 처음 켰을 때는 지난 알림을 한꺼번에 띄우지 않고 기준점만 잡는다
        return jsonify({'items': [], 'last_id': last})
    since = clock.kst_now() - timedelta(days=1)
    logs = PushLog.query.filter(PushLog.user_id == user_id, PushLog.id > after, PushLog.is_read.is_(False),
                                PushLog.created_at >= since).order_by(PushLog.id.asc()).limit(20).all()
    return jsonify({'items': [{'id': l.id, 'title': l.title, 'body': l.body, 'url': l.url} for l in logs],
                    'last_id': last})


@notifications_bp.route('/api/detected')
@require_ledger
def api_detected():
    items = detected_list(g.user, g.ledger)
    db.session.commit()
    return jsonify({'items': items})


def _parsed_by_app(p):
    """앱이 기기에서 해석해 보낸 값({'tx_type','amount','title','datetime'})을 확인한다. 형식이 틀리면 None."""
    if not isinstance(p, dict) or p.get('tx_type') not in TX_TYPES:
        return None
    amount, title = p.get('amount'), p.get('title')
    if type(amount) is not int or amount < 0 or not isinstance(title, str):
        return None
    try:
        dt = datetime.strptime(p.get('datetime'), '%Y-%m-%dT%H:%M:%S')
    except (TypeError, ValueError):
        return None
    return {'tx_type': p['tx_type'], 'amount': amount, 'title': title, 'datetime': dt}


@notifications_bp.route('/api/detected', methods=['POST'])
@require_ledger
def api_detect():
    """안드로이드 앱이 감지한 거래를 저장하고 알림 문구를 돌려준다.
    앱 1.3 부터는 기기에서 해석해 거래인 알림만 해석 결과(parsed)와 함께 보낸다.
    그 전 버전은 알림 원문만 보내므로 여기서 해석한다."""
    user = g.user
    data = request.get_json(silent=True) or {}
    title = clean_text(data.get('title'), 200)
    text = clean_text(data.get('text'), MAX_RAW_LEN)
    posted_ms = parse_int(data.get('posted_at'))
    now = clock.kst_now()
    posted_at = now
    if posted_ms:
        posted_at = clock.from_timestamp_ms(posted_ms)
        if posted_at > now + timedelta(minutes=5) or posted_at < now - timedelta(days=DETECTED_KEEP_DAYS):
            posted_at = now

    if 'parsed' in data:
        parsed = _parsed_by_app(data['parsed'])
    else:
        try:
            parsed = parse_notification(title, text, posted_at)
        except Exception:  # 해석 오류로 500 이 나면 앱이 같은 알림을 계속 다시 보내며 뒤의 알림까지 막힌다
            log.exception('parse_notification failed')
            parsed = None
    if not parsed or parsed['amount'] > MAX_AMOUNT:
        return jsonify({'success': True, 'ignored': True})

    raw = '\n'.join(s for s in (title, text) if s)[:MAX_RAW_LEN]
    purge_old(user.id)
    # 같은 건인지는 거래 시각으로 본다. 받은 시각으로 보면 오프라인 동안 쌓였다가 한꺼번에 올라온
    # 같은 금액의 서로 다른 결제(버스 요금 등)가 하나로 합쳐진다.
    same = DetectedTx.raw_text == raw
    if parsed['amount'] > 0:  # 해외 결제(금액 0)는 원문이 같을 때만 같은 건으로 본다
        same = db.or_(same, db.and_(DetectedTx.amount == parsed['amount'], DetectedTx.tx_type == parsed['tx_type']))
    dup = _valid_detected(user.id).filter(same, DetectedTx.datetime_val >= parsed['datetime'] - _DUP_WINDOW,
                                          DetectedTx.datetime_val <= parsed['datetime'] + _DUP_WINDOW).first()
    if dup:
        db.session.commit()
        return jsonify({'success': True, 'duplicate': True, 'id': dup.id})

    d = DetectedTx(user_id=user.id, source_app=clean_text(data.get('package'), 150),
                   source_label=clean_text(data.get('app_label'), 100), raw_text=raw,
                   tx_type=parsed['tx_type'], amount=parsed['amount'],
                   title=clean_text(parsed['title'], MAX_TITLE_LEN), datetime_val=parsed['datetime'])
    db.session.add(d)
    db.session.flush()
    verb = '지출' if d.tx_type == '지출' else '입금'
    if d.amount > 0:
        notice_title = f"{d.amount:,}원 {verb}을 감지했어요"
        notice_body = f"{d.title or d.source_label or '내용 없음'} · 눌러서 바로 등록하기 ({DETECTED_KEEP_DAYS}일간 보관)"
    else:
        notice_title = "해외 결제를 감지했어요"
        notice_body = f"{d.title} · 원화 금액을 입력해 등록해주세요 ({DETECTED_KEEP_DAYS}일간 보관)"
    url = f'/notifications?detected={d.id}'
    # 기기에서 바로 알림이 뜨고 대기 건수는 '감지된 내역'으로 따로 세므로 목록에는 읽은 상태로 남긴다
    db.session.add(PushLog(user_id=user.id, title=notice_title, body=notice_body[:255], url=url, is_read=True))
    db.session.commit()
    return jsonify({'success': True, 'id': d.id, 'notify': {'title': notice_title, 'body': notice_body, 'url': url}})


@notifications_bp.route('/api/detected/<int:detected_id>/delete', methods=['POST'])
@require_ledger
def api_detected_delete(detected_id):
    DetectedTx.query.filter_by(id=detected_id, user_id=g.user.id).delete()
    db.session.commit()
    return jsonify({'success': True})


@notifications_bp.route('/api/detected/register', methods=['POST'])
@require_ledger
def api_detected_register():
    """감지 내역 여러 건을 미리 채워진 값 그대로 한 번에 등록한다."""
    user, ledger = g.user, g.ledger
    ids = (request.get_json(silent=True) or {}).get('ids')
    if not isinstance(ids, list) or not ids or len(ids) > _MAX_BULK:
        return json_error('등록할 내역을 골라주세요.')
    ids = [i for i in (parse_int(x) for x in ids) if i is not None]
    items = _valid_detected(user.id).filter(DetectedTx.id.in_(ids), DetectedTx.amount > 0).all()
    if not items:
        return json_error('이미 처리됐거나 기간이 지난 내역이에요.', 404)

    uncat_id = get_or_create_uncategorized(ledger.id)
    hints = suggested_category_ids(ledger.id, items, uncat_id)
    for d in items:
        db.session.add(Transaction(
            ledger_id=ledger.id, user_id=user.id, transactor=user.nickname[:50], transactor_user_id=user.id,
            tx_type=d.tx_type, amount=d.amount, title=d.title or d.source_label[:MAX_TITLE_LEN],
            memo='', datetime_val=d.datetime_val, category_id=hints.get(d.id) or uncat_id))
        db.session.delete(d)
    db.session.commit()

    notify_partner(ledger.id, user.id, '가계쀼', f"{user.nickname}님이 내역 {len(items)}건을 등록했어요")
    return jsonify({'success': True, 'registered': len(items)})
