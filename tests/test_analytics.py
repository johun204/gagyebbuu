from datetime import datetime

from analytics import (month_context, cumulative_by_day, budget_status, fold_top, weekday_average,
                       shift_month, home_data, analysis_data)
from models import db, Transaction


def _tx(ledger, user, cat, day, amount, month=9, tx_type='지출', transactor=None, title='t', **kw):
    t = Transaction(ledger_id=ledger.id, user_id=user.id, tx_type=tx_type, transactor=transactor or user.nickname,
                    transactor_user_id=None if transactor == '함께' else user.id, title=title, amount=amount,
                    category_id=cat.id, datetime_val=datetime(2026, month, day, 12, 0), **kw)
    db.session.add(t)
    return t


def test_month_context():
    today = datetime(2026, 9, 10)
    assert month_context(2026, 9, today) == {'days_in_month': 30, 'is_current': True, 'is_future': False, 'elapsed': 10}
    assert month_context(2026, 8, today)['elapsed'] == 31
    assert month_context(2026, 10, today)['elapsed'] == 0
    assert shift_month(2026, 1, -1) == (2025, 12) and shift_month(2026, 11, 3) == (2027, 2)


def test_budget_status_pace_and_daily_allowance():
    ctx = {'days_in_month': 30, 'is_current': True, 'is_future': False, 'elapsed': 10}
    b = budget_status(300000, 150000, ctx)
    assert b['used_pct'] == 50.0 and b['pace_pct'] == 33.3
    assert b['days_left'] == 21 and b['per_day'] == 150000 // 21
    assert b['projected'] == 450000
    assert budget_status(0, 1000, ctx) is None
    over = budget_status(100000, 120000, ctx)
    assert over['remaining'] == -20000 and over['per_day'] == 0


def test_cumulative_and_fold():
    class T:
        def __init__(self, d, a): self.datetime_val, self.amount, self.tx_type = datetime(2026, 9, d), a, '지출'
    assert cumulative_by_day([T(1, 100), T(3, 50)], 5, upto=3) == [100, 100, 150, None, None]
    rows = [{'id': i, 'name': str(i), 'color': '#000', 'amount': 10 - i, 'share': 10.0, 'prev_amount': 0, 'change_pct': None} for i in range(8)]
    folded = fold_top(rows, 5)
    assert len(folded) == 6 and folded[-1]['name'] == '기타 3개' and folded[-1]['amount'] == 5 + 4 + 3


def test_weekday_average_counts_only_elapsed_days():
    class T:
        def __init__(self, d, a): self.datetime_val, self.amount, self.tx_type = datetime(2026, 9, d), a, '지출'
    # 2026-09-07 월요일, 09-14 월요일
    w = weekday_average([T(7, 10000), T(14, 20000), T(20, 99999)], 2026, 9, 14)
    assert w[0]['label'] == '월' and w[0]['days'] == 2 and w[0]['average'] == 15000
    assert sum(x['total'] for x in w) == 30000  # 15일 이후 내역은 제외


def test_home_data_respects_flags_and_compares_same_period(make_ledger):
    ledger, (a, b), cats = make_ledger()
    ledger.monthly_budget = 200000
    _tx(ledger, a, cats['외식'], 2, 50000)
    _tx(ledger, b, cats['카페'], 5, 10000)
    _tx(ledger, a, cats['외식'], 8, 30000, transactor='함께')
    _tx(ledger, a, cats['외식'], 9, 70000, exclude_budget=True)       # 예산/총액에서 빠짐, 분석엔 포함
    _tx(ledger, a, cats['카페'], 9, 90000, exclude_analysis=True)     # 분석에서 빠짐, 총액엔 포함
    _tx(ledger, a, cats['외식'], 3, 1000000, tx_type='수입', title='월급')
    _tx(ledger, a, cats['외식'], 4, 20000, month=8)                     # 지난달 같은 기간 (1~10일)
    _tx(ledger, a, cats['외식'], 25, 999999, month=8)                   # 지난달이지만 비교 기간 밖
    db.session.commit()

    d = home_data(ledger, 2026, 9, today=datetime(2026, 9, 10))
    assert d['expense'] == 50000 + 10000 + 30000 + 90000
    assert d['income'] == 1000000
    assert d['prev_expense_same'] == 20000
    assert d['budget']['spent'] == d['expense'] and d['budget']['days_left'] == 21
    cats_by_name = {c['name']: c for c in d['categories']}
    assert cats_by_name['외식']['amount'] == 50000 + 30000 + 70000
    assert cats_by_name['외식']['prev_amount'] == 20000
    assert cats_by_name['카페']['amount'] == 10000
    people = {p['name']: p['amount'] for p in d['people']}
    assert people == {'철수': 50000 + 90000, '영희': 10000, '함께': 30000}
    assert [p['name'] for p in d['people']] == ['철수', '영희', '함께']    # 순서 고정
    assert d['pace']['current'][9] == d['expense'] and d['pace']['current'][10] is None
    assert len(d['recent']) == 5
    assert any('예산' in i['text'] for i in d['insights'])


