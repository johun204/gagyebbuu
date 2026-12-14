/* core.js — 화면 공용 도우미
   이스케이프/금액 표기, 색 변환, 토스트, 오프라인 표시, 차트 테마, 서버 요청(fetch) 래퍼,
   그리고 화면 스크립트를 붙이는 페이지 등록기(GB)가 들어 있다.
   여러 번 로드되어도 안전하도록 IIFE 로 감싼다(전역 const 이름 충돌 방지). */
(function () {
    var CFG = window.GB_CONFIG || (window.GB_CONFIG = {});

        // 사용자가 입력한 글자(제목, 메모, 분류명, 닉네임 등)를 innerHTML 템플릿에 넣을 때는
        // 반드시 escapeHtml 로 감싸야 한다. 그렇지 않으면 입력값의 <태그>가 그대로 실행된다(XSS).
        window.escapeHtml = function(s) {
            if (s === null || s === undefined) return '';
            return String(s).replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
        };
        // 사람/분류 색. 서버는 라이트용 색을 주고, 다크 모드에서는 같은 슬롯의 다크용 색으로 바꿔 그린다.
        window.SERIES_DARK = {'#2a78d6': '#3987e5', '#eb6834': '#d95926', '#1baf7a': '#199e70', '#eda100': '#c98500',
                              '#e87ba4': '#d55181', '#008300': '#008300', '#4a3aa7': '#9085e9', '#e34948': '#e66767'};
        window.isDark = function() {
            const t = document.documentElement.getAttribute('data-theme');
            if (t) return t === 'dark';
            return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
        };
        // style 속성에 넣는 색상은 '#RRGGBB' 형식만 허용한다.
        window.safeColor = function(c, fallback) {
            if (!/^#[0-9a-fA-F]{6}$/.test(c || '')) return fallback || 'var(--text-3)';
            c = c.toLowerCase();
            return window.isDark() && window.SERIES_DARK[c] ? window.SERIES_DARK[c] : c;
        };
        // 서버가 돌려준 오류 메시지({error: ...})가 있으면 그것을, 없으면 기본 문구를 돌려준다.
        window.readError = async function(res, fallback) {
            try { const d = await res.clone().json(); if (d && d.error) return d.error; } catch (_) {}
            return fallback;
        };
        window.won = n => `${Math.round(n || 0).toLocaleString()}원`;
        // 축/작은 라벨용 짧은 금액 (예: 3.5만, 120만, 1.2억)
        window.wonShort = function(n) {
            n = Math.round(n || 0);
            const a = Math.abs(n);
            if (a >= 1e8) return (n / 1e8).toFixed(a >= 1e9 ? 0 : 1).replace(/\.0$/, '') + '억';
            if (a >= 1e4) return (n / 1e4).toFixed(a >= 1e5 ? 0 : 1).replace(/\.0$/, '') + '만';
            return n.toLocaleString();
        };
        window.cssVar = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

        // 안드로이드 앱 안에서 열렸는지와 앱 기능.
        //  - v1.0~1.1 (WebView): window.GagyebbuuAndroid 브리지
        //  - v1.2+ (크롬 TWA): 시작 주소의 gb_app=버전. 앱 설정은 intent:// 링크로 열고 로그인 토큰을 넘긴다.
        window.gbApp = (function() {
            try {
                const v = new URLSearchParams(location.search).get('gb_app');
                if (v) { sessionStorage.setItem('gb_app', v); localStorage.setItem('gb_app_version', v); }
            } catch (e) {}
            const b = window.GagyebbuuAndroid;
            if (b && b.appVersion) return { kind: 'webview', version: b.appVersion(), openSettings: () => b.openSettings() };
            const standalone = window.matchMedia && window.matchMedia('(display-mode: standalone)').matches;
            const v = sessionStorage.getItem('gb_app') || (standalone && /Android/i.test(navigator.userAgent) && localStorage.getItem('gb_app_version'));
            if (!v) return null;
            return {
                kind: 'twa', version: v,
                openSettings: () => {
                    const t = encodeURIComponent(localStorage.getItem('jwt_token') || '');
                    window.location.href = `intent://settings?token=${t}#Intent;scheme=gagyebbuu;package=com.johun.gagyebbuu;end`;
                },
            };
        })();
        // 아이콘 SVG 는 템플릿(base.html)이 GB_CONFIG.icons 로 넘겨준다 (Jinja 가 그린 SVG 문자열).
        window.ICONS = CFG.icons || {};

        const originalFetch = window.fetch;
        window.rawFetch = originalFetch; // 외부 주소용 (로그인 토큰을 붙이지 않는다)
        window.fetch = async function(...args) {
            let [resource, config] = args;
            config = config || {};
            const headers = new Headers(config.headers || {});

            const token = localStorage.getItem('jwt_token');
            if (token) headers.set('Authorization', 'Bearer ' + token);
            headers.set('X-Requested-With', 'XMLHttpRequest');

            config.headers = headers;

            const maxRetries = 4;
            let attempt = 0;
            let delay = 500;

            while (attempt <= maxRetries) {
                try {
                    const response = await originalFetch(resource, config);
                    // 서비스워커가 네트워크 대신 저장된 응답을 준 경우 X-GB-Offline 헤더가 붙어 온다
                    if (window.setOffline) window.setOffline(response.headers.get('X-GB-Offline') === '1');

                    if (response.status === 401 && !window.location.pathname.startsWith('/login')) {
                        localStorage.removeItem('jwt_token');
                        window.location.href = '/login';
                        return Promise.reject('Unauthorized');
                    }

                    if (response.status >= 500) {
                        if (attempt < maxRetries) {
                            attempt++;
                            await new Promise(resolve => setTimeout(resolve, delay));
                            delay *= 2;
                            continue;
                        } else {
                            const errorDialog = document.getElementById('db-error-dialog');
                            if (errorDialog && !errorDialog.open) {
                                errorDialog.showModal();
                            }
                            return Promise.reject('Server Error');
                        }
                    }
                    return response;

                } catch (error) {
                    // 오프라인이면 재시도/서버 지연 안내 없이 바로 실패시키고 오프라인 표시만 한다.
                    if (navigator.onLine === false) {
                        if (window.setOffline) window.setOffline(true);
                        throw error;
                    }
                    if (attempt < maxRetries) {
                        attempt++;
                        await new Promise(resolve => setTimeout(resolve, delay));
                        delay *= 2;
                        continue;
                    } else {
                        const errorDialog = document.getElementById('db-error-dialog');
                        if (errorDialog && !errorDialog.open) {
                            errorDialog.showModal();
                        }
                        throw error;
                    }
                }
            }
        };
    
        window.getDowStr = function(dateStr) {
            const days = ['일','월','화','수','목','금','토'];
            const d = new Date(dateStr + 'T00:00:00');
            return `${d.getMonth() + 1}월 ${d.getDate()}일 ${days[d.getDay()]}요일`;
        };

        window.formatNumber = function(input) {
            if (!input) return;
            let val = input.value.replace(/[^0-9]/g, '');
            input.value = val === '' ? '' : parseInt(val, 10).toLocaleString();
        };

        window.showToast = function(message, type) {
            const container = document.getElementById('toast-container');
            if (!container || !message) return;
            const toast = document.createElement('div');
            toast.className = 'toast' + (type === 'error' ? ' toast-error' : type === 'success' ? ' toast-success' : '');
            toast.textContent = message;
            container.appendChild(toast);
            requestAnimationFrame(() => toast.classList.add('show'));
            setTimeout(() => {
                toast.classList.remove('show');
                setTimeout(() => toast.remove(), 250);
            }, 2600);
        };

        // 이전 데이터를 보여준 채 최신 데이터를 불러오는 동안: 해당 영역을 흐리게 + 상단에 '불러오는 중' 표시
        //  quiet: 화면 안에 스켈레톤을 따로 보여 주는 경우(월 이동 등)에는 위쪽 알약을 띄우지 않는다.
        window.refreshingCount = 0;
        window.markRefreshing = function(el, on, quiet) {
            if (el) el.classList.toggle('is-refreshing', on);
            if (quiet) return;
            window.refreshingCount = Math.max(0, window.refreshingCount + (on ? 1 : -1));
            const pill = document.getElementById('refresh-pill');
            if (pill) pill.classList.toggle('show', window.refreshingCount > 0);
        };

        // 달 이동처럼 같은 탭 안에서 내용이 바뀔 때: 지금 화면이 진행 방향으로 화면 밖까지 밀려 나가고
        // 새 화면이 반대편에서 뷰포트 안으로 들어온다 (진짜 뷰페이저 전환).
        // 실제 애니메이션·정리·연속 전환 취소는 router.js 의 gbSlideShift 가 맡는다.
        // run() 은 새 달 내용(스켈레톤 또는 캐시된 화면)을 그려 두면 된다.
        window.slidePageShift = function(dir, run) {
            if (typeof window.gbSlideShift === 'function') { window.gbSlideShift(dir, run); return; }
            run();
        };

        // 스켈레톤 조각: 탭 이동(router)과 월 이동(각 화면)이 같은 모양을 쓴다.
        window.sk = {
            line: function(h, w, mb, r) {
                return `<div class="skeleton" style="height:${h}px;width:${w || '100%'};margin-bottom:${mb === undefined ? 12 : mb}px;border-radius:${r === undefined ? 8 : r}px"></div>`;
            },
            row: function() {
                return '<div class="sk-row"><div class="skeleton sk-avatar"></div><div class="grow">' +
                    '<div class="skeleton" style="height:12px;width:58%;margin-bottom:6px"></div>' +
                    '<div class="skeleton" style="height:10px;width:38%"></div></div>' +
                    '<div class="skeleton" style="height:12px;width:56px"></div></div>';
            },
            rows: function(n) { return window.sk.row().repeat(n || 5); },
        };
        // 이웃 달 데이터를 미리 받아 두면 화살표·스와이프가 곧바로 넘어간다.
        // (한가할 때 두 달만 조용히 받아 두고, 실패하면 그냥 다음에 받는다)
        window.prefetchNeighbors = function(fetchOne, y, m) {
            const go = function() {
                const p = window.getPrevMonth(y, m), n = window.getNextMonth(y, m);
                try { fetchOne(p.y, p.m); fetchOne(n.y, n.m); } catch (e) {}
            };
            if (window.requestIdleCallback) window.requestIdleCallback(go, { timeout: 1200 });
            else setTimeout(go, 350);
        };

        // 화면 종류별 뼈대 (탭을 바꾸거나 달을 바꿀 때 실제 레이아웃과 비슷하게)
        //  bodyOnly=true: 앱바를 뺀 본문만 그린다. 달 이동 슬라이드에서 고정된 앱바 아래로 들어오는 새 화면 조각용.
        window.pageSkeleton = function(page, bodyOnly) {
            const sk = window.sk, card = inner => `<div class="card">${inner}</div>`;
            const appbar = `<div class="appbar">${sk.line(28, '40%', 0)}</div>`;
            let body;
            if (page === 'home') {
                body = card(sk.line(14, '34%', 8) + sk.line(34, '62%', 16) + sk.line(10, '46%', 0, 999)) +
                    card(sk.line(10, '100%', 0, 999)) + card(sk.line(14, '30%') + sk.line(40, '100%', 8) + sk.line(40, '100%', 0));
            } else if (page === 'analysis') {
                body = `<div class="tiles">${'<div class="tile skeleton" style="height:78px;border:none"></div>'.repeat(3)}</div>` +
                    card(sk.line(14, '28%') + sk.line(26, '48%', 10) + sk.line(58, '100%', 0, 10)) +
                    card(sk.line(14, '30%') + sk.line(150, '100%', 0, 12));
            } else if (page === 'calendar') {
                body = `<div class="sk-cal">${'<div class="skeleton" style="height:58px"></div>'.repeat(35)}</div>` +
                    card(sk.line(14, '34%') + sk.rows(2));
            } else if (page === 'transactions') {
                body = `<div class="skeleton" style="height:44px;border-radius:12px;margin-bottom:12px"></div>` +
                    `<div class="sk-head">${sk.line(10, '96px', 0)}</div><div class="day-group list">${sk.rows(6)}</div>`;
            } else {
                body = card(sk.line(14, '30%') + sk.line(40, '60%') + sk.line(10, '100%', 0, 999)) +
                    card(sk.line(16, '35%') + sk.line(160, '100%', 0, 12));
            }
            return (bodyOnly ? '' : appbar) + body;
        };

        // 오프라인 표시 (브라우저 online/offline 이벤트 + 실제 요청 실패로 판단)
        window.setOffline = function(off) {
            const was = document.documentElement.classList.contains('is-offline');
            document.documentElement.classList.toggle('is-offline', off);
            if (was && !off && typeof window.onBackOnline === 'function') window.onBackOnline();
        };

        // 연/월 도우미 (화면 스크립트가 로드되자마자 쓰므로 #app-content 보다 앞에 둔다)
        window.getStoredMonth = function() {
            const v = localStorage.getItem('gb_selected_ym');
            if (!v) return null;
            const [y, m] = v.split('-').map(Number);
            if (!y || !m) return null;
            return { y, m };
        };
        window.setStoredMonth = function(y, m) { localStorage.setItem('gb_selected_ym', `${y}-${m}`); };
        window.clearStoredMonth = function() { localStorage.removeItem('gb_selected_ym'); };
        window.getPrevMonth = (y, m) => m === 1 ? {y: y - 1, m: 12} : {y, m: m - 1};
        window.getNextMonth = (y, m) => m === 12 ? {y: y + 1, m: 1} : {y, m: m + 1};

        // '누가' 선택 버튼 묶음: data-value 가 같은 버튼을 활성화하고 숨은 입력값을 맞춘다.
        window.syncTransactorGroup = function(group, value) {
            if (!group) return;
            group.querySelectorAll('[data-value]').forEach(b => b.classList.toggle('active', b.dataset.value === value));
            const hidden = group.querySelector('input[type="hidden"][name="transactor"]');
            if (hidden) hidden.value = value;
        };
        window.setTransactor = function(btn) { window.syncTransactorGroup(btn.parentElement, btn.dataset.value); };

        // 차트 공통 스타일 (현재 테마의 색 토큰을 읽어 매번 적용)
        window.applyChartTheme = function() {
            if (!window.Chart) return;
            // 차트도 화면과 같은 결: 얇은 그리드, 작은 글씨, 담백한 툴팁
            Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
            Chart.defaults.font.size = 11.5;
            Chart.defaults.color = window.cssVar('--text-3');
            Chart.defaults.borderColor = window.cssVar('--line');
            Chart.defaults.plugins.legend.display = false;
            Chart.defaults.plugins.tooltip.backgroundColor = window.cssVar('--text');
            Chart.defaults.plugins.tooltip.titleColor = window.cssVar('--bg');
            Chart.defaults.plugins.tooltip.bodyColor = window.cssVar('--bg');
            Chart.defaults.plugins.tooltip.titleFont = {size: 11.5, weight: '600'};
            Chart.defaults.plugins.tooltip.bodyFont = {size: 12, weight: '600'};
            Chart.defaults.plugins.tooltip.padding = 9;
            Chart.defaults.plugins.tooltip.cornerRadius = 8;
            Chart.defaults.plugins.tooltip.caretSize = 4;
            Chart.defaults.plugins.tooltip.displayColors = true;
            Chart.defaults.plugins.tooltip.boxPadding = 3;
            Chart.defaults.plugins.tooltip.boxWidth = 6;
            Chart.defaults.plugins.tooltip.boxHeight = 6;
            Chart.defaults.elements.line.borderWidth = 2;
            Chart.defaults.elements.line.tension = 0;
            Chart.defaults.elements.point.radius = 0;
            Chart.defaults.elements.point.hoverRadius = 4;
            Chart.defaults.elements.bar.borderRadius = 4;
            Chart.defaults.animation.duration = 300;
        };
        window.applyChartTheme();

        // 부팅(부트스트랩) 화면에서 가계부 이름을 보여줄 수 있도록 캐시해둔다.
        if (CFG.ledgerName) localStorage.setItem('gb_ledger_name', CFG.ledgerName);
    
    // ---------------- 화면 등록기 ----------------
    // 각 화면 스크립트(static/js/pages/*.js)가 GB.registerPage('home', mount) 로 등록한다.
    // 템플릿은 <script>window.GB_CFG = {...}</script> 로 값만 넘기고, router 가 DOM 을 바꾼 뒤
    // mount(CFG) 를 부른다. 화면이 떠날 때는 GB.onCleanup() 에 모아 둔 함수를 실행한다.
    window.GB = {
        pages: {},
        booted: false,
        registerPage: function (name, mount) {
            this.pages[name] = mount;
            // 부팅이 먼저 끝났는데(예: 부팅 셸이 document.write 로 문서를 바꾼 경우) 이 화면 스크립트가
            // 나중에 등록되면, 스스로 한 번 그린다. 아니면 router 의 DOMContentLoaded 부팅이 그린다.
            if (this.booted && window.GB_CFG && window.GB_CFG.page === name) this.mountPage();
        },
        onCleanup: function (fn) {
            (window.__pageCleanup = window.__pageCleanup || []).push(fn);
        },
        runCleanup: function () {
            (window.__pageCleanup || []).forEach(function (fn) {
                try { fn(); } catch (e) { console.error('page cleanup failed', e); }
            });
            window.__pageCleanup = [];
        },
        mountPage: function () {
            this.booted = true;
            this.runCleanup();
            var cfg = window.GB_CFG;
            if (!cfg || !cfg.page) return;
            var mount = this.pages[cfg.page];
            if (typeof mount !== 'function') {
                // defer 스크립트가 도는 동안에는 readyState 가 이미 'interactive' 라서 router 가
                // 화면 스크립트(pages/*.js)보다 먼저 이 함수를 부를 수 있다. 그때는 조용히 넘기고,
                // 화면 스크립트가 registerPage 로 등록되는 순간 스스로 한 번 그린다.
                // (페이지가 다 불린 뒤에도 없으면 그건 진짜 모르는 화면이다)
                if (document.readyState !== 'complete') return;
                console.error('알 수 없는 화면:', cfg.page);
                return;
            }
            try { mount(cfg); } catch (e) { console.error(cfg.page + ' 화면을 그리지 못했습니다', e); }
            // 가계부가 있는 화면에는 등록/수정 시트가 같이 들어 있다 (sheet.js)
            if (typeof window.initTxSheet === 'function') window.initTxSheet();
        },
    };

    // 내역 한 줄 (내역 목록·달력에서 같은 모양으로 쓴다).
    // txDataStore 에 들어 있는 값으로 수정 시트를 연다.
    window.txItemHtml = function (tx) {
        var esc = window.escapeHtml, won = window.won;
        return '<button type="button" class="list-row" onclick="window.openTxSheet({tx: window.txDataStore[' + tx.id + ']})">' +
            '<span class="avatar" style="background:' + window.safeColor(tx.category_color) + '">' + esc((tx.category || '?').slice(0, 1)) + '</span>' +
            '<div class="grow">' +
                '<div class="title">' + esc(tx.title || tx.category) + '</div>' +
                '<div class="meta"><span class="dot" style="width:8px;height:8px;background:' + window.safeColor(tx.transactor_color) + '"></span>' +
                    esc(tx.transactor) + ' · ' + esc(tx.category) + ' · ' + tx.time +
                    (tx.exclude_analysis ? '<span class="badge">분석제외</span>' : '') + (tx.exclude_budget ? '<span class="badge">예산제외</span>' : '') + '</div>' +
                (tx.memo ? '<div class="meta" style="margin-top:2px;">' + esc(tx.memo) + '</div>' : '') +
            '</div>' +
            '<span class="amount ' + (tx.tx_type === '수입' ? 'income-text' : '') + '">' + (tx.tx_type === '수입' ? '+' : '-') + won(tx.amount) + '</span>' +
        '</button>';
    };
})();
