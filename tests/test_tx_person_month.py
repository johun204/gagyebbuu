"""내역 탭의 사람별 필터·월(기간) 표시·좌우 스와이프 달 이동 규칙을 고정한다.

화면 스크립트는 pytest 환경에 JS 실행기가 없으므로, 이미 있는 화면 스크립트 검사 방식대로
소스가 지켜야 하는 규칙(링크 형태·가드·스켈레톤 사용)을 검사한다.
실제 동작은 Vercel 실서비스 브라우저에서 확인한다.
"""
import os
from datetime import datetime

import clock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def add_tx(client, **over):
    form = {'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': '점심',
            'date': '2026-09-15', 'time': '12:30', 'memo': '', 'ajax': '1'}
    form.update(over)
    return client.post('/transaction', data=form)


# ---------------------------------------------------------------- 1. 사람별 필터 (/api/transactions)
def test_api_filters_by_transactor(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='철수', title='철수점심')
    add_tx(c, transactor='영희', title='영희카페')
    add_tx(c, transactor='함께', title='같이저녁')

    def names(q):
        data = c.get('/api/transactions?' + q).get_json()
        return sorted(t['title'] for t in data['transactions']), data['total_count']

    assert names('transactor=' + '철수') == (['철수점심'], 1)
    assert names('transactor=' + '영희') == (['영희카페'], 1)
    assert names('transactor=' + '함께') == (['같이저녁'], 1)
    assert names('transactor=' + '모르는사람') == ([], 0)      # 목록에 없는 이름
    assert names('') == (['같이저녁', '영희카페', '철수점심'], 3)


