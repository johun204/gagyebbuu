from datetime import datetime, timedelta
from urllib.parse import urlsplit
from flask import Blueprint, render_template, request, jsonify, redirect, url_for, g
from sqlalchemy import and_, or_
from sqlalchemy.orm import joinedload

import clock
import timeslot
from models import db, User, Category, Transaction, DetectedTx
from helpers import (spa_redirect, get_or_create_uncategorized, month_range, require_ledger, json_error,
                     parse_amount, parse_int, parse_datetime, parse_year_month, clean_text, safe_next_url,
                     resolve_transactor, TransactorInfo, serialize_tx, norm_color, TX_TYPES, UNCATEGORIZED,
                     TOGETHER, MAX_TITLE_LEN, MAX_MEMO_LEN, MAX_NICKNAME_LEN, tx_url)
from blueprints.push import notify_partner
import suggest

transactions_bp = Blueprint('transactions', __name__)

# 자동 분류 추정에 사용하는 과거 조회 기간 (제목 자동완성용)
_SUGGEST_DAYS = 90
# 목록 페이지 번호 상한. offset 이 너무 커지면 DB 가 느려지고, 파이썬 정수가 SQL 정수 범위를 넘으면 오류가 난다.
MAX_PAGE = 1000


def suggest_category_id(ledger_id, tx_type, title, amount, uncat_id, before_dt=None, tx_time=None):
    """최근 내역에서 분류를 추정한다 (suggest 엔진: 사용처명·금액·시간대 유사도 + 최근성·빈도).

    before_dt: 이 시점 이후의 내역은 보지 않는다 (과거 날짜로 등록할 때 미래 내역을 참고하지 않게).
    tx_time:   결제 시각 (없으면 before_dt 의 시각).  같은 가게라도 점심/심야를 구분하는 데 쓴다.
    추정 실패 시 None.
    """
    if not title:
        return None
    when = tx_time or before_dt or clock.kst_now()
    return suggest.suggest_category(ledger_id, tx_type, title, amount, uncat_id, when=when, now=before_dt)


def ledger_people(ledger):
    """사람 필터에 보여줄 목록: 참여자(가입 순) → '함께'. 화면 색은 각자 고른 색."""
    people = [{'name': u.nickname, 'color': norm_color(u.color)}
              for u in sorted(ledger.users, key=lambda u: u.id)]
    people.append({'name': TOGETHER, 'color': norm_color(ledger.together_color)})
    return people


def transactor_filter(ledger, raw):
    """사람 필터 값(닉네임 또는 '함께')을 SQL 조건으로 바꾼다. 빈 값이면 None(필터 없음).

    화면의 사람별 집계(TransactorInfo.key)와 같은 기준으로 묶는다.
      - '함께'  : transactor 가 '함께'
      - 참여자  : transactor_user_id 가 그 사람이거나, 예전 데이터라 id 없이 이름만 같은 내역
      - 그 외   : 지금 참여자가 아닌 이름(나간 사람 등)은 이름 그대로
    """
    value = clean_text(raw, MAX_NICKNAME_LEN)
    if not value:
        return None
    if value == TOGETHER:
        return Transaction.transactor == TOGETHER
    member = next((u for u in ledger.users if u.nickname == value), None)
    if member:
        return or_(Transaction.transactor_user_id == member.id,
                   and_(Transaction.transactor_user_id.is_(None), Transaction.transactor == value))
    return and_(Transaction.transactor == value, Transaction.transactor_user_id.is_(None))


def _parse_date_arg(name):
    """검색용 'YYYY-MM-DD' 파라미터. 없으면 None, 형식이 틀리면 ValueError."""
    value = request.args.get(name)
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d")

