"""상단 앱바 고정(sticky)과 '본문만 슬라이드'하는 스와이프 구조를 고정한다.

문제였던 것
  1) 스크롤하면 상단 앱바(탭 이름·`< 2026년 12월 >`·알림·설정)가 본문과 함께 위로 사라졌다.
  2) 달을 넘길 때 #app-content 전체가 translateX 로 밀려 앱바까지 옆으로 함께 움직였다.
     앱바는 그 자리에 남은 채 아래 본문만 뷰페이저처럼 넘어가야 한다.

테스트 환경에는 브라우저가 없으므로 규칙이 소스에서 빠지지 않았는지 검사한다
(tests/test_swipe_pager.py 와 같은 방식). 실제 손가락·스크롤 동작은 실서비스 화면에서 확인한다.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CSS = 'static/css/app.css'
ROUTER = 'static/js/router.js'
CORE = 'static/js/core.js'
TX_JS = 'static/js/pages/transactions.js'

# 앱바가 있는 화면 템플릿 (모두 본문을 #gb-page 로 감싸 슬라이드 대상에서 앱바를 뺀다)
APPBAR_TEMPLATES = ['home', 'calendar', 'transactions', 'analysis',
                    'mypage', 'settings', 'notifications', 'edit_transaction']


def read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return f.read()


def css_rule(css, selector):
    """`selector { ... }` 의 본문을 돌려준다 (한 줄 규칙·여러 줄 규칙 모두)."""
    i = css.index(selector + ' {')
    return css[i:css.index('}', i) + 1]


def js_block(js, start, end):
    return js[js.index(start):js.index(end, js.index(start))]


# ---------------------------------------------------------------- 1. 앱바 스크롤 고정
def test_appbar_is_sticky_at_the_top_of_the_screen():
    rule = css_rule(read(CSS), '.appbar')
    assert 'position: sticky' in rule
    assert 'top: 0' in rule
    assert 'z-index' in rule                       # 본문 위로 떠 있어야 한다
    assert 'background: var(--bg)' in rule          # 스크롤된 본문이 비치지 않게 불투명 배경
    assert 'padding-top: calc(env(safe-area-inset-top) + 10px)' in rule   # 안전영역(노치) 고려


def test_body_top_padding_moves_into_the_appbar():
    """앱바가 있는 화면은 body 의 위 여백을 앱바가 대신 가져야 top:0 에 정확히 붙는다."""
    css = read(CSS)
    assert 'body:has(> #app-content > .appbar) { padding-top: 0; }' in css


def test_appbar_paints_full_width_and_shows_a_hairline_when_scrolled():
    css = read(CSS)
    before = css_rule(css, '.appbar::before')
    assert 'width: 100vw' in before                 # 좌우 여백(16px)으로 본문이 비치지 않게
    assert 'background: var(--bg)' in before
    assert '.appbar.stuck::before' in css           # 스크롤이 시작되면 얇은 구분선
    stuck = css_rule(css, '.appbar.stuck::before')
    assert 'box-shadow' in stuck or 'border-bottom' in stuck


def test_router_marks_stuck_and_exposes_the_appbar_height():
    js = read(ROUTER)
    assert 'function syncAppbar()' in js
    assert "bar.classList.toggle('stuck', window.scrollY > 1)" in js
    assert "'--gb-appbar-h'" in js                  # 가려지는 높이를 CSS 변수로 알린다
    assert "window.addEventListener('scroll'" in js and '{ passive: true }' in js
    assert 'window.appbarHeight = function (' in js
    # 화면을 새로 그린 뒤에도 앱바 높이·구분선 상태를 다시 잰다
    apply = js_block(js, 'function applyDOM(html, url, push)', 'async function navigate(')
    assert 'syncAppbar();' in apply


def test_appbar_height_keeps_autoscroll_and_anchor_offset_in_sync():
    """내역의 오늘 자동 스크롤과 .date-head 의 scroll-margin 이 고정 앱바 높이를 피한다."""
    tx = read(TX_JS)
    assert 'const AUTO_SCROLL_GAP = 10;' in tx
    assert 'const appbarH = window.appbarHeight ? window.appbarHeight() : 0;' in tx
    assert 'AUTO_SCROLL_OFFSET' not in tx
    rule = next(line for line in read(CSS).splitlines() if line.startswith('.date-head {'))
    assert 'scroll-margin-top: calc(var(--gb-appbar-h' in rule


# ---------------------------------------------------------------- 2. 본문만 슬라이드
def test_every_appbar_page_wraps_only_its_body_in_gb_page():
    for name in APPBAR_TEMPLATES:
        html = read(f'templates/{name}.html')
        assert 'class="appbar"' in html, name
        assert html.count('id="gb-page"') == 1, name
        appbar_at = html.index('class="appbar"')
        page_at = html.index('id="gb-page"')
        assert appbar_at < page_at, name            # 앱바는 감싸는 본문 밖(먼저)에 있다
        # 앱바와 본문 사이에서 감싸기가 시작된다: appbar div 가 닫힌 뒤에 #gb-page 가 온다
        between = html[appbar_at:page_at]
        assert between.count('</div>') >= 1, name


def test_slide_engine_moves_the_body_not_the_appbar():
    js = read(ROUTER)
    assert "function pageBodyEl() { return document.getElementById('gb-page') || contentEl(); }" in js
    shift = js_block(js, 'window.gbSlideShift = function (dir, run)', 'function cancelDrag()')
    assert 'const el = pageBodyEl();' in shift
    assert 'const el = contentEl();' not in shift
    drag = js_block(js, "document.addEventListener('touchmove'", "document.addEventListener('touchend'")
    assert 'const el = pageBodyEl();' in drag


def test_ghost_and_pane_start_below_the_appbar():
    """그림자·들어오는 화면은 앱바 아래(rect.barBottom)부터만 덮어 앱바를 가리거나 끌고 가지 않는다."""
    js = read(ROUTER)
    rect = js_block(js, 'function baseRect(el)', 'function cloneInner(el)')
    assert 'barBottom: appbarBottom()' in rect
    for fn, anchor in [('makeGhost(el, rect, dx)', 'function makePane(rect, html)'),
                       ('makePane(rect, html)', 'function fillPane(pane, el)')]:
        block = js_block(js, 'function ' + fn, anchor)
        assert "ghost.style.top = rect.barBottom + 'px'" in block or "pane.style.top = rect.barBottom + 'px'" in block, fn
        assert 'inner.style.top = (rect.top - rect.barBottom)' in block, fn
    pane = js_block(js, 'function makePane(rect, html)', 'function fillPane(pane, el)')
    assert 'inner.style.left = rect.left' in pane and 'inner.style.width = rect.width' in pane


def test_incoming_skeleton_has_no_appbar():
    """넘어오는 새 화면 조각에는 앱바가 없다 (고정된 앱바가 그대로 남아 있으므로)."""
    core = read(CORE)
    sk = js_block(core, 'window.pageSkeleton = function(page, bodyOnly)', '// 오프라인 표시')
    assert 'return (bodyOnly ? \'\' : appbar) + body;' in sk
    js = read(ROUTER)
    assert 'window.pageSkeleton(pageOf(urlStr), true)' in js
    assert 'makePane(rect, getBodySkeletonHtml(window.location.pathname))' in js
    # 탭 이동(전체 화면 교체)은 여전히 앱바 뼈대까지 그린다
    assert 'return window.pageSkeleton(pageOf(urlStr));' in js


def test_month_label_swaps_while_the_appbar_stays_put():
    js = read(ROUTER)
    assert 'function swapAppbarLabel()' in js
    assert "bar.querySelectorAll('.month-nav .label')" in js
    shift = js_block(js, 'window.gbSlideShift = function (dir, run)', 'function cancelDrag()')
    assert 'swapAppbarLabel();' in shift            # 앱바는 그대로, 월 표시만 새 달로
    assert 'gb-label-swap' in read(CSS)


def test_touch_starting_on_the_appbar_does_not_drag_the_body():
    js = read(ROUTER)
    blocked = re.search(r"const SWIPE_BLOCKED = '([^']*)'", js).group(1)
    assert '.appbar' in blocked


# ---------------------------------------------------------------- 3. 실제 페이지 HTML
def test_pages_serve_appbar_outside_the_slide_body(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    for path in ('/home', '/calendar', '/transactions', '/analysis', '/settings'):
        html = c.get(path).get_data(as_text=True)
        assert 'id="gb-page"' in html, path
        assert html.count('id="gb-page"') == 1, path
        assert html.index('class="appbar"') < html.index('id="gb-page"'), path
