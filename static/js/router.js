/* router.js — 화면 전환(SPA)
   하단 탭/링크/폼 제출을 가로채 #app-content 만 바꾸고, 화면 스크립트를 다시 실행한다.
   월 이동 헤더·테마 전환·알림 종 버튼도 여기서 붙인다.
   같은 탭 안의 달 이동은 진짜 뷰페이저처럼 넘긴다(gbSlideShift): 손가락 드래그 → 옛 화면이 밀려 나가고
   새 화면이 반대편에서 들어온다. */
(function () {

        // 탭(홈/달력/내역/분석) 간에 마지막으로 보던 연/월을 공유하기 위한 저장소. 없으면(=null) "오늘".
        window.MONTH_TABS = ['/home', '/calendar', '/transactions', '/analysis'];


        // 마지막으로 보던 탭/페이지를 기억해서, PWA 아이콘 실행 등 start_url("/")로
        // 새로 진입할 때 그 페이지부터 이어서 보여줄 수 있도록 한다 (bootstrap.html에서 사용).
        const REMEMBERED_PREFIXES = ['/home', '/calendar', '/transactions', '/analysis', '/settings', '/mypage'];
        function saveLastPage(pathWithSearch) {
            const path = pathWithSearch.split('?')[0];
            const ok = path === '/' || REMEMBERED_PREFIXES.some(p => path === p || path.startsWith(p + '/'));
            if (ok) localStorage.setItem('gb_last_page', pathWithSearch);
        }

        // 하단 탭: 다른 탭으로 가면 보던 연/월을 이어서, 같은 탭을 다시 누르면 오늘로 초기화.
        window.navigateTab = function(basePath) {
            const currentPath = window.location.pathname === '/' ? '/home' : window.location.pathname;
            if (currentPath === basePath) {
                window.clearStoredMonth();
                navigate(basePath);
                return;
            }
            const stored = window.MONTH_TABS.includes(basePath) ? window.getStoredMonth() : null;
            navigate(stored ? `${basePath}?year=${stored.y}&month=${stored.m}` : basePath);
        };

        window.openMonthPicker = function(currentY, currentM) {
            document.getElementById('global_month_input').value = `${currentY}-${String(currentM).padStart(2, '0')}`;
            document.getElementById('global-month-picker').showModal();
        };
        window.jumpToMonth = function() {
            const val = document.getElementById('global_month_input').value;
            if (!val) return;
            const [y, m] = val.split('-').map(v => parseInt(v, 10));
            document.getElementById('global-month-picker').close();
            window.setStoredMonth(y, m);
            if (typeof window.onMonthJump === 'function') { window.onMonthJump(y, m); return; }
            navigate(`${window.location.pathname}?year=${y}&month=${m}`);
        };

        // 테마 변경 (설정 화면에서 호출)
        window.setTheme = function(mode) {
            try {
                if (mode === 'light' || mode === 'dark') localStorage.setItem('gb_theme', mode);
                else localStorage.removeItem('gb_theme');
            } catch (e) {}
            if (mode === 'light' || mode === 'dark') document.documentElement.setAttribute('data-theme', mode);
            else document.documentElement.removeAttribute('data-theme');
            window.syncThemeColor();
            window.applyChartTheme();
            navigate(window.location.pathname + window.location.search, false);
        };
        window.syncThemeColor = function() {
            const meta = document.getElementById('meta-theme-color');
            const bg = window.cssVar('--bg') || '#F8FAFC';
            if (meta) meta.setAttribute('content', bg);
            // 안드로이드 앱(v2.0+)은 theme-color 를 모르므로 상태바 뒤 색을 직접 알려준다
            if (window.GagyebbuuAndroid && window.GagyebbuuAndroid.setBarColor) window.GagyebbuuAndroid.setBarColor(bg);
        };
        window.syncThemeColor();
        if (window.matchMedia) {
            window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
                if (!document.documentElement.getAttribute('data-theme')) {
                    window.syncThemeColor(); window.applyChartTheme();
                    navigate(window.location.pathname + window.location.search, false);
                }
            });
        }

        window.mountBell = function() {
            const holder = document.getElementById('gb-badge');
            const bar = document.querySelector('#app-content .appbar');
            if (!holder || !bar || bar.querySelector('.bell-btn') || window.location.pathname === '/notifications') return;
            const count = (parseInt(holder.dataset.unread, 10) || 0) + (parseInt(holder.dataset.detected, 10) || 0);
            const a = document.createElement('a');
            a.href = '/notifications';
            a.className = 'icon-btn bell-btn';
            a.setAttribute('aria-label', count ? `알림 ${count}개` : '알림');
            a.innerHTML = ((window.ICONS && window.ICONS.bell) || '') + (count ? `<span class="bell-badge">${count > 99 ? '99+' : count}</span>` : '');
            const settings = bar.querySelector('a[href="/settings"]');
            if (settings) bar.insertBefore(a, settings);
            else bar.appendChild(a);
        };

        window.toggleSlide = function(wrapperId, arrowId) {
            const wrapper = document.getElementById(wrapperId);
            const arrow = document.getElementById(arrowId);
            if (wrapper) wrapper.classList.toggle('open');
            if (arrow) arrow.classList.toggle('open');
        };

        // 화면 전환 중 보여줄 뼈대 (실제 레이아웃과 비슷한 모양). 화면별 뼈대는 core.js 의 pageSkeleton 이 만든다.
        function pageOf(urlStr) {
            try {
                const path = new URL(urlStr, window.location.origin).pathname;
                return { '/home': 'home', '/': 'home', '/calendar': 'calendar', '/transactions': 'transactions', '/analysis': 'analysis' }[path] || '';
            } catch (e) { return ''; }
        }
        function getSkeletonHtml(urlStr) {
            if (window.pageSkeleton) return window.pageSkeleton(pageOf(urlStr));
            const bar = (h, w = '100%', mb = 12, r = 8) => `<div class="skeleton" style="height:${h}px;width:${w};margin-bottom:${mb}px;border-radius:${r}px"></div>`;
            const card = inner => `<div class="card">${inner}</div>`;
            return `<div class="appbar">${bar(28, '40%', 0)}</div>` +
                card(bar(14, '30%') + bar(40, '60%') + bar(10, '100%', 0, 999)) +
                card(bar(16, '35%') + bar(160, '100%', 0, 12)) +
                card(bar(16, '35%') + bar(44) + bar(44) + bar(44, '100%', 0));
        }
        // 슬라이드로 들어오는 '새 화면'은 앱바를 빼고 본문 모양만 그린다 (앱바는 고정된 그대로 둔다).
        function getBodySkeletonHtml(urlStr) {
            if (window.pageSkeleton) return window.pageSkeleton(pageOf(urlStr), true);
            const bar = (h, w = '100%', mb = 12, r = 8) => `<div class="skeleton" style="height:${h}px;width:${w};margin-bottom:${mb}px;border-radius:${r}px"></div>`;
            const card = inner => `<div class="card">${inner}</div>`;
            return card(bar(14, '30%') + bar(40, '60%') + bar(10, '100%', 0, 999)) +
                card(bar(16, '35%') + bar(160, '100%', 0, 12)) +
                card(bar(16, '35%') + bar(44) + bar(44) + bar(44, '100%', 0));
        }

        /* ===================== 달 이동 슬라이드 엔진 =====================
           실제 모바일 앱(뷰페이저)처럼 넘긴다.

           1) 손가락 드래그(touchmove): #app-content 가 손가락을 따라 translateX 로 실시간 이동하고,
              반대편에서 새 달 화면(#gb-slide-pane, 스켈레톤)이 같은 거리만큼 따라 들어온다.
           2) 임계값 미만에서 손을 떼면(touchend) 탄성 있게 제자리(translateX(0))로 돌아온다.
           3) 넘김이 확정되면 옛 화면이 화면 밖까지 밀려 나가고 새 화면이 뷰포트 안으로 들어온다.
              전환이 끝나면 인라인 스타일을 전부 지워 원래 레이아웃(100% 폭, 정상 여백)으로 되돌린다.
           4) 연속으로 넘기면 이전 전환의 타이머/고스트/팬을 즉시 취소·정리한다.
              (옛 타이머가 새 화면의 transform·opacity·width·min-height 를 건드리면 화면 핏이 깨진다) */
        const SLIDE_MS = 280;
        const SLIDE_EASE = 'cubic-bezier(.22, .61, .36, 1)';

        let slide = null;    // 진행 중인 전환 {el, ghost, pane, timer}
        let drag = null;     // 진행 중인 드래그 {el, rect, dir, dx, pane}
        let commit = null;   // 드래그로 넘김 확정 → 화면 스크립트의 slidePageShift 가 이어 받는다
        let dragSeq = 0;     // 늦게 도착한 정리 타이머가 새 전환을 건드리지 않게 하는 번호표

        function contentEl() { return document.getElementById('app-content'); }
        // 슬라이드 대상은 앱바를 뺀 본문(#gb-page)이다 — 상단 앱바는 sticky 로 화면 맨 위에 남는다.
        function pageBodyEl() { return document.getElementById('gb-page') || contentEl(); }
        function appbarEl() {
            const ac = contentEl();
            if (!ac) return null;
            return Array.from(ac.children).find(n => n.classList && n.classList.contains('appbar')) || null;
        }
        function appbarBottom() {
            const bar = appbarEl();
            return bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;
        }
        // 고정된 앱바가 실제로 가리는 높이 (안전영역·여백 포함). 내역의 오늘 자동 스크롤이 이 값을 쓴다.
        window.appbarHeight = function () {
            const bar = appbarEl();
            return bar ? Math.round(bar.getBoundingClientRect().height) : 0;
        };
        // 스크롤이 시작되면 앱바에 얇은 구분선(.stuck)을 주고, 앱바가 가리는 높이를 CSS 변수(--gb-appbar-h)로
        // 알린다 (내역의 .date-head scroll-margin-top 이 이 값을 쓴다).
        let appbarRaf = 0;
        function syncAppbar() {
            const bar = appbarEl();
            const root = document.documentElement;
            if (!bar) { root.style.removeProperty('--gb-appbar-h'); return; }
            bar.classList.toggle('stuck', window.scrollY > 1);
            root.style.setProperty('--gb-appbar-h', Math.round(bar.getBoundingClientRect().height) + 'px');
        }
        window.syncAppbar = syncAppbar;
        window.addEventListener('scroll', function () {
            if (appbarRaf) return;
            appbarRaf = requestAnimationFrame(function () { appbarRaf = 0; syncAppbar(); });
        }, { passive: true });
        window.addEventListener('resize', function () { syncAppbar(); });
        window.addEventListener('orientationchange', function () { syncAppbar(); });
        // 고정된 앱바 안에서는 월 표시만 새 달로 바뀐다 (탭 이름·알림·설정 버튼은 제자리에).
        function swapAppbarLabel() {
            const bar = appbarEl();
            if (!bar) return;
            bar.querySelectorAll('.month-nav .label').forEach(function (l) {
                l.classList.remove('gb-label-swap');
                void l.offsetWidth;
                l.classList.add('gb-label-swap');
            });
        }
        function removeNode(n) { if (n && n.parentNode) n.parentNode.removeChild(n); }

        // 전환이 남긴 인라인 스타일을 전부 지운다. transform:none 을 남겨 두면
        // 나중에 열리는 시트(position:fixed)의 기준이 바뀌고, 폭/최소높이가 남으면 화면 핏이 어긋난다.
        function resetContentStyle(el) {
            if (!el) return;
            el.style.transition = '';
            el.style.removeProperty('transform');
            el.style.removeProperty('opacity');
            el.style.removeProperty('width');
            el.style.removeProperty('min-height');
            el.classList.remove('gb-sliding');
            el.classList.remove('page-enter');
        }

        function finishSlide() {
            if (!slide) return;
            clearTimeout(slide.timer);
            removeNode(slide.ghost);
            removeNode(slide.pane);
            resetContentStyle(slide.el);
            slide = null;
        }

        // 이전 전환이 남긴 타이머·고스트·팬·인라인 스타일을 즉시 정리한다 (keepPane 은 넘겨받아 계속 쓴다).
        function cancelTransitions(keepPane) {
            dragSeq++;
            if (slide) {
                clearTimeout(slide.timer);
                removeNode(slide.ghost);
                if (slide.pane !== keepPane) removeNode(slide.pane);
                resetContentStyle(slide.el);
                slide = null;
            }
            if (drag) {
                if (drag.pane !== keepPane) removeNode(drag.pane);
                resetContentStyle(drag.el);
                drag = null;
            }
        }
        window.gbCancelTransitions = cancelTransitions;

        // 화면 본문의 위치·폭을 재 둔다 (고스트/팬을 같은 자리에 겹쳐 놓기 위해).
        // barBottom: 고정된 앱바의 아랫변(뷰포트 좌표). 고스트·팬은 이 아래부터만 덮어 앱바를 가리지 않는다.
        function baseRect(el) {
            const r = el.getBoundingClientRect();
            return { left: r.left, width: r.width, top: r.top, scrollY: window.scrollY, barBottom: appbarBottom() };
        }

        function cloneInner(el) {
            const box = document.createElement('div');
            box.innerHTML = el.innerHTML;
            // 같은 id 가 잠시 두 개가 되면 화면 스크립트의 getElementById 가 엉뚱한 노드를 잡는다.
            // 복제본에서는 id·script 를 걷어 낸다 (보여 주기만 하는 그림자다).
            box.querySelectorAll('[id]').forEach(n => n.removeAttribute('id'));
            box.querySelectorAll('script').forEach(n => n.remove());
            return box;
        }

        // 넘기기 직전 화면(본문)의 스냅숏 (새 화면을 그리는 동안 옛 화면을 그대로 덮는다)
        function makeGhost(el, rect, dx) {
            const ghost = document.createElement('div');
            ghost.id = 'gb-slide-ghost';
            ghost.setAttribute('aria-hidden', 'true');
            ghost.style.top = rect.barBottom + 'px';           // 앱바는 덮지 않는다 (고정)
            const inner = document.createElement('div');
            inner.className = 'gb-slide-ghost-inner';
            inner.style.left = rect.left + 'px';
            inner.style.width = rect.width + 'px';
            inner.style.top = (rect.top - rect.barBottom) + 'px';
            inner.appendChild(cloneInner(el));
            ghost.appendChild(inner);
            ghost.style.transform = `translateX(${dx || 0}px)`;
            document.body.appendChild(ghost);
            return ghost;
        }

        // 반대편에서 들어오는 새 화면(본문) (드래그 중에는 스켈레톤, 넘김 확정 뒤에는 새 화면 스냅숏)
        function makePane(rect, html) {
            const pane = document.createElement('div');
            pane.id = 'gb-slide-pane';
            pane.setAttribute('aria-hidden', 'true');
            pane.style.top = rect.barBottom + 'px';            // 앱바 바로 아래부터 들어온다
            const inner = document.createElement('div');
            inner.className = 'gb-slide-pane-inner';
            inner.style.left = rect.left + 'px';
            inner.style.width = rect.width + 'px';
            inner.style.top = (rect.top - rect.barBottom) + 'px';
            inner.innerHTML = html || '';
            pane.appendChild(inner);
            document.body.appendChild(pane);
            return pane;
        }

        function fillPane(pane, el) {
            if (!pane) return;
            const inner = pane.querySelector('.gb-slide-pane-inner');
            if (!inner) return;
            inner.innerHTML = '';
            inner.appendChild(cloneInner(el));
        }

        /* 진짜 페이지 전환. 화면 스크립트는 run() 안에서 새 달 내용(스켈레톤 또는 캐시된 화면)을 그린다.
           dir > 0: 다음 달 (새 화면이 오른쪽에서 들어오고 지금 화면은 왼쪽으로 나간다)
           dir < 0: 이전 달 (반대) */
        window.gbSlideShift = function (dir, run) {
            const el = pageBodyEl();                                   // 앱바를 뺀 본문만 움직인다
            if (!el || !dir || (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches)) {
                cancelTransitions();
                if (run) run();
                swapAppbarLabel();
                syncAppbar();
                return;
            }
            const c = (commit && commit.dir === dir) ? commit : null;
            commit = null;
            const startDx = c ? c.dx : 0;                        // 드래그로 이미 움직여 둔 거리
            const carriedPane = c ? c.pane : null;
            const rect = (c && c.rect) || baseRect(el);

            cancelTransitions(carriedPane);                       // 이전 전환 정리 (지금 쓰는 팬은 남긴다)
            const ghost = makeGhost(el, rect, startDx);           // 옛 화면(본문)을 덮어 둔다
            el.classList.remove('page-enter');
            try { if (run) run(); } catch (e) { console.error('월 이동에 실패했습니다', e); }
            swapAppbarLabel();                                    // 앱바는 그대로, 월 표시만 새 달로
            syncAppbar();
            const pane = carriedPane || makePane(rect, '');
            fillPane(pane, el);                                   // 팬 = 새 화면 그림자

            const vw = window.innerWidth;
            const outX = dir > 0 ? -vw : vw;
            const inX = dir > 0 ? vw + startDx : -vw + startDx;

            el.classList.add('gb-sliding');
            el.style.transition = 'none';
            el.style.transform = `translateX(${startDx}px)`;
            ghost.style.transition = 'none';
            ghost.style.transform = `translateX(${startDx}px)`;
            pane.style.transition = 'none';
            pane.style.transform = `translateX(${inX}px)`;
            void el.offsetWidth;

            slide = { el: el, ghost: ghost, pane: pane, timer: 0 };
            requestAnimationFrame(function () {
                if (!slide) return;
                el.style.transition = `transform ${SLIDE_MS}ms ${SLIDE_EASE}`;
                ghost.style.transition = `transform ${SLIDE_MS}ms ${SLIDE_EASE}`;
                pane.style.transition = `transform ${SLIDE_MS}ms ${SLIDE_EASE}`;
                el.style.transform = `translateX(${outX}px)`;
                ghost.style.transform = `translateX(${outX}px)`;
                pane.style.transform = 'translateX(0px)';
                slide.timer = setTimeout(finishSlide, SLIDE_MS + 60);
            });
        };

        // 임계값 미만에서 손을 뗐을 때: 탄성 있게 제자리로 되돌린다
        function cancelDrag() {
            const d = drag;
            drag = null;
            if (!d) return;
            const seq = ++dragSeq;
            d.el.style.transition = `transform ${SLIDE_MS}ms ${SLIDE_EASE}`;
            d.el.style.transform = 'translateX(0px)';
            if (d.pane) {
                d.pane.style.transition = `transform ${SLIDE_MS}ms ${SLIDE_EASE}`;
                d.pane.style.transform = `translateX(${d.dir > 0 ? window.innerWidth : -window.innerWidth}px)`;
            }
            setTimeout(function () {
                removeNode(d.pane);
                if (seq !== dragSeq) return;                       // 그사이 새 전환이 시작됐다 (그 화면 스타일은 건드리지 않는다)
                resetContentStyle(d.el);
            }, SLIDE_MS + 40);
        }

        // DOM 적용 헬퍼: 화면 이동 시 #app-content 와 하단 탭만 바꾼다
        function applyDOM(html, url, push) {
            const parser = new DOMParser();
            const doc = parser.parseFromString(html, 'text/html');

            cancelTransitions();                                  // 떠나는 화면의 전환 상태를 남기지 않는다
            commit = null;

            document.title = doc.title;
            if (window.appCharts) Object.values(window.appCharts).forEach(c => c && c.destroy());
            window.appCharts = {};
            if (window.txObserver) window.txObserver.disconnect();
            window.onTxChanged = null;
            window.onMonthJump = null;
            window.swipeMonth = null;
            window.txSheetDefaultDate = null;
            window.GB_CFG = null;  // 새 화면이 자기 설정을 다시 넣는다 (예전 값이 남아 있으면 안 된다)

            document.getElementById('app-content').innerHTML = doc.getElementById('app-content').innerHTML;

            // 새 화면이 살짝 떠오르며 자리 잡게 (덜컥 바뀌는 느낌 제거)
            const content = document.getElementById('app-content');
            resetContentStyle(content);
            void content.offsetWidth;
            content.classList.add('page-enter');

            const docNav = doc.getElementById('nav-container');
            if (docNav) document.getElementById('nav-container').innerHTML = docNav.innerHTML;

            if (push) window.history.pushState({path: url}, '', url);
            saveLastPage(window.location.pathname + window.location.search);
            window.scrollTo(0, 0);
            window.refreshingCount = 0;
            window.markRefreshing(null, false);
            window.mountBell();

            const scripts = document.getElementById('app-content').querySelectorAll('script');
            scripts.forEach(s => {
                const newScript = document.createElement('script');
                Array.from(s.attributes).forEach(attr => newScript.setAttribute(attr.name, attr.value));
                newScript.appendChild(document.createTextNode(s.innerHTML));
                s.parentNode.replaceChild(newScript, s);
            });

            // 화면 스크립트가 남긴 GB_CFG 로 그 화면을 깨우고, 앞 화면의 리스너를 정리한다
            window.GB.mountPage();
            syncAppbar();                                          // 새 화면의 앱바 높이·구분선 상태
        }

        async function navigate(url, pushState = true) {
            const bar = document.getElementById('nprogress');
            bar.style.transition = 'transform 0.2s ease';
            bar.style.transform = 'scaleX(0.4)';

            cancelTransitions();
            document.getElementById('app-content').innerHTML = getSkeletonHtml(url);

            try {
                const response = await fetch(url);

                if (response.url && response.url.includes('/login') && !window.location.pathname.includes('/login')) {
                    localStorage.removeItem('jwt_token');
                    window.location.href = '/login';
                    return;
                }

                const html = await response.text();
                applyDOM(html, url, pushState);
            } catch (err) {
                if (err === 'Server Error') {
                    if (bar) bar.style.transform = 'scaleX(0)';
                    return;
                }
                if (navigator.onLine === false) {
                    document.getElementById('app-content').innerHTML = `<div class="card" style="margin-top: 40px;"><div class="empty">오프라인이라 이 화면을 불러오지 못했어요.<br>연결되면 자동으로 다시 불러올게요.</div></div>`;
                    if (pushState) window.history.pushState({path: url}, '', url);
                    return;
                }
                window.location.href = url;
            }
            finally { bar.style.transform = 'scaleX(1)'; setTimeout(() => { bar.style.transition = 'none'; bar.style.transform = 'scaleX(0)'; }, 300); }
        }
        window.navigate = navigate;

        window.mountBell();
        syncAppbar();                                          // 첫 화면의 앱바 높이·구분선 상태

        window.addEventListener('popstate', (e) => { if (e.state) navigate(window.location.pathname + window.location.search, false); });

        /* ===== 좌우 스와이프로 달 이동 (홈·달력·내역·분석) =====
           오른쪽→왼쪽: 다음 달, 왼쪽→오른쪽: 이전 달.
           시트·모달, 가로 스크롤 영역(칩·차트), 입력칸 위에서는 달을 넘기지 않는다.
           달력도 이제 화면 전체가 넘어가므로 달력 그리드는 막지 않는다. */
        const SWIPE_BLOCKED = '.appbar, .sheet, .sheet-overlay, dialog, input, textarea, select, .chips, .type-chips, .search-box, #filter-panel, canvas, .chart-box, table, [data-no-swipe]';
        const SWIPE_MIN_X = 64;      // 이만큼 옆으로 밀어야 달이 넘어간다 (px)
        const SWIPE_SLOPE = 1.6;     // 세로 스크롤과 헷갈리지 않게: 가로 이동이 세로의 1.6배 이상일 때만
        let swipeStart = null;

        function swipePageActive() {
            const path = window.location.pathname === '/' ? '/home' : window.location.pathname;
            return window.MONTH_TABS.includes(path) && typeof window.swipeMonth === 'function';
        }

        document.addEventListener('touchstart', e => {
            swipeStart = null;
            if (drag) cancelDrag();
            if (e.touches.length !== 1) return;
            if (!swipePageActive()) return;
            if (document.querySelector('.sheet.active, .sheet.open, dialog[open]')) return;
            const target = e.target;
            if (target.closest && target.closest(SWIPE_BLOCKED)) return;
            // 앞 전환이 아직 돌고 있으면 지금 정리한다 (연속 스와이프에서 옛 타이머가 새 화면을 건드리지 않게)
            if (slide) finishSlide();
            swipeStart = { x: e.touches[0].clientX, y: e.touches[0].clientY };
        }, { passive: true });

        document.addEventListener('touchcancel', () => {
            swipeStart = null;
            if (drag) cancelDrag();
        }, { passive: true });

        // 손가락을 따라 화면이 실시간으로 움직이는 구간
        document.addEventListener('touchmove', e => {
            const start = swipeStart;
            if (!start || e.touches.length !== 1 || !swipePageActive()) return;
            const t = e.touches[0];
            const dx = t.clientX - start.x, dy = t.clientY - start.y;
            if (!drag) {
                if (Math.abs(dx) < 8) return;
                if (Math.abs(dx) < Math.abs(dy) * SWIPE_SLOPE) { swipeStart = null; return; }   // 세로 스크롤
                const el = pageBodyEl();                       // 앱바를 뺀 본문만 따라 움직인다
                if (!el) { swipeStart = null; return; }
                cancelTransitions();
                const rect = baseRect(el);
                drag = { el: el, rect: rect, dir: dx < 0 ? 1 : -1, dx: 0, pane: makePane(rect, getBodySkeletonHtml(window.location.pathname)) };
                el.classList.add('gb-sliding');
                el.classList.remove('page-enter');
                el.style.transition = 'none';
            }
            const dir = drag.dir;
            // 진행 방향(왼쪽으로 밀면 다음 달)으로 고정하고, 반대로 되돌리면 저항만 준다
            const inDir = dir > 0 ? dx < 0 : dx > 0;
            const moved = inDir ? dx : dx * 0.28;
            drag.dx = moved;
            const vw = window.innerWidth;
            drag.el.style.transform = `translateX(${moved}px)`;
            drag.pane.style.transform = `translateX(${dir > 0 ? vw + moved : -vw + moved}px)`;
        }, { passive: true });

        document.addEventListener('touchend', e => {
            const start = swipeStart;
            swipeStart = null;
            if (!e.changedTouches || !e.changedTouches.length) return;

            if (drag) {
                const d = drag;
                if (swipePageActive() && Math.abs(d.dx) >= Math.min(110, Math.max(56, window.innerWidth * 0.16))) {
                    commit = { dx: d.dx, dir: d.dir, pane: d.pane, rect: d.rect };
                    drag = null;
                    try {
                        window.swipeMonth(commit.dir);      // 화면 스크립트가 slidePageShift 로 이어 받는다
                    } catch (err) {
                        console.error('달 이동에 실패했습니다', err);
                        commit = null;
                        cancelTransitions();
                    }
                    // 화면이 전환을 이어받지 못하면(예: 그 달을 그리지 못함) 제자리로 돌려놓는다
                    setTimeout(function () { if (commit) { commit = null; cancelTransitions(); } }, 500);
                    return;
                }
                cancelDrag();
                return;
            }
            if (!start || !swipePageActive()) return;
            const t = e.changedTouches[0];
            const dx = t.clientX - start.x, dy = t.clientY - start.y;
            if (Math.abs(dx) < SWIPE_MIN_X || Math.abs(dx) < Math.abs(dy) * SWIPE_SLOPE) return;
            window.swipeMonth(dx < 0 ? 1 : -1);   // 왼쪽으로 밀면 다음 달
        }, { passive: true });

        document.addEventListener('click', e => {
            if (e.defaultPrevented) return;
            const link = e.target.closest('a');
            if (link && link.origin === window.location.origin && !link.classList.contains('no-spa') && !link.hasAttribute('download') && link.getAttribute('href') && !link.getAttribute('href').startsWith('#') && !link.getAttribute('href').startsWith('javascript')) {
                e.preventDefault();
                navigate(link.href);
            }
        });

        document.addEventListener('submit', async e => {
            if (e.defaultPrevented) return;
            const form = e.target;
            if (form.classList.contains('no-spa')) return;
            e.preventDefault();
            const bar = document.getElementById('nprogress');
            bar.style.transition = 'transform 0.2s ease';
            bar.style.transform = 'scaleX(0.4)';

            const submitter = e.submitter;
            const formData = new FormData(form);
            if (submitter && submitter.name) {
                formData.append(submitter.name, submitter.value);
            }

            const actionUrl = form.getAttribute('action') || window.location.pathname;
            const methodType = (form.getAttribute('method') || 'GET').toUpperCase();

            const url = methodType === 'GET' ? actionUrl + '?' + new URLSearchParams(formData).toString() : actionUrl;

            cancelTransitions();
            document.getElementById('app-content').innerHTML = getSkeletonHtml(url);

            try {
                const response = await fetch(url, { method: methodType, body: methodType === 'POST' ? formData : null });

                const contentType = response.headers.get("content-type");
                if (contentType && contentType.indexOf("application/json") !== -1) {
                    const data = await response.json();
                    if (data.redirect) {
                        return navigate(data.redirect);
                    }
                    // 입력값 오류 등으로 이동할 곳이 없으면 안내 후 현재 화면을 다시 그린다
                    // (스켈레톤 화면에 멈춰 있지 않도록).
                    window.showToast(data.error || '처리하지 못했습니다. 다시 시도해주세요.', 'error');
                    return navigate(window.location.pathname + window.location.search, false);
                } else {
                    const html = await response.text();
                    applyDOM(html, response.url, true);
                }
            } catch (err) {
                if (err === 'Server Error') {
                    if (bar) bar.style.transform = 'scaleX(0)';
                    return;
                }
                form.submit();
            }
            finally { bar.style.transform = 'scaleX(1)'; setTimeout(() => { bar.style.transition = 'none'; bar.style.transform = 'scaleX(0)'; }, 300); }
        });
    
    // 첫 화면: 템플릿이 넘긴 GB_CFG 로 화면 스크립트를 깨운다.
    // defer 스크립트끼리는 순서가 지켜지지만 이 파일이 화면 스크립트(pages/*)보다 먼저 실행되므로,
    // 모든 defer 스크립트가 끝난 뒤(DOMContentLoaded)에 부른다.
    function bootPage() { if (window.GB) window.GB.mountPage(); }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootPage);
    else bootPage();
})();
