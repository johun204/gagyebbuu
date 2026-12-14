"""홈 대시보드 / 분석 화면용 집계.

내역 플래그의 의미는 그대로 지킨다.
  - 예산에서만 제외(exclude_budget): 총수입/총지출, 예산 진행률, 사람별 분담에서 빠진다.
  - 지출분석 제외(exclude_analysis): 카테고리/추이/요일/자주 쓴 곳 등 분석에서 빠진다.

DB 조회는 fetch_txs 한 곳에서만 하고, 나머지는 내역 목록을 받아 계산하는 순수 함수라 테스트하기 쉽다.
"""
from calendar import monthrange
from collections import defaultdict
from datetime import datetime
from statistics import median

from sqlalchemy.orm import joinedload

from models import Category, Transaction
from helpers import (month_range, norm_color, serialize_tx, TransactorInfo,
                     UNCATEGORIZED, TOGETHER, FALLBACK_COLOR)
from suggest import core_name

EXPENSE, INCOME = '지출', '수입'
WEEKDAYS = ['월', '화', '수', '목', '금', '토', '일']
TOP_CATEGORIES = 5          # 홈 카테고리 목록 개수 (나머지는 '기타'로 묶음)
TREND_MONTHS = 6
# 시간대 구간 (계획서 기준): 아침 05~11시, 점심/오후 11~17시, 저녁 17~22시, 심야 22~05시
TIME_BUCKETS = [
    {'key': 'morning', 'label': '아침', 'range': '05–11시'},
    {'key': 'afternoon', 'label': '점심·오후', 'range': '11–17시'},
    {'key': 'evening', 'label': '저녁', 'range': '17–22시'},
    {'key': 'night', 'label': '심야', 'range': '22–05시'},
]
RECUR_MONTHS = 3            # 반복/단골 지출을 찾는 최근 개월 수


# ------------------------------------------------------------------ 기본 도구

def prev_month(y, m):
    return (y - 1, 12) if m == 1 else (y, m - 1)


def shift_month(y, m, delta):
    idx = y * 12 + (m - 1) + delta
    return idx // 12, idx % 12 + 1


def fetch_txs(ledger_id, start, end):
    return Transaction.query.options(joinedload(Transaction.category)).filter(
        Transaction.ledger_id == ledger_id,
        Transaction.datetime_val >= start,
        Transaction.datetime_val < end,
    ).order_by(Transaction.datetime_val.desc(), Transaction.id.desc()).all()


def won(n):
    return f"{int(round(n)):,}원"


def _expense(txs):
    return sum(t.amount for t in txs if t.tx_type == EXPENSE)


def _income(txs):
    return sum(t.amount for t in txs if t.tx_type == INCOME)


def _budget_txs(txs):
    return [t for t in txs if not t.exclude_budget]


def _analysis_txs(txs):
    return [t for t in txs if not t.exclude_analysis]


def _upto_day(txs, day):
    return [t for t in txs if t.datetime_val.day <= day]


def month_context(y, m, today):
    """선택한 달이 이번 달/지난 달/미래인지와 '지나간 날 수'."""
    dim = monthrange(y, m)[1]
    cur = (today.year, today.month)
    if (y, m) == cur:
        return {'days_in_month': dim, 'is_current': True, 'is_future': False, 'elapsed': today.day}
    if (y, m) > cur:
        return {'days_in_month': dim, 'is_current': False, 'is_future': True, 'elapsed': 0}
    return {'days_in_month': dim, 'is_current': False, 'is_future': False, 'elapsed': dim}


def _pct_change(cur, prev):
    if prev <= 0:
        return None
    return round((cur - prev) / prev * 100)


# ------------------------------------------------------------------ 계산 함수

def cumulative_by_day(txs, days, upto=None):
    """일별 누적 지출. upto 이후 날짜는 None (아직 오지 않은 날)."""
    daily = [0] * days
    for t in txs:
        if t.tx_type == EXPENSE:
            daily[t.datetime_val.day - 1] += t.amount
    out, acc = [], 0
    for i, v in enumerate(daily):
        acc += v
        out.append(acc if upto is None or i < upto else None)
    return out


