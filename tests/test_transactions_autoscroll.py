"""내역 탭 진입 시 '오늘 날짜로 자동 스크롤' 규칙을 고정한다.

내역은 최신순이라 미래 날짜(여행·예약) 내역이 있으면 화면 맨 위가 미래다.
진입할 때 한 번만 오늘(또는 가장 가까운 이전 날짜) 묶음까지 스르륵 내려 주되,
검색 중이거나 이미 오늘이 맨 위일 때는 움직이지 않아야 한다.

테스트 환경에는 브라우저(JS 실행기)가 없으므로 화면 스크립트의 실제 동작은 실서비스 화면에서 확인하고,
여기서는 스크립트·스타일이 지켜야 하는 규칙이 소스에서 빠지지 않았는지 검사한다
(tests/test_app.py 의 화면 스크립트 검사와 같은 방식).
"""
import os
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS_PATH = os.path.join(ROOT, 'static/js/pages/transactions.js')
CSS_PATH = os.path.join(ROOT, 'static/css/app.css')


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def add_tx(client, **over):
    form = {'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': '점심',
            'date': '2026-09-15', 'time': '12:30', 'memo': '', 'ajax': '1'}
    form.update(over)
    return client.post('/transaction', data=form)


# ---------------------------------------------------------------- 날짜 헤더
def test_date_head_carries_iso_date_for_scroll_target():
    """각 날짜 헤더에 data-date="YYYY-MM-DD" 가 붙어야 스크롤 대상(오늘 이하 첫 헤더)을 찾을 수 있다."""
    js = read(JS_PATH)
    assert '<div class="date-head" data-date="${tx.date}">' in js
    # 헤더를 그리는 곳은 한 곳뿐이어야 한다 (날짜 묶음이 갈라지는 지점)
    assert js.count('class="date-head"') == 1


# ---------------------------------------------------------------- 자동 스크롤 규칙
def test_autoscroll_uses_korean_today():
    js = read(JS_PATH)
    assert "timeZone: 'Asia/Seoul'" in js          # 기기 시간대와 무관하게 한국 날짜 기준
    assert 'function todayKst()' in js
    today = js[js.index('function todayKst()'):]
    assert "new Intl.DateTimeFormat('en-CA'" in today[:400]


def test_autoscroll_only_when_future_dates_are_on_top():
    """맨 위 날짜가 오늘보다 뒤(미래)일 때만 움직인다. 이미 오늘 이하이면 그대로 둔다."""
    js = read(JS_PATH)
    fn = js[js.index('async function autoScrollToToday()'):js.index("window.scrollTo({ top: scrollTopFor(target)")]
    assert "if (!heads.length" in fn
    assert "heads[0].dataset.date || ''" in fn and '> today' in fn       # 미래 판정
    assert "el.dataset.date <= today" in fn                             # 스크롤 목표: 오늘 이하 첫 헤더
    # 검색 중에는 움직이지 않는다
    assert "$('search_keyword').value.trim()" in fn


def test_autoscroll_is_smooth_and_offset_from_top():
    js = read(JS_PATH)
    assert "window.scrollTo({ top: scrollTopFor(target), behavior: 'smooth' })" in js
    # 상단에 고정된 앱바(sticky)와 오프라인 안내 바 높이를 빼서 헤더가 가리지 않게 한다.
    #  앱바 높이는 기기·글자 크기에 따라 달라지므로 상수 대신 실제 높이를 잰다.
    assert 'AUTO_SCROLL_GAP = 10' in js
    assert 'window.appbarHeight ? window.appbarHeight() : 0' in js
    assert "getComputedStyle(bar).display !== 'none'" in js
    assert 'getBoundingClientRect().top + window.scrollY' in js
    # 앱바 높이를 재는 함수는 router 가 제공한다 (슬라이드·sticky 와 같은 값)
    router = read(os.path.join(ROOT, 'static/js/router.js'))
    assert 'window.appbarHeight = function () {' in router
    # 앵커로 이동할 때를 대비한 CSS 여유도 같은 변수를 쓴다
    css = read(CSS_PATH)
    head_rule = next(line for line in css.splitlines() if line.startswith('.date-head {'))
    assert 'scroll-margin-top: calc(var(--gb-appbar-h' in head_rule
    assert 'var(--gb-appbar-h' in css


