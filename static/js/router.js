/* router.js — 화면 전환(SPA)
   하단 탭/링크/폼 제출을 가로채 #app-content 만 바꾸고, 화면 스크립트를 다시 실행한다.
   월 이동 헤더·테마 전환·알림 종 버튼도 여기서 붙인다. */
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
            if (meta) meta.setAttribute('content', window.cssVar('--bg') || '#F8FAFC');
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

        // 안드로이드 앱이면 GitHub 릴리스(android-vX.Y.Z)에서 최신 버전을 확인해 업데이트를 안내한다 (6시간마다)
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

        // DOM 적용 헬퍼: 화면 이동 시 #app-content 와 하단 탭만 바꾼다
        function applyDOM(html, url, push) {
            const parser = new DOMParser();
            const doc = parser.parseFromString(html, 'text/html');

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

            // 새 화면이 위에서 살짝 떠오르며 자리 잡게 (덜컥 바뀌는 느낌 제거)
            const content = document.getElementById('app-content');
            content.style.transition = '';
            content.style.transform = '';
            content.style.opacity = '';
            content.classList.remove('page-enter');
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
        }

        async function navigate(url, pushState = true) {
            const bar = document.getElementById('nprogress');
            bar.style.transition = 'transform 0.2s ease';
            bar.style.transform = 'scaleX(0.4)';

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

        window.addEventListener('popstate', (e) => { if (e.state) navigate(window.location.pathname + window.location.search, false); });

        /* ===== 좌우 스와이프로 달 이동 (홈·달력·내역·분석) =====
           오른쪽→왼쪽: 다음 달, 왼쪽→오른쪽: 이전 달.
           시트·모달, 가로 스크롤 영역(칩·차트), 입력칸, 달력 그리드(자체 스와이프) 위에서는 달을 넘기지 않는다. */
        const SWIPE_BLOCKED = '.sheet, .sheet-overlay, dialog, input, textarea, select, .chips, .type-chips, .search-box, #filter-panel, canvas, .chart-box, table, #calendar-slider-wrapper, [data-no-swipe]';
        const SWIPE_MIN_X = 64;      // 이만큼 옆으로 밀어야 달이 넘어간다 (px)
        const SWIPE_SLOPE = 1.6;     // 세로 스크롤과 헷갈리지 않게: 가로 이동이 세로의 1.6배 이상일 때만
        let swipeStart = null;

        function swipePageActive() {
            const path = window.location.pathname === '/' ? '/home' : window.location.pathname;
            return window.MONTH_TABS.includes(path) && typeof window.swipeMonth === 'function';
        }

        document.addEventListener('touchstart', e => {
            swipeStart = null;
            if (e.touches.length !== 1) return;
            if (!swipePageActive()) return;
            if (document.querySelector('.sheet.active, .sheet.open, dialog[open]')) return;
            const target = e.target;
            if (target.closest && target.closest(SWIPE_BLOCKED)) return;
            swipeStart = { x: e.touches[0].clientX, y: e.touches[0].clientY };
        }, { passive: true });

        document.addEventListener('touchcancel', () => { swipeStart = null; }, { passive: true });

        document.addEventListener('touchend', e => {
            const start = swipeStart;
            swipeStart = null;
            if (!start || !e.changedTouches || !e.changedTouches.length) return;
            if (!swipePageActive()) return;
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