def category_breakdown(txs, prev_txs, categories):
    """분석 대상 지출의 카테고리별 합계 (지난달 비교 포함), 금액 큰 순."""
    by_id = {c.id: c for c in categories}
    cur, prev = defaultdict(int), defaultdict(int)
    for t in txs:
        if t.tx_type == EXPENSE:
            cur[t.category_id] += t.amount
    for t in prev_txs:
        if t.tx_type == EXPENSE:
            prev[t.category_id] += t.amount
    total = sum(cur.values())
    rows = []
    for cid, amount in cur.items():
        c = by_id.get(cid)
        prev_amount = prev.get(cid, 0)
        pct = _pct_change(amount, prev_amount)
        rows.append({
            'id': cid,
            'name': c.name if c else UNCATEGORIZED,
            'color': norm_color(c.color if c else None),
            'amount': amount,
            'share': round(amount / total * 100, 1) if total else 0,
            'prev_amount': prev_amount,
            'delta': amount - prev_amount,
            'delta_pct': pct,
            'change_pct': pct,
        })
    rows.sort(key=lambda r: (-r['amount'], r['name']))
    return rows, total


def fold_top(rows, n=TOP_CATEGORIES):
    """상위 n개 + 나머지는 '기타' 한 줄로 (색이 8개를 넘지 않도록)."""
    if len(rows) <= n:
        return rows
    rest = rows[n:]
    other = {
        'id': None, 'name': f'기타 {len(rest)}개', 'color': FALLBACK_COLOR,
        'amount': sum(r['amount'] for r in rest),
        'share': round(sum(r['share'] for r in rest), 1),
        'prev_amount': sum(r['prev_amount'] for r in rest),
        'delta': sum(r.get('delta', 0) for r in rest), 'delta_pct': None, 'change_pct': None,
    }
    return rows[:n] + [other]


def person_split(txs, tinfo):
    """사람별(+함께) 지출. 색은 각자 고른 색."""
    sums, colors = defaultdict(int), {}
    for t in txs:
        if t.tx_type == EXPENSE:
            k = tinfo.key(t)
            sums[k] += t.amount
            colors.setdefault(k, tinfo.color(t))
    total = sum(sums.values())
    # 현재 참여자 -> 함께 -> 그 외 순서로 고정 (색이 순위에 따라 바뀌지 않게)
    order = [u.nickname for u in sorted(tinfo.ledger.users, key=lambda u: u.id)] + [TOGETHER]
    keys = [k for k in order if k in sums] + sorted(k for k in sums if k not in order)
    return [{'name': k, 'amount': sums[k], 'color': colors[k],
             'share': round(sums[k] / total * 100, 1) if total else 0} for k in keys], total


def weekday_average(txs, y, m, elapsed):
    """요일별 하루 평균 지출 (이번 달 지나간 날 기준)."""
    sums = [0] * 7
    counts = [0] * 7
    for d in range(1, elapsed + 1):
        counts[datetime(y, m, d).weekday()] += 1
    for t in txs:
        if t.tx_type == EXPENSE and t.datetime_val.day <= elapsed:
            sums[t.datetime_val.weekday()] += t.amount
    return [{'label': WEEKDAYS[i], 'total': sums[i], 'days': counts[i],
             'average': round(sums[i] / counts[i]) if counts[i] else 0} for i in range(7)]


def frequent_places(txs, n=5):
    groups = defaultdict(lambda: {'count': 0, 'amount': 0})
    for t in txs:
        if t.tx_type == EXPENSE and t.title:
            g = groups[t.title]
            g['count'] += 1
            g['amount'] += t.amount
    rows = [{'title': k, **v} for k, v in groups.items()]
    rows.sort(key=lambda r: (-r['count'], -r['amount'], r['title']))
    return rows[:n]