def _escape_like(s):
    return s.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _read_when():
    """날짜 + 시간대(아침/점심/저녁/밤) -> 저장할 시각. (datetime, 오류 메시지) 를 돌려준다.

    화면은 정확한 시각 대신 네 구간 중 하나를 필수로 고른다. DB 구조는 그대로 두고 시각으로 저장한다.
      - 구간과 함께 그 구간 안의 시각이 오면 그 시각을 쓴다 (수정할 때 저장돼 있던 시각을 지킨다)
      - 구간만 오면 그 구간의 대표 시각 (아침 09:00 · 점심 12:00 · 저녁 18:00 · 밤 22:00)
      - 구간 없이 시각만 오면 예전처럼 그 시각 (예전 화면·스크립트 호환)
    둘 다 없으면 시간대를 고르지 않은 것이므로 받지 않는다.
    """
    raw_time = (request.form.get('time') or '').strip()
    slot = timeslot.normalize(request.form.get('slot'))
    if 'slot' in request.form and not slot:
        return None, '시간대를 선택해주세요. (아침·점심·저녁·밤)'
    if not slot and not raw_time:
        return None, '시간대를 선택해주세요. (아침·점심·저녁·밤)'

    date_str = request.form.get('date')
    dt = parse_datetime(date_str, raw_time) if raw_time else None
    if slot and not timeslot.in_slot(dt, slot):
        dt = parse_datetime(date_str, timeslot.canonical_time(slot))
    if dt is None:
        return None, '날짜/시간을 올바르게 입력해주세요.'
    return dt, None


def _read_tx_form():
    """등록/수정 폼 공통 검증. (값 dict, 오류 메시지) 를 돌려준다."""
    tx_type = request.form.get('tx_type')
    if tx_type not in TX_TYPES:
        return None, '수입/지출 구분이 올바르지 않습니다.'
    amount = parse_amount(request.form.get('amount'))
    if amount is None or amount <= 0:  # 0원은 가계부에 남길 의미가 없고, 예산·통계를 왜곡한다
        return None, '금액을 올바르게 입력해주세요.'
    dt, err = _read_when()
    if err:
        return None, err
    return {
        'tx_type': tx_type,
        'amount': amount,
        'datetime_val': dt,
        'title': clean_text(request.form.get('title'), MAX_TITLE_LEN),
        'memo': clean_text(request.form.get('memo'), MAX_MEMO_LEN),
        'exclude_analysis': request.form.get('exclude_analysis') == 'on',
        'exclude_budget': request.form.get('exclude_budget') == 'on',
    }, None


def _ledger_category_id(ledger_id, raw_id):
    """이 가계부 소속의 분류 id 면 그대로, 아니면 None."""
    cat_id = parse_int(raw_id)
    if cat_id is None:
        return None
    cat = Category.query.filter_by(id=cat_id, ledger_id=ledger_id).first()
    return cat.id if cat else None


@transactions_bp.route('/transactions')
@require_ledger
def transactions():
    user, ledger = g.user, g.ledger
    categories = Category.query.filter_by(ledger_id=ledger.id).order_by(Category.sort_order.asc(), Category.id.asc()).all()

    now = clock.kst_now()
    ym = parse_year_month(request.args.get('year'), request.args.get('month'))
    target_year, target_month = ym if ym else (now.year, now.month)

    start, end = month_range(target_year, target_month)
    default_start = start.strftime('%Y-%m-%d')
    default_end = (end - timedelta(days=1)).strftime('%Y-%m-%d')

    # 월 이동 헤더(_month_nav.html)가 쓰는 이전/다음 달
    prev_y, prev_m = (target_year - 1, 12) if target_month == 1 else (target_year, target_month - 1)
    next_y, next_m = (target_year + 1, 1) if target_month == 12 else (target_year, target_month + 1)

    # 홈/분석 화면에서 분류나 구분을 눌러 들어온 경우 그 조건으로 바로 검색해 보여준다.
    init_category_id = parse_int(request.args.get('category_id'))
    if init_category_id not in {c.id for c in categories}:
        init_category_id = None
    init_tx_type = request.args.get('tx_type') if request.args.get('tx_type') in TX_TYPES else ''

    # 홈/분석 화면에서 사람을 눌러 들어온 경우 그 사람의 내역만 보여준다.
    people = ledger_people(ledger)
    init_transactor = clean_text(request.args.get('transactor'), MAX_NICKNAME_LEN)
    if init_transactor not in {p['name'] for p in people}:
        init_transactor = ''

    # 화면 맨 위 '조회 기간' 문구 (12.01 ~ 12.31 / 다른 해면 2025.12.01 ~ 2025.12.31)
    if target_year == now.year:
        period_text = f"{default_start[5:].replace('-', '.')} ~ {default_end[5:].replace('-', '.')}"
    else:
        period_text = f"{default_start.replace('-', '.')} ~ {default_end.replace('-', '.')}"

    return render_template('transactions.html', ledger=ledger, current_user=user,
                           categories=categories, now=now, people=people,
                           init_category_id=init_category_id, init_tx_type=init_tx_type,
                           init_transactor=init_transactor, period_text=period_text,
                           init_keyword=clean_text(request.args.get('keyword'), MAX_TITLE_LEN),
                           default_start=default_start, default_end=default_end,
                           t_year=target_year, t_month=target_month,
                           p_y=prev_y, p_m=prev_m, n_y=next_y, n_m=next_m,
                           current_tab='transactions')


