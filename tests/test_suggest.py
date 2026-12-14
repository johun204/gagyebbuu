"""자동 분류 추천 엔진(suggest) 테스트.

- 지점명이 달라도 같은 가게로 보고 추천하는지
- 같은 상호라도 금액대에 따라 분류가 갈리는지
- 같은 상호·같은 금액이라도 결제 시간대에 따라 분류가 갈리는지
- 감지 내역이 늘어도 조회 수가 늘지 않는지(/notifications, /api/detected)
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event

import clock
import suggest
from models import db, Category, Transaction, DetectedTx
from blueprints.notifications import suggested_category_ids, detected_list


def add(tx, ledger, user, cat, title, amount, when, **kw):
    t = Transaction(ledger_id=ledger.id, user_id=user.id, tx_type=kw.pop('tx_type', '지출'),
                    transactor=user.nickname, transactor_user_id=user.id, title=title,
                    amount=amount, category_id=cat.id, datetime_val=when, **kw)
    db.session.add(t)
    return t


@pytest.fixture
def ledger4(make_ledger):
    """분류 4개(미분류·외식·카페·선물·간식)가 있는 가계부."""
    ledger, users, cats = make_ledger()
    for i, name in enumerate(['선물', '간식'], start=10):
        c = Category(ledger_id=ledger.id, name=name, sort_order=i, budget=0, color='#1baf7a')
        db.session.add(c)
        cats[name] = c
    db.session.commit()
    return ledger, users, cats


# ---------------------------------------------------------------- 이름 정규화
def test_core_name_strips_company_noise_and_branch():
    assert suggest.core_name('(주)스타벅스 여의도역점') == '스타벅스'
    assert suggest.core_name('주식회사 GS25 역삼점') == 'gs25'
    assert suggest.core_name('쿠팡(주)') == '쿠팡'
    assert suggest.core_name('이마트 24 본점') == '이마트 24'
    assert suggest.core_name('김밥천국') == '김밥천국'
    # 토큰이 하나뿐이면 '본점' 같은 이름도 그대로 둔다
    assert suggest.core_name('본점') == '본점'


def test_title_similarity_branch_variants():
    assert suggest.title_similarity('스타벅스 여의도역점', '스타벅스 광화문점') == 1.0
    assert suggest.title_similarity('(주)쿠팡', '쿠팡') == 1.0
    assert suggest.title_similarity('스타벅스', '투썸플레이스') < 0.4
    # 이름이 아주 달라도 브랜드 단어가 겹치면 같은 가게 후보로 본다
    assert suggest.title_similarity('GS25 역삼점', 'GS25') >= 0.8


def test_amount_and_time_similarity():
    assert suggest.amount_similarity(10000, 10000) == 1.0
    assert suggest.amount_similarity(10000, 11000) > 0.8      # ±10%
    assert suggest.amount_similarity(4500, 45000) < 0.3       # 10배
    noon = datetime(2026, 9, 15, 12, 10)
    night = datetime(2026, 9, 15, 23, 40)
    assert suggest.time_similarity(noon, datetime(2026, 9, 15, 12, 30)) > 0.9
    assert suggest.time_similarity(noon, night) < 0.5
    # 원형 거리: 23:50 과 00:10 은 20분 차이
    assert suggest.time_similarity(datetime(2026, 9, 15, 23, 50), datetime(2026, 9, 16, 0, 10)) > 0.9


# ---------------------------------------------------------------- ① 지점명이 다른 사용처
def test_branch_difference_is_same_place(ledger4):
    ledger, (user, _), cats = ledger4
    now = clock.kst_now()
    add(None, ledger, user, cats['카페'], '스타벅스 광화문점', 4500, now - timedelta(days=6))
    db.session.commit()

    hit = suggest.suggest_categories(ledger.id, [{
        'key': 'q', 'tx_type': '지출', 'title': '스타벅스 여의도역점', 'amount': 4700,
        'when': now,
    }], cats['미분류'].id, now=now)['q']
    assert hit['category_id'] == cats['카페'].id
    assert hit['match']['title'] == '스타벅스 광화문점'
    assert hit['score'] >= suggest.MIN_SCORE


# ---------------------------------------------------------------- ② 금액대에 따라 갈림
def test_same_place_different_amount_split(ledger4):
    ledger, (user, _), cats = ledger4
    now = clock.kst_now()
    # 같은 상호, 같은 시간대이지만 소액은 카페, 고액은 선물로 적어 두었다
    add(None, ledger, user, cats['카페'], '스타벅스', 4500, now - timedelta(days=8))
    add(None, ledger, user, cats['선물'], '스타벅스', 45000, now - timedelta(days=9))
    db.session.commit()

    small = suggest.suggest_categories(ledger.id, [{
        'key': 's', 'tx_type': '지출', 'title': '스타벅스', 'amount': 4500, 'when': now,
    }], cats['미분류'].id, now=now)['s']
    big = suggest.suggest_categories(ledger.id, [{
        'key': 'b', 'tx_type': '지출', 'title': '스타벅스', 'amount': 45000, 'when': now,
    }], cats['미분류'].id, now=now)['b']
    assert small['category_id'] == cats['카페'].id
    assert big['category_id'] == cats['선물'].id


# ---------------------------------------------------------------- ③ 시간대에 따라 갈림
def test_same_place_different_time_split(ledger4):
    ledger, (user, _), cats = ledger4
    now = clock.kst_now()
    day = (now - timedelta(days=5)).replace(hour=12, minute=10, second=0, microsecond=0)
    night = day.replace(hour=23, minute=40)
    add(None, ledger, user, cats['외식'], 'GS25 역삼점', 4000, day)
    add(None, ledger, user, cats['간식'], 'GS25 역삼점', 4000, night)
    db.session.commit()

    lunch = suggest.suggest_categories(ledger.id, [{
        'key': 'l', 'tx_type': '지출', 'title': 'GS25 역삼점', 'amount': 4000,
        'when': day.replace(hour=12, minute=25),
    }], cats['미분류'].id, now=day.replace(hour=12, minute=30))['l']
    late = suggest.suggest_categories(ledger.id, [{
        'key': 'n', 'tx_type': '지출', 'title': 'GS25 역삼점', 'amount': 4000,
        'when': night.replace(hour=23, minute=50),
    }], cats['미분류'].id, now=night.replace(hour=23, minute=55))['n']
    assert lunch['category_id'] == cats['외식'].id
    assert late['category_id'] == cats['간식'].id


def test_unknown_place_is_not_suggested(ledger4):
    ledger, (user, _), cats = ledger4
    now = clock.kst_now()
    add(None, ledger, user, cats['카페'], '스타벅스', 4500, now - timedelta(days=3))
    db.session.commit()
    hit = suggest.suggest_categories(ledger.id, [{
        'key': 'x', 'tx_type': '지출', 'title': '처음보는가게', 'amount': 4500, 'when': now,
    }], cats['미분류'].id, now=now)['x']
    assert hit['category_id'] is None


def test_uncategorized_and_income_are_never_suggested(ledger4):
    ledger, (user, _), cats = ledger4
    now = clock.kst_now()
    add(None, ledger, user, cats['미분류'], '스타벅스', 4500, now - timedelta(days=3))
    db.session.commit()
    assert suggest.suggest_category(ledger.id, '지출', '스타벅스', 4500,
                                    cats['미분류'].id, when=now, now=now) is None
    # 수입은 자동 분류 대상이 아니다
    assert suggest.suggest_category(ledger.id, '수입', '스타벅스', 4500,
                                    cats['미분류'].id, when=now, now=now) is None


# ---------------------------------------------------------------- 배치(쿼리 수 고정)
def _query_count(app, fn):
    queries = []
    listener = lambda conn, cursor, stmt, params, ctx, many: queries.append(stmt)
    event.listen(db.engine, 'before_cursor_execute', listener)
    try:
        fn()
    finally:
        event.remove(db.engine, 'before_cursor_execute', listener)
    return len(queries)


def test_suggested_categories_batch_uses_one_query(make_ledger, app):
    ledger, (user, _), cats = make_ledger()
    now = clock.kst_now()
    add(None, ledger, user, cats['외식'], '점심', 12000, now - timedelta(days=4))
    db.session.commit()
    items = [DetectedTx(user_id=user.id, source_app='p', source_label='문자', raw_text=f'r{i}',
                        tx_type='지출', amount=12000, title='점심', datetime_val=now, created_at=now)
             for i in range(30)]
    db.session.add_all(items)
    db.session.commit()

    # 실제 호출과 같이 DB 에서 읽어 온 행을 넘긴다 (세션에 만든 객체는 값 접근마다 다시 읽는다)
    suggested_category_ids(ledger.id, DetectedTx.query.limit(1).all(), cats['미분류'].id)  # 세션 예열
    counts = []
    for n in (3, 30):
        batch = DetectedTx.query.order_by(DetectedTx.id).limit(n).all()
        counts.append(_query_count(app, lambda: suggested_category_ids(ledger.id, batch, cats['미분류'].id)))
    assert counts[0] == counts[1] == 1, counts
    assert suggested_category_ids(ledger.id, items[:3], cats['미분류'].id) == {items[0].id: cats['외식'].id,
                                                                              items[1].id: cats['외식'].id,
                                                                              items[2].id: cats['외식'].id}


def test_detected_list_and_notifications_keep_query_count(make_ledger, client_for, app):
    ledger, (user, _), cats = make_ledger()
    c = client_for(user)
    now = clock.kst_now()
    add(None, ledger, user, cats['카페'], '커피', 4000, now - timedelta(days=2))
    api_counts, page_counts = [], []
    for n in (4, 24):
        DetectedTx.query.delete()
        for i in range(n):
            db.session.add(DetectedTx(user_id=user.id, source_app='p', source_label='문자', raw_text=f'r{i}',
                                      tx_type='지출', amount=4000, title='커피',
                                      datetime_val=now, created_at=now))
        db.session.commit()
        api_counts.append(_query_count(app, lambda: c.get('/api/detected').status_code))
        page_counts.append(_query_count(app, lambda: c.get('/notifications').status_code))
    # 감지 내역이 4건이든 24건이든 요청당 쿼리 수는 그대로여야 한다
    assert len(set(api_counts)) == 1 and len(set(page_counts)) == 1, (api_counts, page_counts)


# ---------------------------------------------------------------- 화면 API
def test_category_suggest_api_accepts_amount_and_time(make_ledger, client_for):
    ledger, (user, _), cats = make_ledger()
    c = client_for(user)
    now = clock.kst_now()
    day = (now - timedelta(days=3)).strftime('%Y-%m-%d')
    add(None, ledger, user, cats['카페'], '스타벅스 광화문점', 4500,
        datetime(*(int(x) for x in day.split('-')), 12, 10))
    db.session.commit()

    res = c.get(f'/api/category_suggest?title=스타벅스여의도역점&tx_type=지출&amount=4,600&date={day}&time=12:20').get_json()
    assert res['matched_id'] == cats['카페'].id
    assert res['matched']['title'] == '스타벅스 광화문점'
    # 금액·결제시각이 없어도(예전 화면) 이름만으로 추천한다
    legacy = c.get('/api/category_suggest?title=스타벅스 강남점&tx_type=지출&amount=4500').get_json()
    assert legacy['matched_id'] == cats['카페'].id
    assert legacy['items'][0]['id'] == cats['카페'].id