def budget_status(budget, spent, ctx):
    """예산 진행 상황과 남은 기간 하루 권장액, 월말 예상."""
    if not budget:
        return None
    dim, elapsed = ctx['days_in_month'], ctx['elapsed']
    remaining = budget - spent
    out = {
        'budget': budget, 'spent': spent, 'remaining': remaining,
        'used_pct': round(spent / budget * 100, 1),
        'pace_pct': None, 'per_day': None, 'days_left': None, 'projected': None,
        'daily_avg': round(spent / elapsed) if elapsed else 0,
        # 화면이 지난 달/이번 달/아직 오지 않은 달을 구분해 문구를 골라 쓴 수 있게 함께 넘긴다
        'is_current': ctx['is_current'], 'is_future': ctx['is_future'],
    }
    if ctx['is_current']:
        days_left = dim - elapsed + 1  # 오늘 포함
        out['pace_pct'] = round(elapsed / dim * 100, 1)
        out['days_left'] = days_left
        out['per_day'] = max(remaining, 0) // days_left if days_left else 0
        if elapsed >= 1:
            out['projected'] = round(spent / elapsed * dim)
    elif not ctx['is_future']:
        out['daily_avg'] = round(spent / dim) if dim else 0
    return out


def spending_pace(txs, prev_txs, ctx, budget=0):
    """소비 페이스: 일 평균, 월말 예상 지출, 예산 대비 여유/초과, 전월 같은 기간 대비 증감.

    txs: 선택한 달의 예산 기준 지출, prev_txs: 지난 달 같은 날짜(1~elapsed일) 내역.
    이번 달이면 지나온 날까지, 지난 달이면 한 달 전체, 아직 오지 않은 달이면 0으로 센다.
    """
    dim, elapsed = ctx['days_in_month'], ctx['elapsed']
    # 이번 달 페이스는 '오늘까지' 쓴 금액으로 낸다 (미래 날짜로 미리 넣어 둔 내역은 빼고)
    scope = _upto_day(txs, elapsed) if ctx['is_current'] else txs
    spent, prev = _expense(scope), _expense(prev_txs)
    days = elapsed if ctx['is_current'] else (0 if ctx['is_future'] else dim)
    daily_avg = round(spent / days) if days else 0
    # 지난 달은 이미 끝난 달이라 '예상'이 곧 실제 지출이다 (반올림 오차가 생기지 않게 그대로 쓴다)
    projected = (round(daily_avg * dim) if ctx['is_current'] else spent) if days else None
    days_left = (dim - elapsed + 1) if ctx['is_current'] else None
    return {
        'spent': spent, 'elapsed': elapsed, 'days_in_month': dim, 'days_counted': days,
        'daily_avg': daily_avg, 'projected': projected, 'days_left': days_left,
        'budget': budget or 0,
        'projected_budget_room': (budget - projected) if (budget and projected is not None) else None,
        'prev_amount': prev, 'prev_daily_avg': round(prev / days) if days else 0,
        'diff': spent - prev, 'diff_pct': _pct_change(spent, prev),
        'is_current': ctx['is_current'], 'is_future': ctx['is_future'], 'has_data': spent > 0,
        'compare_label': '지난달 같은 기간' if ctx['is_current'] else '지난달',
    }


def category_movers(rows, min_delta=10000):
    """전월 대비 가장 많이 늘어난/줄어든 분류 하나씩 (인사이트·요약 문구용). 없으면 None."""
    named = [r for r in rows if r['id'] is not None]

    def fmt(r):
        return {'name': r['name'], 'delta': r['delta'], 'delta_pct': r['delta_pct'],
                'amount': r['amount'], 'prev_amount': r['prev_amount']}

    ups = [r for r in named if r['delta'] >= min_delta]
    downs = [r for r in named if r['delta'] <= -min_delta]
    up = max(ups, key=lambda r: r['delta']) if ups else None
    down = max(downs, key=lambda r: -r['delta']) if downs else None
    return {'up': fmt(up) if up else None, 'down': fmt(down) if down else None}