def test_analysis_data_trend_and_places(make_ledger):
    ledger, (a, _), cats = make_ledger()
    for mth, amt in [(4, 100000), (7, 50000), (9, 80000)]:
        _tx(ledger, a, cats['외식'], 1, amt, month=mth, title='김밥천국')
    _tx(ledger, a, cats['카페'], 2, 4500, title='스타벅스')
    _tx(ledger, a, cats['카페'], 3, 4500, title='스타벅스')
    db.session.commit()
    d = analysis_data(ledger, 2026, 9, today=datetime(2026, 9, 30))
    assert [t['label'] for t in d['trend']] == ['4월', '5월', '6월', '7월', '8월', '9월']
    assert [t['expense'] for t in d['trend']] == [100000, 0, 0, 50000, 0, 89000]
    assert d['trend_avg'] == 75000
    assert d['places'][0] == {'title': '스타벅스', 'count': 2, 'amount': 9000}
    assert d['top_expenses'][0]['amount'] == 80000


def test_new_pages_and_apis(make_ledger, client_for):
    _, (a, _), _ = make_ledger()
    c = client_for(a)
    assert c.get('/analysis').status_code == 200
    assert c.get('/api/analysis_data?year=2026&month=9').status_code == 200
    assert c.get('/api/analysis_data?year=2026&month=13').status_code == 400
    assert c.get('/transactions?category_id=999999&tx_type=지출').status_code == 200


# ---------------------------------------------------------------- 소비 추적 고도화
def _tx_at(ledger, user, cat, y, m, d, hh, mm, amount, title='t', tx_type='지출', **kw):
    t = Transaction(ledger_id=ledger.id, user_id=user.id, tx_type=tx_type, transactor=user.nickname,
                    transactor_user_id=user.id, title=title, amount=amount, category_id=cat.id,
                    datetime_val=datetime(y, m, d, hh, mm), **kw)
    db.session.add(t)
    return t


def test_spending_pace_current_past_and_future(make_ledger):
    ledger, (a, _), cats = make_ledger()
    ledger.monthly_budget = 300000
    for d, amt in [(2, 50000), (5, 50000), (9, 50000)]:
        _tx_at(ledger, a, cats['외식'], 2026, 9, d, 12, 0, amt)
    _tx_at(ledger, a, cats['외식'], 2026, 8, 3, 12, 0, 60000)   # 지난달 같은 기간
    _tx_at(ledger, a, cats['외식'], 2026, 8, 3, 12, 0, 60000)
    db.session.commit()

    d = analysis_data(ledger, 2026, 9, today=datetime(2026, 9, 10))
    p = d['pace']
    assert p['days_counted'] == 10 and p['daily_avg'] == 15000      # 150,000 / 10일
    assert p['projected'] == 15000 * 30                              # 월말 예상
    assert p['projected_budget_room'] == 300000 - 450000             # 예산 대비 초과 예상
    assert p['prev_amount'] == 120000 and p['diff'] == 30000
    assert p['diff_pct'] == 25
    assert p['days_left'] == 21

    # 지난 달: 한 달 전체 기준, 예상=실제
    past = analysis_data(ledger, 2026, 8, today=datetime(2026, 9, 10))['pace']
    assert past['days_counted'] == 31 and past['projected'] == past['spent'] and past['days_left'] is None
    # 아직 오지 않은 달: 페이스 없음
    future = analysis_data(ledger, 2026, 10, today=datetime(2026, 9, 10))['pace']
    assert future['projected'] is None and future['daily_avg'] == 0 and future['has_data'] is False


def test_weekday_weekend_and_time_of_day(make_ledger):
    ledger, (a, _), cats = make_ledger()
    # 2026-09-07(월) ~ 09-13(일). 평일 12:00 결제, 주말 19:00 결제
    _tx_at(ledger, a, cats['외식'], 2026, 9, 7, 12, 0, 10000)
    _tx_at(ledger, a, cats['카페'], 2026, 9, 8, 7, 30, 5000)
    _tx_at(ledger, a, cats['외식'], 2026, 9, 12, 19, 0, 40000)   # 토
    _tx_at(ledger, a, cats['외식'], 2026, 9, 13, 23, 30, 20000)  # 일 저녁(17~24시)
    db.session.commit()
    d = analysis_data(ledger, 2026, 9, today=datetime(2026, 9, 13))

    ww = d['weekday_weekend']
    assert ww['weekday']['count'] == 2 and ww['weekday']['amount'] == 15000
    assert ww['weekend']['count'] == 2 and ww['weekend']['amount'] == 60000
    # 9/1~9/13 중 평일 9일(1~4, 7~11), 주말 4일(5,6,12,13)
    assert ww['weekday']['days'] == 9 and ww['weekend']['days'] == 4
    assert ww['weekday']['per_day'] == round(15000 / 9) and ww['weekend']['per_day'] == 15000
    assert ww['busier'] == '주말' and ww['ratio'] == round(15000 / round(15000 / 9), 2)

    tod = {r['key']: r for r in d['time_of_day']['rows']}
    assert tod['morning']['amount'] == 5000 and tod['morning']['count'] == 1
    assert tod['afternoon']['amount'] == 10000
    assert tod['evening']['amount'] == 60000 and tod['evening']['count'] == 2   # 19:00 + 23:30
    assert 'night' not in tod
    assert d['time_of_day']['top'] == '저녁'
    assert sum(r['share'] for r in d['time_of_day']['rows']) == 100.0