def test_autoscroll_loads_more_pages_but_is_capped():
    """1페이지가 전부 미래면 오늘 묶음이 나올 때까지 이어 받되, 페이지 상한으로 무한 루프를 막는다."""
    js = read(JS_PATH)
    assert 'AUTO_SCROLL_MAX_PAGES = 5' in js
    assert 'while (!target && window.searchState.hasNext && pages < AUTO_SCROLL_MAX_PAGES)' in js
    assert 'await window.loadMoreResults(false);' in js


def test_autoscroll_runs_once_per_entry():
    """진입 후 첫 조회 때 한 번만. 필터·더보기·수정(loadMoreResults)으로는 다시 튀지 않는다.
    (월을 옮기면 그 달 기준으로 다시 판단하므로 월 이동 경로에서도 한 번 부른다)"""
    js = read(JS_PATH)
    assert js.count('autoScrollToToday') == 3          # 정의 + 진입 시 호출 + 월 이동 시 호출
    fn = js[js.index('async function autoScrollToToday()'):]
    assert fn.index('autoScrollDone = true;') < fn.index('window.scrollTo(')
    assert 'if (autoScrollDone) return;' in fn
    # 월 이동에서는 플래그를 풀고 새 달을 불러온 뒤 한 번 부른다
    month = js[js.index('function showMonth(y, m, dir)'):js.index('window.txShift = function (dir)')]
    assert 'autoScrollDone = false;' in month
    assert 'window.loadMoreResults(true).then(autoScrollToToday);' in month
    # 필터 변경·수정·더보기 쪽 호출에는 자동 스크롤이 붙어 있지 않다
    for call in ("window.setSearchTxType = function(type) {", "window.resetSearch = function() {",
                 "window.onTxChanged = () => window.loadMoreResults(true);"):
        assert call in js


def test_transactions_page_serves_the_script(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/transactions').get_data(as_text=True)
    assert '/static/js/pages/transactions.js' in html
    assert c.get('/static/js/pages/transactions.js').status_code == 200
    assert c.get('/static/css/app.css').status_code == 200


# ---------------------------------------------------------------- 실제 데이터 조건
def test_future_dated_transactions_come_first(make_ledger, client_for):
    """미래 날짜 내역이 목록 맨 위에 오는 것이 자동 스크롤이 필요한 조건이다 (실제로 그런지 확인)."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    today = datetime.now().date()
    for i, d in enumerate([today - timedelta(days=3), today, today + timedelta(days=3), today + timedelta(days=7)]):
        assert add_tx(c, title=f'내역{i}', date=d.isoformat()).status_code == 200

    data = c.get('/api/transactions').get_json()
    dates = [t['date'] for t in data['transactions']]
    assert dates == sorted(dates, reverse=True)      # 최신순(내림차순) 유지
    assert dates[0] > today.isoformat()              # 맨 위가 미래 → 진입 시 스크롤 대상
    assert today.isoformat() in dates                # 오늘 묶음도 함께 로드됨


def test_autoscroll_does_nothing_when_today_is_already_on_top(make_ledger, client_for):
    """오늘 이후 내역이 없으면(과거만 있으면) 스크롤 조건이 성립하지 않는다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    today = datetime.now().date()
    for i, d in enumerate([today - timedelta(days=2), today - timedelta(days=1), today]):
        assert add_tx(c, title=f'과거{i}', date=d.isoformat()).status_code == 200

    dates = [t['date'] for t in c.get('/api/transactions').get_json()['transactions']]
    assert dates[0] == today.isoformat()
    assert not dates[0] > today.isoformat()          # 첫 날짜가 오늘이라 스크립트는 스크롤하지 않는다