def weekday_weekend(txs, y, m, elapsed):
    """평일/주말 소비 비교 (지나온 날 기준). 건당·일평균·비중."""
    sums, counts, days = defaultdict(int), defaultdict(int), defaultdict(int)
    for d in range(1, max(elapsed, 0) + 1):
        days['weekend' if datetime(y, m, d).weekday() >= 5 else 'weekday'] += 1
    for t in txs:
        if t.tx_type == EXPENSE and t.datetime_val.day <= elapsed:
            k = 'weekend' if t.datetime_val.weekday() >= 5 else 'weekday'
            sums[k] += t.amount
            counts[k] += 1
    total = sum(sums.values())
    out = {}
    for k, label in (('weekday', '평일'), ('weekend', '주말')):
        out[k] = {
            'label': label, 'days': days[k], 'amount': sums[k], 'count': counts[k],
            'per_day': round(sums[k] / days[k]) if days[k] else 0,
            'per_tx': round(sums[k] / counts[k]) if counts[k] else 0,
            'share': round(sums[k] / total * 100, 1) if total else 0,
        }
    wk, we = out['weekday'], out['weekend']
    out['ratio'] = round(we['per_day'] / wk['per_day'], 2) if wk['per_day'] else None
    out['busier'] = ('주말' if out['ratio'] and out['ratio'] > 1 else '평일') if total else None
    return out


def _bucket(hour):
    if 5 <= hour < 11:
        return 'morning'
    if 11 <= hour < 17:
        return 'afternoon'
    if 17 <= hour < 22:
        return 'evening'
    return 'night'


def time_of_day(txs, prev_txs=None):
    """시간대별 지출 비중·건수 (아침/점심·오후/저녁/심야). 지난달 같은 기간 비교 포함."""
    cur = {b['key']: {'amount': 0, 'count': 0} for b in TIME_BUCKETS}
    prev = {b['key']: 0 for b in TIME_BUCKETS}
    for t in txs:
        if t.tx_type == EXPENSE:
            g = cur[_bucket(t.datetime_val.hour)]
            g['amount'] += t.amount
            g['count'] += 1
    for t in (prev_txs or []):
        if t.tx_type == EXPENSE:
            prev[_bucket(t.datetime_val.hour)] += t.amount
    total = sum(g['amount'] for g in cur.values())
    rows = []
    for b in TIME_BUCKETS:
        g = cur[b['key']]
        rows.append({
            **b, 'amount': g['amount'], 'count': g['count'],
            'share': round(g['amount'] / total * 100, 1) if total else 0,
            'avg': round(g['amount'] / g['count']) if g['count'] else 0,
            'prev_amount': prev[b['key']],
            'delta': g['amount'] - prev[b['key']],
        })
    top = max(rows, key=lambda r: r['amount']) if total else None
    return {'rows': rows, 'total': total, 'count': sum(g['count'] for g in cur.values()),
            'top': top['label'] if top and top['amount'] else None}


def recurring_places(txs, cat_name, limit=6):
    """최근 몇 달 동안 반복된 사용처 — 구독·정기 결제 후보와 단골 후보.

    지점명만 다른 같은 상호는 하나로 묶는다 (suggest.core_name).
      - '정기': 2개 이상의 달에 같은 금액(±10%)으로 25~35일 간격 반복 (구독/정기 결제)
      - '단골': 같은 기간에 3회 이상 결제 (반복 구매)
    """
    groups = defaultdict(list)
    for t in txs:
        if t.tx_type == EXPENSE and t.title:
            groups[(core_name(t.title), t.category_id)].append(t)

    rows = []
    for (key, cat_id), items in groups.items():
        if not key or len(items) < 2:
            continue
        items.sort(key=lambda t: t.datetime_val)
        amounts = [t.amount for t in items]
        avg = sum(amounts) / len(amounts)
        spread = (max(amounts) - min(amounts)) / avg if avg else 1
        months = {(t.datetime_val.year, t.datetime_val.month) for t in items}
        gaps = [(b.datetime_val - a.datetime_val).days for a, b in zip(items, items[1:])]
        gap = median(gaps) if gaps else None
        if len(items) >= 2 and len(months) >= 2 and spread <= 0.1 and gap and 25 <= gap <= 35:
            kind = '정기'
        elif len(items) >= 3:
            kind = '단골'
        else:
            continue
        titles = defaultdict(int)
        for t in items:
            titles[t.title] += 1
        title = max(titles.items(), key=lambda kv: (kv[1], kv[0]))[0]
        rows.append({
            'title': title, 'category': cat_name.get(cat_id, UNCATEGORIZED),
            'count': len(items), 'total': sum(amounts), 'avg': round(avg),
            'months': len(months), 'interval_days': round(gap) if gap else None,
            'kind': kind, 'last_date': items[-1].datetime_val.strftime('%m.%d'),
            'same_amount': spread <= 0.1,
        })
    # 구독·정기 결제 후보를 먼저 (계획서가 강조한 순서), 그다음 자주 쓴 곳 순
    rows.sort(key=lambda r: (0 if r['kind'] == '정기' else 1, -r['count'], -r['total']))
    return rows[:limit]