@transactions_bp.route('/api/transactions')
@require_ledger
def api_transactions():
    ledger = g.ledger
    # page 상한을 두지 않으면 offset 이 SQL 정수 범위를 넘어 500 이 난다 (예: page=999999999999999999999)
    page = parse_int(request.args.get('page')) or 1
    page = min(max(page, 1), MAX_PAGE)
    per_page = 20

    query = Transaction.query.filter(Transaction.ledger_id == ledger.id)

    tx_type = request.args.get('tx_type')
    if tx_type in TX_TYPES:
        query = query.filter(Transaction.tx_type == tx_type)

    try:
        start_date = _parse_date_arg('start_date')
        end_date = _parse_date_arg('end_date')
    except ValueError:
        return json_error('날짜 형식이 올바르지 않습니다.')
    if start_date:
        query = query.filter(Transaction.datetime_val >= start_date)
    if end_date:
        query = query.filter(Transaction.datetime_val < end_date + timedelta(days=1))

    category_id = request.args.get('category_id')
    if category_id:
        cat_id = parse_int(category_id)
        if cat_id is None:
            return json_error('분류가 올바르지 않습니다.')
        query = query.filter(Transaction.category_id == cat_id)

    person_filter = transactor_filter(ledger, request.args.get('transactor'))
    if person_filter is not None:
        query = query.filter(person_filter)

    keyword = (request.args.get('keyword') or '').strip()
    if keyword:
        kw = f"%{_escape_like(keyword)}%"
        query = query.filter(Transaction.title.ilike(kw, escape='\\') | Transaction.memo.ilike(kw, escape='\\'))

    min_amount = parse_amount(request.args.get('min_amount'))
    if min_amount is not None:
        query = query.filter(Transaction.amount >= min_amount)

    max_amount = parse_amount(request.args.get('max_amount'))
    if max_amount is not None:
        query = query.filter(Transaction.amount <= max_amount)

    if request.args.get('exclude_budget_only') == '1':
        query = query.filter(Transaction.exclude_budget.is_(True))

    if request.args.get('exclude_analysis_only') == '1':
        query = query.filter(Transaction.exclude_analysis.is_(True))

    total_count = query.count()
    # 검색 조건에 맞는 전체 내역의 수입/지출 합계 (목록 위 요약용)
    sums = dict(query.with_entities(Transaction.tx_type, db.func.coalesce(db.func.sum(Transaction.amount), 0))
                .group_by(Transaction.tx_type).all())

    paginated_txs = query.options(joinedload(Transaction.category), joinedload(Transaction.user)) \
        .order_by(Transaction.datetime_val.desc(), Transaction.id.desc()) \
        .offset((page - 1) * per_page).limit(per_page).all()

    tinfo = TransactorInfo(ledger)
    result = [dict(serialize_tx(tx, tinfo), nickname=tx.user.nickname) for tx in paginated_txs]

    return jsonify({'transactions': result, 'has_next': page * per_page < total_count, 'total_count': total_count,
                    'sum_expense': int(sums.get('지출', 0)), 'sum_income': int(sums.get('수입', 0))})


