"""달 이동 스와이프(진짜 페이지 전환)와 화면 핏 규칙을 고정한다.

문제였던 것
  1) 연속 스와이프 뒤 가로/세로 스크롤이 생기고 화면 폭·여백(핏)이 깨졌다
     → 전환 타이머가 겹치고, 끝난 뒤에도 translateX·opacity·width·min-height 인라인 스타일이 남았다.
  2) 달력 탭은 달력 그리드만 슬라이드하고 월 합계·하단 일별 내역은 따로 남아 있었다.
  3) 스와이프가 "넘기는 척"만 하고 화면이 따라오지 않았다.

테스트 환경에는 브라우저(JS 실행기)가 없으므로 규칙이 소스에서 빠지지 않았는지 검사한다
(tests/test_transactions_autoscroll.py 와 같은 방식). 실제 손가락 동작은 실서비스 화면에서 확인한다.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return f.read()


ROUTER = 'static/js/router.js'
CORE = 'static/js/core.js'
CSS = 'static/css/app.css'
CAL_JS = 'static/js/pages/calendar.js'
CAL_HTML = 'templates/calendar.html'


# ---------------------------------------------------------------- 1. 가로/세로 스크롤·화면 핏
def test_outer_containers_clip_horizontal_overflow():
    """슬라이드 중·후에 가로 스크롤이 절대 생기지 않도록 html/body 를 clip 한다.
    sticky 를 깨뜨리는 hidden 대신 clip 을 쓴다."""
    css = read(CSS)
    rule = next(line for line in css.splitlines() if line.startswith('html, body { overflow-x'))
    assert 'overflow-x: clip' in rule
    assert 'hidden' not in rule


def test_slide_engine_clears_inline_style_after_transition():
    """전환이 끝나면 transform·opacity·width·min-height 같은 인라인 스타일을 전부 지워
    원래 레이아웃 핏(100% 폭, 정상 여백)으로 돌아온다."""
    js = read(ROUTER)
    fn = js[js.index('function resetContentStyle(el)'):js.index('function finishSlide()')]
    for prop in ('transform', 'opacity', 'width', 'min-height'):
        assert f"removeProperty('{prop}')" in fn, prop
    assert "el.style.transition = ''" in fn
    finish = js[js.index('function finishSlide()'):js.index('function cancelTransitions')]
    assert 'resetContentStyle(slide.el)' in finish
    assert 'removeNode(slide.ghost)' in finish and 'removeNode(slide.pane)' in finish


def test_consecutive_swipes_cancel_previous_transition():
    """연속 스와이프에서 옛 타이머/애니메이션이 새 화면 스타일을 망가뜨리지 않도록 즉시 취소한다."""
    js = read(ROUTER)
    cancel = js[js.index('function cancelTransitions(keepPane)'):js.index('window.gbCancelTransitions')]
    assert 'clearTimeout(slide.timer)' in cancel
    assert 'removeNode(slide.ghost)' in cancel
    assert 'resetContentStyle(slide.el)' in cancel
    # 새 전환은 항상 이전 전환을 정리하고 시작한다
    shift = js[js.index('window.gbSlideShift = function (dir, run)'):js.index('function cancelDrag()')]
    assert 'cancelTransitions(carriedPane);' in shift
    # 화면 이동(applyDOM)·탭 전환(navigate)·폼 제출도 전환 상태를 남기지 않는다
    assert js.count('cancelTransitions();') >= 4
    # 탭을 옮길 때는 화면 핏 스타일을 새로 시작한다
    apply = js[js.index('function applyDOM(html, url, push)'):js.index('async function navigate(')]
    assert 'cancelTransitions();' in apply
    assert 'resetContentStyle(content);' in apply


def test_slide_is_really_moving_content_not_fake_shift():
    """이전 구현은 translateX(26px)+opacity 로 '넘기는 척'만 했다. 이제는 화면 밖까지 밀려 나간다."""
    js = read(ROUTER)
    shift = js[js.index('window.gbSlideShift = function (dir, run)'):js.index('function cancelDrag()')]
    assert 'const outX = dir > 0 ? -vw : vw;' in shift          # 옛 화면은 진행 방향 화면 밖으로
    assert "const inX = dir > 0 ? vw + startDx : -vw + startDx;" in shift   # 새 화면은 반대편에서
    assert 'translateX(0px)' in shift                          # 뷰포트 안으로 들어온다
    assert 'SLIDE_MS' in shift and 'SLIDE_EASE' in shift
    core = read(CORE)
    assert 'window.gbSlideShift(dir, run);' in core            # 화면 스크립트는 router 구현을 쓴다


def test_touchmove_drag_follows_finger_and_snaps_back():
    """손가락을 끄는 동안 화면이 실시간으로 따라오고, 임계값 미만이면 탄성 있게 제자리로 돌아온다."""
    js = read(ROUTER)
    assert "document.addEventListener('touchmove'" in js
    move = js[js.index("document.addEventListener('touchmove'"):js.index("document.addEventListener('touchend'")]
    assert 'drag.el.style.transform = `translateX(${moved}px)`' in move       # 실시간 드래그 피드백
    assert 'drag.pane.style.transform = `translateX(${dir > 0 ? vw + moved : -vw + moved}px)`' in move
    end = js[js.index("document.addEventListener('touchend'"):js.index("document.addEventListener('click'")]
    assert 'cancelDrag();' in end                              # 임계값 미만 → 원위치
    snap = js[js.index('function cancelDrag()'):js.index('// DOM 적용 헬퍼')]
    assert "d.el.style.transform = 'translateX(0px)';" in snap
    assert 'resetContentStyle(d.el);' in snap
    # 넘김 확정이면 화면 스크립트의 달 이동으로 이어 준다 (드래그 위치에서 계속)
    assert 'commit = { dx: d.dx, dir: d.dir, pane: d.pane, rect: d.rect };' in end
    assert 'window.swipeMonth(commit.dir);' in end


def test_drag_direction_follows_the_finger():
    """드래그는 손가락이 가는 쪽으로 그대로 따라와야 한다.
    (방향 판정이 뒤집히면 실제 이동이 0.28배로 줄어 넘김이 되지 않는다 — 실제로 있었던 버그)"""
    js = read(ROUTER)
    move = js[js.index("document.addEventListener('touchmove'"):js.index("document.addEventListener('touchend'")]
    assert 'const inDir = dir > 0 ? dx < 0 : dx > 0;' in move
    assert 'const moved = inDir ? dx : dx * 0.28;' in move
    assert 'drag.dx = moved;' in move
    # 확정 판정도 그 값으로 한다 (화면 폭의 16%, 56~110px 사이)
    end = js[js.index("document.addEventListener('touchend'"):js.index("document.addEventListener('click'")]
    assert 'Math.abs(d.dx) >= Math.min(110, Math.max(56, window.innerWidth * 0.16))' in end


def test_first_boot_waits_for_page_script_without_console_error():
    """defer 스크립트가 도는 동안 readyState 가 이미 'interactive' 라서 router 가 화면 스크립트보다
    먼저 붙을 수 있다. 그때 '알 수 없는 화면' 콘솔 에러를 남기지 않고, 등록될 때 registerPage 가 그린다."""
    core = read(CORE)
    fn = core[core.index('mountPage: function () {'):core.index('// 내역 한 줄')]
    assert "if (document.readyState !== 'complete') return;" in fn
    assert "console.error('알 수 없는 화면:', cfg.page);" in fn          # 진짜 모르는 화면은 그대로 알린다
    assert 'this.booted = true;' in fn                                   # 등록되면 스스로 그리도록


def test_ghost_and_pane_are_fixed_and_clipped():
    """옛 화면 그림자와 들어오는 새 화면은 fixed + overflow hidden 이라 문서 크기에 영향을 주지 않는다."""
    css = read(CSS)
    rule = next(line for line in css.splitlines() if line.startswith('#gb-slide-ghost, #gb-slide-pane'))
    assert 'position: fixed' in rule and 'overflow: hidden' in rule and 'pointer-events: none' in rule
    js = read(ROUTER)
    assert "ghost.id = 'gb-slide-ghost';" in js and "pane.id = 'gb-slide-pane';" in js
    # 복제본의 id·script 는 걷어 낸다 (같은 id 두 개·스크립트 중복 실행 방지)
    clone = js[js.index('function cloneInner(el)'):js.index('function makeGhost(')]
    assert "querySelectorAll('[id]')" in clone and "querySelectorAll('script')" in clone


# ---------------------------------------------------------------- 2. 달력 탭: 화면 전체가 함께 넘어간다
def test_calendar_template_keeps_sum_and_daily_list_in_one_page():
    html = read(CAL_HTML)
    assert 'id="cal-body"' in html
    body = html[html.index('id="cal-body"'):]
    for part in ('id="cal-month-sum"', 'id="cal-grid"', 'id="daily-tx-list"'):
        assert part in body, part              # 월 합계·그리드·하단 내역이 한 덩어리
    assert 'calendar-slider' not in html       # 그리드만 도는 옛 슬라이더는 없다


def test_calendar_uses_the_shared_page_slide():
    js = read(CAL_JS)
    assert 'calendar-slider' not in js
    assert 'window.slidePageShift(dir, run);' in js
    assert 'window.swipeMonth = (dir) => window.shiftMonth(dir);' in js
    # 앞뒤 달은 미리 받아 두어 기다림 없이 넘어간다
    assert 'function prefetchNeighbors()' in js
    assert 'window.fetchMonthData(t.y, t.m)' in js
    # 그리드·월 합계·하단 내역을 모두 새 달로 갱신한다
    paint = js[js.index('function paintMonth(y, m, data, keepDate)'):js.index('async function showMonth(')]
    for call in ("grid.innerHTML = window.renderCalendarGrid(data);", 'renderMonthSum(data);', 'window.selectDate(window.selectedDate);'):
        assert call in paint, call
    show = js[js.index('async function showMonth(y, m, keepDate)'):js.index('] = initialData;')]
    assert show.count('paintMonth(') >= 2                       # 캐시가 있든 없든 같은 그림으로 그린다


def test_calendar_page_renders_one_month_grid(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/calendar').get_data(as_text=True)
    assert 'id="cal-grid"' in html and 'id="cal-body"' in html
    assert 'calendar-slider' not in html


# ---------------------------------------------------------------- 3. 인접 달 프리페치
def test_pages_prefetch_neighbor_months():
    core = read(CORE)
    assert 'window.prefetchNeighbors = function(fetchOne, y, m)' in core
    assert 'requestIdleCallback' in core
    for path, api in [('static/js/pages/home.js', '/api/home_data'), ('static/js/pages/analysis.js', '/api/analysis_data')]:
        js = read(path)
        assert 'function prefetchNeighbors()' in js, path
        assert f'`{api}?year=${{y}}&month=${{m}}`' in js, path
        assert 'prefetchNeighbors();' in js, path


# ---------------------------------------------------------------- 4. 문법 검사에 쓰는 JS 목록
def test_all_js_files_parse_with_esprima():
    """화면 스크립트 전체가 문법 오류 없이 파싱되는지 (배포 전 확인과 같은 검사)."""
    esprima = __import__('esprima')
    targets = []
    for base in ('static/js', 'static'):
        for dirpath, _, files in os.walk(os.path.join(ROOT, base)):
            for name in files:
                if name.endswith('.js') and 'vendor' not in dirpath:
                    path = os.path.join(dirpath, name)
                    if path not in targets:
                        targets.append(path)
    assert len(targets) >= 10
    for path in targets:
        with open(path, encoding='utf-8') as f:
            source = f.read()
        try:
            esprima.parseScript(source)
        except Exception as e:                                  # noqa: BLE001 - 문법 오류를 그대로 보여 준다
            raise AssertionError(f'{os.path.relpath(path, ROOT)}: {e}')