def category_budgets(categories, budget_txs):
    spent = defaultdict(int)
    for t in budget_txs:
        if t.tx_type == EXPENSE:
            spent[t.category_id] += t.amount
    rows = []
    for c in categories:
        if c.name != UNCATEGORIZED and (c.budget or 0) > 0:
            s = spent.get(c.id, 0)
            rows.append({'id': c.id, 'name': c.name, 'color': norm_color(c.color), 'budget': c.budget,
                         'spent': s, 'used_pct': round(s / c.budget * 100, 1)})
    rows.sort(key=lambda r: -r['used_pct'])
    return rows


def build_insights(ctx, budget, cats, cat_budgets, weekdays, biggest):
    """화면 상단에 보여줄 한 줄 인사이트 (중요한 것 우선, 최대 3개).
    level: critical(초과) / warning(주의) / good(잘하고 있음) / info(참고) — 색만이 아니라 아이콘+문구로 전달."""
    out = []
    if budget:
        # 예산 초과 자체는 홈 상단 예산 카드가 이미 보여주므로 여기서는 '앞으로의 예상'만 알려준다.
        if budget['spent'] > budget['budget']:
            pass
        elif ctx['is_current'] and ctx['elapsed'] >= 3 and budget['projected']:
            over = budget['projected'] - budget['budget']
            if over > 0:
                out.append(('warning', f"지금 속도면 월말에 예산보다 {won(over)} 더 쓰게 돼요."))
            else:
                out.append(('good', f"지금 속도면 예산 안에서 마무리할 수 있어요. (예상 {won(budget['projected'])})"))
    over_cats = [c for c in cat_budgets if c['spent'] > c['budget']]
    if over_cats:
        c = over_cats[0]
        more = f" 외 {len(over_cats) - 1}개" if len(over_cats) > 1 else ''
        out.append(('critical', f"'{c['name']}'{more} 분류 예산을 초과했어요. ({c['used_pct']:.0f}%)"))

    period = '지난달 같은 기간' if ctx['is_current'] else '지난달'
    ups = [c for c in cats if c['id'] and c['change_pct'] is not None and c['change_pct'] >= 20
           and c['amount'] - c['prev_amount'] >= 30000]
    if ups:
        c = max(ups, key=lambda r: r['amount'] - r['prev_amount'])
        # 배수로 커진 경우(예: 4,956%)는 숫자보다 금액이 읽기 쉽다
        how = f"{c['change_pct']}% 늘었어요" if c['change_pct'] < 1000 else "크게 늘었어요"
        out.append(('warning', f"'{c['name']}' 지출이 {period}보다 {how}. (+{won(c['amount'] - c['prev_amount'])})"))
    downs = [c for c in cats if c['id'] and c['change_pct'] is not None and c['change_pct'] <= -20
             and c['prev_amount'] - c['amount'] >= 30000]
    if downs:
        c = max(downs, key=lambda r: r['prev_amount'] - r['amount'])
        out.append(('good', f"'{c['name']}' 지출이 {period}보다 {abs(c['change_pct'])}% 줄었어요. (-{won(c['prev_amount'] - c['amount'])})"))

    wk = [w for w in weekdays[:5] if w['days']]
    we = [w for w in weekdays[5:] if w['days']]
    if wk and we:
        wk_avg = sum(w['total'] for w in wk) / sum(w['days'] for w in wk)
        we_avg = sum(w['total'] for w in we) / sum(w['days'] for w in we)
        if wk_avg > 0 and we_avg / wk_avg >= 1.5 and ctx['elapsed'] >= 7:
            out.append(('info', f"주말 하루 평균 지출({won(we_avg)})이 평일의 {we_avg / wk_avg:.1f}배예요."))
    if biggest:
        out.append(('info', f"가장 큰 지출은 '{biggest['title'] or biggest['category']}' {won(biggest['amount'])}이에요."))

    rank = {'critical': 0, 'warning': 1, 'good': 2, 'info': 3}
    out.sort(key=lambda x: rank[x[0]])
    return [{'level': lv, 'text': tx} for lv, tx in out[:3]]