@transactions_bp.route('/api/title_suggest')
def api_title_suggest():
    """입력된 금액과 동일하게 지출/수입한 최근 3개월 내역의 제목을 최근순 최대 3건 반환."""
    user = db.session.get(User, request.user_id)
    if not user or not user.ledger_id:
        return jsonify([])
    amount = parse_amount(request.args.get('amount'))
    if amount is None:
        return jsonify([])
    tx_type = request.args.get('tx_type', '지출')
    since = clock.kst_now() - timedelta(days=_SUGGEST_DAYS)
    rows = Transaction.query.filter(
        Transaction.ledger_id == user.ledger_id,
        Transaction.tx_type == tx_type,
        Transaction.amount == amount,
        Transaction.datetime_val >= since,
    ).order_by(Transaction.datetime_val.desc()).limit(50).all()

    seen, titles = set(), []
    for r in rows:
        if r.title and r.title not in seen:
            seen.add(r.title)
            titles.append(r.title)
        if len(titles) == 3:
            break
    return jsonify(titles)


@transactions_bp.route('/api/category_suggest')
def api_category_suggest():
    """분류 선택 팝업용. 입력 정보 기준 자동분류 유력 후보 순으로 정렬한 분류 목록을 반환."""
    user = db.session.get(User, request.user_id)
    if not user or not user.ledger_id:
        return jsonify({'items': [], 'matched_id': None})

    cats = Category.query.filter_by(ledger_id=user.ledger_id) \
        .order_by(Category.sort_order.asc(), Category.id.asc()).all()
    uncat = next((c for c in cats if c.name == UNCATEGORIZED), None)
    uncat_id = uncat.id if uncat else None

    title = (request.args.get('title') or '').strip()
    tx_type = request.args.get('tx_type', '지출')
    amount = parse_amount(request.args.get('amount'))
    when = _suggest_when()

    res = suggest.suggest_categories(user.ledger_id, [{
        'key': 'x', 'tx_type': tx_type, 'title': title, 'amount': amount, 'when': when,
    }], uncat_id)
    hit = res['x']
    matched_id = hit['category_id']
    match = hit.get('match')

    ordered, added = [], set()
    if matched_id:
        c = next((c for c in cats if c.id == matched_id), None)
        if c:
            ordered.append(c); added.add(c.id)
    for c in cats:
        if c.id in added or (uncat and c.id == uncat.id):
            continue
        ordered.append(c); added.add(c.id)
    if uncat:
        ordered.append(uncat)

    return jsonify({
        'items': [{'id': c.id, 'name': c.name, 'color': norm_color(c.color)} for c in ordered],
        'matched_id': matched_id,
        # 왜 이 분류를 골랐는지 화면에서 '지난번 ○○○(4,500원)'처럼 보여줄 수 있게 함께 넘긴다
        'matched': match,
    })


def _suggest_when():
    """추천에 쓸 결제 예정 시각. date/time 또는 datetime 파라미터, 없으면 지금."""
    now = clock.kst_now()
    raw = (request.args.get('datetime') or '').strip()
    if raw:
        for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S'):
            try:
                return datetime.strptime(raw, fmt)
            except ValueError:
                continue
    date_str = (request.args.get('date') or '').strip()
    time_str = (request.args.get('time') or '').strip()
    if date_str:
        dt = parse_datetime(date_str, time_str)
        if dt:
            return dt
    return now


@transactions_bp.route('/transaction', methods=['POST'])
@require_ledger
def add_transaction():
    user, ledger = g.user, g.ledger
    data, err = _read_tx_form()
    if err:
        return json_error(err)

    transactor, transactor_user_id = resolve_transactor(ledger, request.form.get('transactor'), user)
    uncategorized_id = get_or_create_uncategorized(ledger.id)
    # 팝업에서 고른 분류가 그 사이 삭제됐을 수 있으니 소속 가계부의 분류인지 확인
    cat_id = _ledger_category_id(ledger.id, request.form.get('category_id')) or uncategorized_id

    auto_assigned = False
    if data['tx_type'] == '지출' and cat_id == uncategorized_id:
        suggested = suggest_category_id(ledger.id, data['tx_type'], data['title'], data['amount'],
                                        uncategorized_id, before_dt=data['datetime_val'],
                                        tx_time=data['datetime_val'])
        if suggested:
            cat_id, auto_assigned = suggested, True

    new_tx = Transaction(ledger_id=ledger.id, user_id=user.id, transactor=transactor,
                         transactor_user_id=transactor_user_id, category_id=cat_id, **data)
    db.session.add(new_tx)
    # 감지 내역을 보고 등록한 경우 그 감지 내역은 처리 완료
    detected_id = parse_int(request.form.get('detected_id'))
    if detected_id:
        DetectedTx.query.filter_by(id=detected_id, user_id=user.id).delete()
    db.session.commit()

    notify_partner(ledger.id, user.id, '가계쀼',
                   f"{transactor}님이 '{new_tx.title}' {new_tx.amount:,}원을 등록했어요",
                   url=tx_url(new_tx))

    if request.form.get('ajax') == '1':
        cat = db.session.get(Category, cat_id)
        return jsonify({'success': True, 'auto_category': cat.name if auto_assigned and cat else None})

    return spa_redirect(url_for('transactions.transactions'))