def test_category_delta_and_movers(make_ledger):
    ledger, (a, _), cats = make_ledger()
    _tx_at(ledger, a, cats['외식'], 2026, 9, 2, 12, 0, 80000)
    _tx_at(ledger, a, cats['카페'], 2026, 9, 3, 12, 0, 20000)
    _tx_at(ledger, a, cats['외식'], 2026, 8, 2, 12, 0, 30000)
    _tx_at(ledger, a, cats['카페'], 2026, 8, 3, 12, 0, 50000)
    db.session.commit()
    d = analysis_data(ledger, 2026, 9, today=datetime(2026, 9, 30))
    rows = {c['name']: c for c in d['categories']}
    assert rows['외식']['delta'] == 50000 and rows['외식']['delta_pct'] == round(50000 / 30000 * 100)
    assert rows['카페']['delta'] == -30000 and rows['카페']['delta_pct'] == -60
    assert d['movers']['up']['name'] == '외식' and d['movers']['up']['delta'] == 50000
    assert d['movers']['down']['name'] == '카페' and d['movers']['down']['delta'] == -30000


def test_recurring_places_finds_subscription_and_regular(make_ledger):
    ledger, (a, _), cats = make_ledger()
    # 매달 같은 금액·같은 날 → 정기(구독) 후보
    for mth in (7, 8, 9):
        _tx_at(ledger, a, cats['카페'], 2026, mth, 5, 9, 0, 9900, title='넷플릭스')
    # 한 달에 세 번 → 단골 후보 (지점명이 달라도 같은 가게로 묶인다)
    _tx_at(ledger, a, cats['외식'], 2026, 8, 3, 12, 0, 9000, title='김밥천국 강남점')
    _tx_at(ledger, a, cats['외식'], 2026, 8, 12, 12, 0, 9500, title='김밥천국 역삼점')
    _tx_at(ledger, a, cats['외식'], 2026, 8, 21, 12, 0, 8500, title='김밥천국')
    # 한 번만 쓴 곳은 나오지 않는다
    _tx_at(ledger, a, cats['카페'], 2026, 8, 20, 12, 0, 3000, title='한번만')
    db.session.commit()

    d = analysis_data(ledger, 2026, 9, today=datetime(2026, 9, 30))
    rec = {r['title']: r for r in d['recurring']}
    assert rec['넷플릭스']['kind'] == '정기' and rec['넷플릭스']['count'] == 3
    assert rec['넷플릭스']['months'] == 3 and rec['넷플릭스']['interval_days'] == 31
    regular = [r for r in d['recurring'] if r['kind'] == '단골']
    assert regular and regular[0]['count'] == 3 and '김밥천국' in regular[0]['title']
    assert '한번만' not in rec


def test_pace_ignores_future_dated_entries_of_current_month(make_ledger):
    """이번 달 페이스는 오늘까지 쓴 금액 기준 — 미래 날짜로 미리 넣은 내역은 빼고 계산한다."""
    ledger, (a, _), cats = make_ledger()
    _tx_at(ledger, a, cats['외식'], 2026, 9, 3, 12, 0, 60000)
    _tx_at(ledger, a, cats['외식'], 2026, 9, 25, 12, 0, 900000)   # 아직 오지 않은 날짜
    db.session.commit()
    d = analysis_data(ledger, 2026, 9, today=datetime(2026, 9, 10))
    assert d['expense'] == 960000                      # 이 달 총액에는 들어간다
    assert d['pace']['spent'] == 60000                 # 페이스 계산에서는 빠진다
    assert d['pace']['daily_avg'] == 6000
    assert d['pace']['projected'] == 6000 * 30
    home = home_data(ledger, 2026, 9, today=datetime(2026, 9, 10))
    assert home['has_future'] is True
    assert home['spending']['daily_avg'] == 6000

    # 미래 내역이 없는 달은 그대로
    _tx_at(ledger, a, cats['외식'], 2026, 8, 3, 12, 0, 30000)
    db.session.commit()
    past = home_data(ledger, 2026, 8, today=datetime(2026, 9, 10))
    assert past['has_future'] is False