# ------------------------------------------------------------------ 화면별 데이터

def _categories(ledger_id):
    return Category.query.filter_by(ledger_id=ledger_id).order_by(Category.sort_order.asc(), Category.id.asc()).all()


def home_data(ledger, y, m, today=None):
    today = today or datetime.now()
    ctx = month_context(y, m, today)
    py, pm = prev_month(y, m)
    pdim = monthrange(py, pm)[1]
    txs = fetch_txs(ledger.id, *month_range(y, m))
    ptxs = fetch_txs(ledger.id, *month_range(py, pm))
    categories = _categories(ledger.id)
    tinfo = TransactorInfo(ledger)

    # 지난달과 같은 기간끼리 비교 (이번 달이면 1일~오늘, 지난 달이면 한 달 전체)
    cmp_day = min(ctx['elapsed'], pdim) if ctx['is_current'] else pdim
    ptxs_same = _upto_day(ptxs, cmp_day)

    b_txs, a_txs = _budget_txs(txs), _analysis_txs(txs)
    expense, income = _expense(b_txs), _income(b_txs)
    prev_expense_same = _expense(_budget_txs(ptxs_same))

    spending = spending_pace(b_txs, _budget_txs(ptxs_same), ctx, ledger.monthly_budget or 0)
    budget = budget_status(ledger.monthly_budget or 0, expense, ctx)
    if budget:
        # 월말 예상과 하루 평균은 소비 페이스(오늘까지 쓴 금액 기준)와 같은 값을 쓴다
        budget['projected'] = spending['projected']
        budget['daily_avg'] = spending['daily_avg']
    cats, cat_total = category_breakdown(a_txs, _analysis_txs(ptxs_same), categories)
    people, _ = person_split(b_txs, tinfo)
    cat_budgets = category_budgets(categories, b_txs)
    weekdays = weekday_average(a_txs, y, m, ctx['elapsed'])
    expenses = [t for t in a_txs if t.tx_type == EXPENSE]
    biggest = serialize_tx(max(expenses, key=lambda t: t.amount), tinfo) if expenses else None

    return {
        'year': y, 'month': m, **ctx,
        'expense': expense, 'income': income, 'net': income - expense,
        # 이번 달에 미래 날짜로 넣어 둔 내역 (총액에는 들어가므로 '1일~오늘' 문구 대신 '12월 지출'로 보여준다)
        'has_future': ctx['is_current'] and any(t.datetime_val.day > ctx['elapsed'] for t in txs),
        'prev_expense_same': prev_expense_same,
        'expense_change_pct': _pct_change(expense, prev_expense_same),
        'compare_label': '지난달 같은 기간' if ctx['is_current'] else '지난달',
        'budget': budget,
        # 이번 달 소비 페이스 (하루 평균·월말 예상) — 예산이 없어도 홈에서 보여준다
        'spending': spending,
        'pace': {
            'current': cumulative_by_day(b_txs, ctx['days_in_month'], ctx['elapsed'] if ctx['is_current'] else None),
            'previous': cumulative_by_day(_budget_txs(ptxs), pdim),
        },
        'people': people,
        'categories': fold_top(cats),
        'category_total': cat_total,
        'category_budgets': cat_budgets,
        'insights': build_insights(ctx, budget, cats, cat_budgets, weekdays, biggest),
        'recent': [serialize_tx(t, tinfo) for t in txs[:5]],
        'has_data': bool(txs),
    }


