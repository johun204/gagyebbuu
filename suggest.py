"""자동 분류 추천 엔진 (사용처명·금액·결제 시간대 유사도 + 최근성·빈도).

내역을 입력할 때 '이 가게를 지난번에 어느 분류로 적었는지'를 찾아 분류를 추천한다.
예전에는 제목(과 금액)이 **글자 그대로 같아야** 후보가 됐고, 가장 최근 한 건만 봤다.
이제는 다음 네 가지를 합쳐 점수를 내고, 가장 높은 분류 하나를 돌려준다.

  1. 사용처명 유사도 — (주)/주식회사/특수문자/지점명(여의도점·강남역점·본점·1호점)을 걷어낸
     핵심명이 같거나, 한쪽이 다른 쪽을 포함하거나, 문자열이 비슷하면(SequenceMatcher·bigram)
     같은 가게로 본다.  '스타벅스 여의도역점' ↔ '스타벅스 광화문점' → 같은 가게.
  2. 금액 유사도 — 완전일치에 큰 가점, ±15% 안쪽은 높은 점수, 그 밖은 로그 비율 거리로 부드럽게
     줄어든다.  같은 상호라도 4,500원(커피)과 45,000원(선물)은 다른 분류로 갈린다.
  3. 결제 시간대 유사도 — 하루 24시간을 원으로 보고 시각 거리를 잰다(12:10 vs 23:40 은 멀다).
     주중/주말이 같으면 조금 더 준다.  같은 편의점이라도 점심과 심야를 구분한다.
  4. 최근성·빈도 — 최근 180일 안의 내역만 후보로 쓰고, 최근일수록, 같은 분류로 여러 번
     적었을수록 점수를 올린다.

과거 내역은 **한 번의 쿼리**로 읽어 메모리에서 계산한다(감지 내역 30건이어도 쿼리 수 동일).
"""
import math
import re
import unicodedata
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from models import Transaction

EXPENSE = '지출'

# 후보로 보는 과거 기간과, 한 번에 읽는 최대 행 수 (아주 오래 쓴 가계부에서도 응답이 느려지지 않게)
SUGGEST_WINDOW_DAYS = 180
_MAX_HISTORY_ROWS = 4000

# 점수 가중치 (합 1.0) — 사용처명이 가장 중요하고, 금액·시간대는 보조 근거다
W_TITLE, W_AMOUNT, W_TIME = 0.55, 0.25, 0.20
# 이보다 낮으면 '추천하지 않음' — 엉뚱한 분류를 자동으로 넣는 것보다 미분류가 낫다
MIN_SCORE = 0.52
# 제목 유사도가 이보다 낮으면 금액·시간이 아무리 비슷해도 후보에서 뺀다
MIN_TITLE_SIM = 0.40

_BRACKET_RE = re.compile(r'[\(\[（【].*?[\)\]）】]')
_COMPANY_RE = re.compile(r'주식회사|유한회사|합자회사|\(주\)|\(유\)|\(합\)|㈜|㈲')
# 한글·영문·숫자·공백만 남긴다 (특수문자·이모지 제거)
_KEEP_RE = re.compile(r'[^0-9a-z가-힣 ]')
# 지점명 꼬리: 여의도점, 강남역점, 본점, 1호점, 역삼지점, 잠실매장 …
_BRANCH_RE = re.compile(r'^[0-9a-z가-힣]{0,12}(?:본점|지점|지사|매장|호점|역점|점)$')
_SPACE_RE = re.compile(r'\s+')


# ------------------------------------------------------------------ 이름 정규화