def test_person_filter_follows_current_nickname(make_ledger, client_for):
    """닉네임을 바꿔도 같은 사람의 내역이 새 이름 하나로 묶여 필터된다 (사람별 집계와 같은 기준)."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='철수', amount='5000', title='옛이름')
    assert c.post('/update_nickname', data={'nickname': '철수2', 'ajax': '1'}).status_code == 200
    add_tx(c, transactor='철수2', amount='7000', title='새이름')

    data = c.get('/api/transactions?transactor=' + '철수2').get_json()
    assert data['total_count'] == 2
    assert data['sum_expense'] == 12000


def test_person_filter_combines_with_month_and_type(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='철수', date='2026-09-15', amount='10000')
    add_tx(c, transactor='철수', date='2026-10-15', amount='20000')
    add_tx(c, transactor='철수', date='2026-09-20', amount='30000', tx_type='수입', title='용돈')

    data = c.get('/api/transactions?transactor=%EC%B2%A0%EC%88%98&start_date=2026-09-01&end_date=2026-09-30'
                 '&tx_type=' + '%EC%A7%80%EC%B6%9C').get_json()
    assert data['total_count'] == 1 and data['sum_expense'] == 10000


# ---------------------------------------------------------------- 2. 내역 탭 월 헤더·조회 기간
def test_transactions_page_computes_month_range(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)

    html = c.get('/transactions?year=2026&month=2').get_data(as_text=True)
    assert 'value="2026-02-01"' in html and 'value="2026-02-28"' in html
    assert '2026년 2월' in html

    html = c.get('/transactions?year=2026&month=12').get_data(as_text=True)
    assert 'value="2026-12-01"' in html and 'value="2026-12-31"' in html

    html = c.get('/transactions?year=2028&month=2').get_data(as_text=True)   # 윤년
    assert 'value="2028-02-29"' in html


def test_transactions_page_falls_back_to_kst_today(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    now = clock.kst_now()
    html = c.get('/transactions?year=x&month=13').get_data(as_text=True)
    assert f'value="{now.year}-{now.month:02d}-01"' in html
    assert f'{now.year}년 {now.month}월' in html


def test_person_chips_are_wired_by_data_attribute():
    """사람 칩은 data-person 으로 묶고 스크립트가 리스너를 건다 (이름을 인라인 onclick 에 넣으면 깨진다)."""
    tx = read('static/js/pages/transactions.js')
    assert "document.querySelectorAll('.person-chips .chip').forEach(btn => {" in tx
    assert "window.setPersonFilter(btn.dataset.person || '')" in tx
    assert "const v = $('search_transactor').value;" in tx
    # 월을 옮겨도 보던 달과 사람 필터가 주소에 남는다
    assert 'function syncUrl()' in tx and "params.set('transactor', v)" not in tx
    assert "['keyword', 'tx_type', 'transactor', 'category_id'].forEach" in tx


def test_transactions_page_has_month_header_and_period(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/transactions?year=2026&month=9').get_data(as_text=True)
    # 월 이동 헤더(_month_nav.html) + 조회 기간 표시
    assert 'id="tx-month-label"' in html
    assert 'window.txShift(-1)' in html and 'window.txShift(1)' in html
    assert 'window.openMonthPicker(window.txYear, window.txMonth)' in html
    assert 'id="tx-period-text"' in html
    assert '09.01 ~ 09.30' in html                       # 서버가 그린 첫 문구
    # 상세 필터의 사람 선택
    assert 'data-person="철수"' in html and 'data-person="함께"' in html
    assert '<span class="dot"' in html                    # 사람 칩 옆 색 점
    # 사람 이름을 onclick 속성에 넣지 않는다 (따음표·이모지가 섞이면 속성이 깨진다)
    assert 'onclick="window.setPersonFilter' not in html


def test_transactions_page_applies_person_from_query(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/transactions?year=2026&month=9&transactor=' + '%EC%B2%A0%EC%88%98').get_data(as_text=True)
    assert 'id="search_transactor" value="철수"' in html
    assert 'person:' in html                                    # 화면 스크립트가 채운 사람 필터 값
    # 목록에 없는 값은 무시한다
    html = c.get('/transactions?year=2026&month=9&transactor=' + '%EB%AA%A8%EB%A5%B4%EB%8A%94%EC%82%AC%EB%9E%8C').get_data(as_text=True)
    assert 'id="search_transactor" value=""' in html


def test_home_and_analysis_people_rows_link_to_filtered_transactions():
    """홈/분석의 사람 행은 그 달 + 그 사람 + 지출 조건의 내역 링크를 만든다 (화면에서 JS 로 그린다)."""
    home = read('static/js/pages/home.js')
    assert '&tx_type=지출&transactor=${encodeURIComponent(p.name)}' in home
    assert 'href="/transactions?year=${d.year}&month=${d.month}&tx_type=지출"' in home
    # 사람 행이 실제로 링크여야 누를 수 있다
    assert 'class="person-row" href="${personHref(p)}"' in home

    an = read('static/js/pages/analysis.js')
    assert '&tx_type=지출&transactor=${encodeURIComponent(p.name)}' in an
    assert 'class="list-row person-link" href="${href(p)}"' in an


# ---------------------------------------------------------------- 3. 스와이프 달 이동·전환
def test_router_adds_month_swipe_with_guards():
    js = read('static/js/router.js')
    assert "const SWIPE_BLOCKED = " in js
    blocked = js[js.index('const SWIPE_BLOCKED'):js.index('const SWIPE_MIN_X')]
    for sel in ['.sheet', 'dialog', 'input', '.chips', 'canvas']:
        assert sel in blocked
    # 달력은 이제 화면 전체가 넘어가므로 달력 영역을 스와이프에서 막지 않는다
    assert 'calendar-slider' not in blocked
    assert 'window.swipeMonth(dx < 0 ? 1 : -1)' in js        # 왼쪽으로 밀면 다음 달
    assert 'if (Math.abs(dx) < SWIPE_MIN_X' in js
    assert 'dialog[open]' in js                              # 모달이 열려 있으면 넘기지 않는다
    assert 'window.swipeMonth = null;' in js                 # 화면이 바뀌면 앞 화면 함수는 지운다


def test_each_month_tab_exposes_swipe_month():
    for path in ['static/js/pages/home.js', 'static/js/pages/analysis.js',
                 'static/js/pages/transactions.js', 'static/js/pages/calendar.js']:
        js = read(path)
        assert 'window.swipeMonth = ' in js, path
    # 달력도 달력 그리드 안쪽의 전용 슬라이더를 없애고 화면 전체 전환(slidePageShift) 하나로 통일했다
    cal = read('static/js/pages/calendar.js')
    assert 'window.swipeMonth = (dir) => window.shiftMonth(dir);' in cal
    assert 'window.slidePageShift(dir, run);' in cal
    assert "view.addEventListener('touchmove'" not in cal
    assert 'calendar-slider' not in cal


def test_month_shift_uses_skeleton_instead_of_loading_pill():
    for path, key in [('static/js/pages/home.js', 'home'), ('static/js/pages/analysis.js', 'analysis')]:
        js = read(path)
        assert f"window.pageSkeleton('{key}')" in js, path
        assert 'window.markRefreshing' not in js, path        # 월 이동에서 흐림 + 알약을 쓰지 않는다
    # 내역: 월 이동 때는 목록 스켈레톤(quietLoad)으로 바꾸고, 필터 검색 때만 흐림+알약을 쓴다
    tx = read('static/js/pages/transactions.js')
    assert 'const txSkeleton = rows =>' in tx and 'window.sk.rows(' in tx
    assert 'if (quietLoad) { results.innerHTML = txSkeleton(5); }' in tx
    assert 'quietLoad = true;' in tx
    # 탭 이동 뼈대도 화면별 모양을 쓴다
    core = read('static/js/core.js')
    assert 'window.pageSkeleton = function(page, bodyOnly)' in core
    router = read('static/js/router.js')
    assert 'return window.pageSkeleton(pageOf(urlStr));' in router


def test_transactions_month_shift_resets_period(make_ledger, client_for):
    """월 이동 시 그 달 1일~말일로 기간을 갱신하는 코드가 화면 스크립트에 있어야 한다."""
    js = read('static/js/pages/transactions.js')
    assert 'window.defaultStart = r.start; window.defaultEnd = r.end;' in js
    assert "$('search_start_date').value = r.start;" in js
    assert 'window.setStoredMonth(y, m);' in js
    assert 'updatePeriodText();' in js
    assert 'window.slidePageShift(dir, run);' in js