def analysis_data(ledger, y, m, today=None):
    today = today or datetime.now()
    ctx = month_context(y, m, today)
    categories = _categories(ledger.id)
    tinfo = TransactorInfo(ledger)

    # 최근 6개월 추이 (한 번에 조회)
    first_y, first_m = shift_month(y, m, -(TREND_MONTHS - 1))
    all_txs = fetch_txs(ledger.id, month_range(first_y, first_m)[0], month_range(y, m)[1])
    by_month = defaultdict(list)
    for t in all_txs:
        by_month[(t.datetime_val.year, t.datetime_val.month)].append(t)
    trend = []
    for i in range(TREND_MONTHS):
        ty, tm = shift_month(first_y, first_m, i)
        a = _analysis_txs(by_month[(ty, tm)])
        trend.append({'year': ty, 'month': tm, 'label': f'{tm}월', 'expense': _expense(a), 'income': _income(a)})
    past = [t['expense'] for t in trend[:-1] if t['expense'] > 0]
    trend_avg = round(sum(past) / len(past)) if past else 0

    txs = by_month[(y, m)]
    a_txs, b_txs = _analysis_txs(txs), _budget_txs(txs)
    py, pm = prev_month(y, m)
    pdim = monthrange(py, pm)[1]
    cmp_day = min(ctx['elapsed'], pdim) if ctx['is_current'] else pdim
    ptxs_same = _upto_day(by_month[(py, pm)], cmp_day)
    cats, cat_total = category_breakdown(a_txs, _analysis_txs(ptxs_same), categories)

    # 사람별: 총액 + 많이 쓴 분류 3개
    people, people_total = person_split(a_txs, tinfo)
    by_person_cat = defaultdict(lambda: defaultdict(int))
    cat_name = {c.id: c.name for c in categories}
    for t in a_txs:
        if t.tx_type == EXPENSE:
            by_person_cat[tinfo.key(t)][cat_name.get(t.category_id, UNCATEGORIZED)] += t.amount
    for p in people:
        top = sorted(by_person_cat[p['name']].items(), key=lambda kv: -kv[1])[:3]
        p['top_categories'] = [{'name': k, 'amount': v} for k, v in top]

    expenses = sorted((t for t in a_txs if t.tx_type == EXPENSE), key=lambda t: -t.amount)
    income, expense = _income(b_txs), _expense(b_txs)

    # 반복/단골 지출: 선택한 달까지 최근 3개월 (이미 읽어 둔 6개월 내역에서 잘라 쓴다 — 추가 조회 없음)
    ry, rm = shift_month(y, m, -(RECUR_MONTHS - 1))
    recent_txs = [t for t in all_txs
                  if (t.datetime_val.year, t.datetime_val.month) >= (ry, rm)
                  and (t.datetime_val.year, t.datetime_val.month) <= (y, m)]

    return {
        'year': y, 'month': m, **ctx,
        'income': income, 'expense': expense, 'net': income - expense,
        'savings_rate': round((income - expense) / income * 100) if income > 0 else None,
        'trend': trend, 'trend_avg': trend_avg,
        'categories': cats, 'category_total': cat_total,
        'compare_label': '지난달 같은 기간' if ctx['is_current'] else '지난달',
        'weekdays': weekday_average(a_txs, y, m, ctx['elapsed']),
        'people': people, 'people_total': people_total,
        'places': frequent_places(a_txs),
        'top_expenses': [serialize_tx(t, tinfo) for t in expenses[:5]],
        # 소비 추적 고도화
        'pace': spending_pace(b_txs, _budget_txs(ptxs_same), ctx, ledger.monthly_budget or 0),
        'movers': category_movers(cats),
        'weekday_weekend': weekday_weekend(a_txs, y, m, ctx['elapsed']),
        'time_of_day': time_of_day(a_txs, _analysis_txs(ptxs_same)),
        'recurring': recurring_places(recent_txs, cat_name),
        'has_data': bool(txs),
    }