def core_name(title):
    """사용처명에서 상호 비교에 필요 없는 부분을 걷어낸 '핵심명'.

    '(주)스타벅스 여의도역점' → '스타벅스', 'GS25 역삼점' → 'gs25'
    토큰이 하나뿐이면(예: '본점') 지점명 제거를 하지 않는다.
    """
    s = unicodedata.normalize('NFKC', title or '').lower()
    s = _BRACKET_RE.sub(' ', s)
    s = _COMPANY_RE.sub(' ', s)
    s = _KEEP_RE.sub(' ', s)
    tokens = [t for t in s.split() if t]
    if len(tokens) > 1:
        kept = [t for i, t in enumerate(tokens) if i == 0 or not _BRANCH_RE.match(t)]
        tokens = kept or tokens
    return _SPACE_RE.sub(' ', ' '.join(tokens)).strip()[:60]


def _bigram_dice(a, b):
    """두 문자열의 2글자 묶음(bigram) 자카드 비슷한 정도. 짧은 이름에도 잘 맞는다."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    ga = {a[i:i + 2] for i in range(len(a) - 1)}
    gb = {b[i:i + 2] for i in range(len(b) - 1)}
    inter = len(ga & gb)
    return 2 * inter / (len(ga) + len(gb))


def title_similarity(a, b):
    """사용처명 유사도 0~1. 핵심명이 같으면 1.0."""
    ca, cb = core_name(a), core_name(b)
    if not ca or not cb:
        return 0.0
    if ca == cb:
        return 1.0
    if ca in cb or cb in ca:                      # 부분 포함 (지점명이 안 걷힌 경우 등)
        short, long_ = sorted((ca, cb), key=len)
        return round(0.78 + 0.17 * (len(short) / len(long_)), 4)
    ja, jb = ca.replace(' ', ''), cb.replace(' ', '')
    dice = _bigram_dice(ja, jb)
    ratio = SequenceMatcher(None, ja, jb).ratio()
    score = 0.5 * dice + 0.5 * ratio
    # 첫 단어(브랜드)가 같으면 같은 가게일 가능성이 높다
    if ca.split()[0] == cb.split()[0]:
        score = max(score, 0.72)
    return round(score, 4)


# ------------------------------------------------------------------ 금액·시간·최근성

def amount_similarity(a, b):
    """금액이 비슷한 정도 0~1. 어느 한쪽 금액을 모르면 중립(0.5)."""
    if not a or not b or a <= 0 or b <= 0:
        return 0.5
    if a == b:
        return 1.0
    d = abs(math.log(max(a, b) / min(a, b)))       # 로그 비율 거리
    if d <= 0.14:                                  # ±15% 안쪽
        return round(0.95 - 0.7 * d, 4)
    return round(0.85 * math.exp(-2.0 * (d - 0.14)), 4)


def _minutes(dt):
    return dt.hour * 60 + dt.minute


def time_similarity(dt, ref):
    """결제 시각의 원형(24시간) 거리 + 주중/주말 일치. 한쪽 시각이 없으면 중립(0.5)."""
    if not dt or not ref:
        return 0.5
    diff = abs(_minutes(dt) - _minutes(ref))
    diff = min(diff, 1440 - diff)                  # 23:50 과 00:10 은 20분 차이
    sim = max(0.0, 1 - diff / 720)                 # 12시간 떨어지면 0
    if is_weekend(dt) == is_weekend(ref):
        sim = min(1.0, sim + 0.12)
    else:
        sim *= 0.8
    return sim


def is_weekend(dt):
    return dt.weekday() >= 5


def recency_weight(dt, now):
    """최근 내역일수록 1에 가깝다 (180일 전이면 0.15)."""
    days = max(0, (now - dt).days)
    return max(0.15, 1 - days / SUGGEST_WINDOW_DAYS)


# ------------------------------------------------------------------ 후보 조회

def history_rows(ledger_id, tx_type=EXPENSE, uncat_id=None, now=None, window_days=SUGGEST_WINDOW_DAYS):
    """추천에 쓸 과거 내역을 한 번에 읽는다 (N+1 없음)."""
    now = now or datetime.now()
    q = Transaction.query.with_entities(
        Transaction.title, Transaction.amount, Transaction.category_id, Transaction.datetime_val,
    ).filter(
        Transaction.ledger_id == ledger_id,
        Transaction.tx_type == tx_type,
        Transaction.datetime_val >= now - timedelta(days=window_days),
        Transaction.datetime_val <= now,
    )
    if uncat_id is not None:
        q = q.filter(Transaction.category_id != uncat_id)
    return q.order_by(Transaction.datetime_val.desc()).limit(_MAX_HISTORY_ROWS).all()


# ------------------------------------------------------------------ 점수 계산

def score_candidates(title, amount, when, rows):
    """후보 행들로 분류별 (최고 점수, 근거)을 계산한다. DB 를 건드리지 않는 순수 함수."""
    by_cat = {}
    for row_title, row_amount, cat_id, row_dt in rows:
        t_sim = title_similarity(title, row_title)
        if t_sim < MIN_TITLE_SIM:
            continue
        a_sim = amount_similarity(amount, row_amount)
        tm_sim = time_similarity(when, row_dt)
        base = W_TITLE * t_sim + W_AMOUNT * a_sim + W_TIME * tm_sim
        score = base * (0.6 + 0.4 * recency_weight(row_dt, when or datetime.now()))
        entry = by_cat.setdefault(cat_id, {'best': 0.0, 'count': 0, 'row': None})
        entry['count'] += 1
        if score > entry['best']:
            entry.update(best=score, row=(row_title, row_amount, row_dt, t_sim))

    out = {}
    for cat_id, entry in by_cat.items():
        # 같은 분류로 여러 번 적었으면 조금 더 믿는다 (최대 +20%)
        final = entry['best'] * (1 + 0.04 * min(entry['count'] - 1, 5))
        row_title, row_amount, row_dt, t_sim = entry['row']
        out[cat_id] = {
            'score': round(min(final, 1.2), 4), 'count': entry['count'],
            'title': row_title, 'amount': row_amount, 'date': row_dt,
            'title_sim': round(t_sim, 2),
        }
    return out


def best_match(title, amount, when, rows):
    """가장 점수가 높은 분류. 신뢰 임계치에 못 미치면 None."""
    scored = score_candidates(title, amount, when, rows)
    if not scored:
        return None
    cat_id, info = max(scored.items(), key=lambda kv: kv[1]['score'])
    if info['score'] < MIN_SCORE:
        return None
    return cat_id, info


def suggest_categories(ledger_id, items, uncat_id, now=None):
    """여러 건의 분류를 **한 번의 조회**로 추천한다.

    items: [{'key':..., 'tx_type':'지출', 'title':..., 'amount':..., 'when':datetime}, ...]
    반환: {key: {'category_id': int, 'score': float, 'match': {...}} | {'category_id': None}}
          (지출이 아니거나 사용처명이 비면 category_id None)
    """
    now = now or datetime.now()
    targets = [it for it in items
               if it.get('tx_type', EXPENSE) == EXPENSE and (it.get('title') or '').strip()]
    result = {it['key']: {'category_id': None} for it in items}
    if not targets:
        return result

    rows = history_rows(ledger_id, EXPENSE, uncat_id, now)
    for it in targets:
        when = it.get('when') or now
        if when > now:                    # 미래 날짜로 입력해도 최근 내역 기준으로 본다
            when = now
        hit = best_match(it['title'], it.get('amount'), when, rows)
        if not hit:
            continue
        cat_id, info = hit
        result[it['key']] = {
            'category_id': cat_id, 'score': info['score'],
            'match': {'title': info['title'], 'amount': info['amount'],
                      'date': info['date'].strftime('%Y-%m-%d'), 'title_sim': info['title_sim']},
        }
    return result


def suggest_category(ledger_id, tx_type, title, amount, uncat_id=None, when=None, now=None):
    """한 건 추천 (거래 저장 시 자동 분류, 분류 선택 팝업). 없으면 None."""
    if not (title or '').strip():
        return None
    res = suggest_categories(ledger_id, [{'key': 'x', 'tx_type': tx_type, 'title': title,
                                          'amount': amount, 'when': when}], uncat_id, now=now)
    return res['x']['category_id']