@transactions_bp.route('/transaction/<int:tx_id>/edit', methods=['GET', 'POST'])
@require_ledger
def edit_transaction(tx_id):
    user, ledger = g.user, g.ledger
    tx = Transaction.query.filter_by(id=tx_id, ledger_id=ledger.id).first()
    if not tx:
        if request.method == 'POST' and request.form.get('ajax') == '1':
            return json_error('이미 삭제된 내역입니다.', 404)
        return redirect(url_for('transactions.transactions'))

    if request.method == 'POST':
        data, err = _read_tx_form()
        if err:
            return json_error(err)

        raw_transactor = request.form.get('transactor')
        if clean_text(raw_transactor, 50) == tx.transactor and tx.transactor_user_id is not None \
                and tx.transactor_user_id not in {u.id for u in ledger.users}:
            # 가계부를 나간 사람이 거래자인 내역은 이름을 바꾸지 않은 한 연결을 그대로 유지
            transactor, transactor_user_id = tx.transactor, tx.transactor_user_id
        else:
            transactor, transactor_user_id = resolve_transactor(ledger, raw_transactor, user)

        for k, v in data.items():
            setattr(tx, k, v)
        tx.transactor, tx.transactor_user_id = transactor, transactor_user_id
        tx.category_id = _ledger_category_id(ledger.id, request.form.get('category_id')) \
            or get_or_create_uncategorized(ledger.id)
        db.session.commit()

        notify_partner(ledger.id, user.id, '가계쀼',
                       f"{tx.transactor}님이 '{tx.title}' 내역을 수정했어요",
                       url=tx_url(tx))

        if request.form.get('ajax') == '1':
            return jsonify({'success': True})

        next_url = safe_next_url(request.form.get('next'), url_for('transactions.transactions'))
        return spa_redirect(next_url)

    categories = Category.query.filter_by(ledger_id=ledger.id).order_by(Category.sort_order.asc(), Category.id.asc()).all()
    next_url = safe_next_url(request.args.get('next'), '')
    tinfo = TransactorInfo(ledger)
    return render_template('edit_transaction.html', tx=tx, ledger=ledger, current_user=user, categories=categories,
                           next_url=next_url, tx_json=serialize_tx(tx, tinfo), current_tab='transactions')


@transactions_bp.route('/transaction/<int:tx_id>/delete', methods=['POST'])
@require_ledger
def delete_transaction(tx_id):
    user, ledger = g.user, g.ledger
    tx = Transaction.query.filter_by(id=tx_id, ledger_id=ledger.id).first()
    if tx:
        transactor, title = tx.transactor, tx.title
        when = tx.datetime_val
        db.session.delete(tx)
        db.session.commit()
        # 지워진 내역이 있던 달의 내역 화면으로 보낸다 (그 줄 자체는 이제 없다)
        notify_partner(ledger.id, user.id, '가계쀼',
                       f"{transactor}님이 '{title}' 내역을 삭제했어요",
                       url=f'/transactions?year={when.year}&month={when.month}')

    if request.form.get('ajax') == '1' or request.headers.get('Accept') == 'application/json':
        return jsonify({'success': True})

    return spa_redirect(safe_next_url(request.referrer and _path_of(request.referrer), url_for('transactions.transactions')))


def _path_of(url):
    parts = urlsplit(url)
    return parts.path + (('?' + parts.query) if parts.query else '')
