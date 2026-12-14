/* transactions.js — 내역(검색·필터·무한 스크롤)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */
window.GB.registerPage('transactions', function (cfg) {
    window.defaultStart = cfg.defaultStart;
    window.defaultEnd = cfg.defaultEnd;
    window.txYear = cfg.y;
    window.txMonth = cfg.m;

    const esc = window.escapeHtml, won = window.won;
    const $ = id => document.getElementById(id);
    window.txDataStore = {};
    window.searchState = { page: 1, hasNext: true, isLoading: false, lastDate: '' };

    const pad = n => String(n).padStart(2, '0');
    const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const monthRange = (y, m) => ({ start: `${y}-${pad(m)}-01`, end: `${y}-${pad(m)}-${pad(new Date(y, m, 0).getDate())}` });

    /* ===== 진입 시 오늘 날짜로 자동 스크롤 =====
       내역은 최신순(내림차순)이라 여행·예약처럼 미래 날짜 내역이 있으면 화면 맨 위가 미래다.
       그래서 들어오면 오늘(또는 오늘 이전 가장 가까운 날짜) 묶음까지 한 번만 스르륵 내려 준다.
       - 검색어가 있으면(사용자가 찾는 중) 건드리지 않는다.
       - 맨 위가 이미 오늘이거나 과거면 스크롤하지 않는다.
       - 11월 내역처럼 오늘이 아닌 달을 보고 있으면 미래 내역이 없어 자연히 동작하지 않는다.
       - 이번 달로 돌아오면(월 이동) 다시 한 번 동작한다. */
    const AUTO_SCROLL_GAP = 10;      // 고정된 상단 앱바 바로 아래에 오늘 헤더가 오도록 남기는 여유(px)
    const AUTO_SCROLL_MAX_PAGES = 5; // 오늘 묶음이 나올 때까지 이어 받는 페이지 상한(무한 루프 방지)
    let autoScrollDone = false;      // 이번 진입에서 이미 처리했는지 (필터·더보기·수정 때는 다시 튀지 않게)

    // 한국 시간 기준 오늘 (YYYY-MM-DD). 기기 시간대가 달라도 날짜가 어긋나지 않게.
    function todayKst() {
        try {
            return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date());
        } catch (e) { return ymd(new Date()); }
    }
    function dateHeads() {
        return Array.from(document.querySelectorAll('#tx-results .date-head'));
    }
    function scrollTopFor(el) {
        // 늘 붙어 있는 상단 앱바(sticky)와 오프라인 안내 바가 있으면 그 높이만큼 비켜 준다.
        //  앱바는 안전영역·여백까지 포함한 실제 높이를 재서 쓴다 (기기·글자 크기에 따라 달라진다).
        const bar = document.querySelector('.offline-bar');
        const barH = (bar && getComputedStyle(bar).display !== 'none') ? bar.offsetHeight + 8 : 0;
        const appbarH = window.appbarHeight ? window.appbarHeight() : 0;
        return Math.max(0, el.getBoundingClientRect().top + window.scrollY - barH - appbarH - AUTO_SCROLL_GAP);
    }
    async function autoScrollToToday() {
        if (autoScrollDone) return;
        const heads = dateHeads();
        const today = todayKst();
        // 검색어가 있거나, 맨 위 날짜가 이미 오늘 이하거나, 목록이 비었으면 그대로 둔다.
        if (!heads.length || ($('search_keyword') && $('search_keyword').value.trim())) { return; }
        if (!((heads[0].dataset.date || '') > today)) { autoScrollDone = true; return; }
        autoScrollDone = true;   // 아래에서 더 받아 오는 동안 다시 불리지 않게 먼저 잠근다

        let target = heads.find(el => el.dataset.date <= today);
        let pages = 1;
        // 1페이지가 전부 미래 날짜면, 오늘 이하 묶음이 나올 때까지 이어 받는다.
        while (!target && window.searchState.hasNext && pages < AUTO_SCROLL_MAX_PAGES) {
            await window.loadMoreResults(false);
            pages++;
            target = dateHeads().find(el => el.dataset.date <= today);
        }
        if (!target) return;
        window.scrollTo({ top: scrollTopFor(target), behavior: 'smooth' });
    }

    /* ===== 월 이동 (헤더 < >·월 선택·좌우 스와이프) =====
       새 달의 1일~말일로 조회 기간을 갱신하고, 화면은 방향감 있는 전환 + 목록 스켈레톤으로 바꾼다. */
    function showMonth(y, m, dir) {
        const run = () => {
            window.txYear = y; window.txMonth = m;
            const label = $('tx-month-label');
            if (label) label.textContent = `${y}년 ${m}월`;
            window.setStoredMonth(y, m);
            const r = monthRange(y, m);
            window.defaultStart = r.start; window.defaultEnd = r.end;
            $('search_start_date').value = r.start;
            $('search_end_date').value = r.end;
            $('filter-panel').classList.remove('open');
            updatePeriodText();
            syncUrl();                      // 새로고침·공유해도 보던 달과 필터가 유지되게
            autoScrollDone = false;         // 이번 달로 돌아오면 다시 오늘 묶음으로 내려 준다
            quietLoad = true;               // '최신 데이터 불러오는 중' 대세 목록 스켈레톤
            window.loadMoreResults(true).then(autoScrollToToday);
        };
        if (dir) window.slidePageShift(dir, run);
        else run();
    }
    window.txShift = function (dir) {
        const t = dir > 0 ? window.getNextMonth(window.txYear, window.txMonth)
                          : window.getPrevMonth(window.txYear, window.txMonth);
        showMonth(t.y, t.m, dir);
    };
    window.onMonthJump = (y, m) => showMonth(y, m, 0);
    window.swipeMonth = (dir) => window.txShift(dir);

    /* ===== 조회 기간·사람 필터 표시 ===== */
    // 보던 달과 걸린 필터를 주소에 남긴다 (새로고침·공유·PWA 재진입에서 그대로)
    function syncUrl() {
        const params = new URLSearchParams();
        params.set('year', window.txYear);
        params.set('month', window.txMonth);
        ['keyword', 'tx_type', 'transactor', 'category_id'].forEach(k => {
            const v = $('search_' + (k === 'category_id' ? 'category_select' : k)).value;
            if (v) params.set(k, v);
        });
        const url = `/transactions?${params.toString()}`;
        window.history.replaceState(window.history.state, '', url);
        localStorage.setItem('gb_last_page', url);
    }
    const shortDate = v => v.slice(5).replace('-', '.');
    const fullDate = v => v.replace(/-/g, '.');
    function updatePeriodText() {
        const s = $('search_start_date').value, e = $('search_end_date').value;
        const el = $('tx-period-text');
        if (!el) return;
        if (!s && !e) { el.textContent = '전체 기간'; return; }
        if (!s) { el.textContent = `~ ${fullDate(e)}`; return; }
        if (!e) { el.textContent = `${fullDate(s)} ~`; return; }
        const thisYear = todayKst().slice(0, 4);
        const left = s.slice(0, 4) === thisYear ? shortDate(s) : fullDate(s);
        const right = (s.slice(0, 4) === e.slice(0, 4) && e.slice(0, 4) === thisYear) ? shortDate(e) : fullDate(e);
        el.textContent = `${left} ~ ${right}`;
    }
    function syncPersonChips() {
        const v = $('search_transactor').value;
        document.querySelectorAll('.person-chips .chip').forEach(c => c.classList.toggle('active', (c.dataset.person || '') === v));
    }
    function updateActivePerson() {
        const v = $('search_transactor').value;
        const chip = $('tx-person-chip');
        if (!chip) return;
        if (!v) { chip.hidden = true; chip.style.display = 'none'; chip.textContent = ''; return; }
        chip.hidden = false;
        chip.style.display = 'inline-flex';
        chip.innerHTML = `<span class="dot" style="background:${window.safeColor(personColor(v))}"></span>${esc(v)}<span class="x" aria-hidden="true">✕</span>`;
        chip.setAttribute('aria-label', `${v} 필터 해제`);
    }
    function personColor(name) {
        const btn = Array.from(document.querySelectorAll('.person-chips .chip')).find(c => c.dataset.person === name);
        return (btn && btn.dataset.color) || '';
    }
    window.setPersonFilter = function (name) {
        $('search_transactor').value = name || '';
        syncPersonChips();
        updateActivePerson();
        syncUrl();
        window.loadMoreResults(true);
    };
    window.clearPersonFilter = function () { window.setPersonFilter(''); };
    // 사람 칩은 화면을 다시 그릴 때마다 새로 생기므로 버튼에 직접 리스너를 건다
    // (onclick 속성에 이름을 넣으면 따음표/이모지가 섞일 때 깨진다)
    document.querySelectorAll('.person-chips .chip').forEach(btn => {
        btn.addEventListener('click', () => window.setPersonFilter(btn.dataset.person || ''));
    });

    function syncTypeChips() {
        const v = $('search_tx_type').value;
        document.querySelectorAll('.type-chips .chip').forEach(c => c.classList.toggle('active', c.dataset.type === v));
    }
    function updateFilterCount() {
        let n = 0;
        if ($('search_transactor').value) n++;
        if ($('search_category_select').value) n++;
        if ($('search_min_amount').value || $('search_max_amount').value) n++;
        if ($('search_exclude_budget_only').checked || $('search_exclude_analysis_only').checked) n++;
        if ($('search_start_date').value !== window.defaultStart || $('search_end_date').value !== window.defaultEnd) n++;
        const el = $('filter-count');
        el.textContent = n; el.style.display = n ? 'inline-flex' : 'none';
    }

    // 목록 스켈레톤 (월 이동처럼 새 데이터를 받는 동안 빈 화면·'불러오는 중' 알약 대신 보여준다)
    const txSkeleton = rows => `<div class="sk-head">${window.sk.line(10, '96px', 0)}</div>` +
        `<div class="day-group list">${window.sk.rows(rows || 5)}</div>`;

    /* ===== 알림에서 특정 내역을 눌러 들어온 경우 (?tx=ID) =====
       예전에는 등록 알림을 눌러도 홈으로만 가서 "무엇이 등록됐는지" 볼 수 없었다.
       이제는 그 내역이 있는 달의 목록으로 들어와 그 줄까지 내려가 잠깐 강조한다.
       목록은 20건씩이므로 뒤에 있으면 몇 페이지 더 받아 본다. 못 찾으면 조용히 넘어간다. */
    const focusTxId = parseInt(new URLSearchParams(location.search).get('tx'), 10);
    async function focusTxById(id) {
        const find = () => document.querySelector(`#tx-results .list-row[data-id="${id}"]`);
        let el = find(), pages = 1;
        while (!el && window.searchState.hasNext && pages < 5) {
            await window.loadMoreResults(false);
            pages++;
            el = find();
        }
        if (!el) return;
        autoScrollDone = true;                       // 이번 진입에서는 오늘 자동 스크롤을 하지 않는다
        const clean = `/transactions?year=${window.txYear}&month=${window.txMonth}`;
        window.history.replaceState(window.history.state, '', clean);
        window.localStorage.setItem('gb_last_page', clean);   // 새로고침해도 강조·스크롤이 반복되지 않게
        setTimeout(() => {
            window.scrollTo({ top: scrollTopFor(el), behavior: 'smooth' });
            el.classList.add('hl');
        }, 80);
    }

    window.txItemHtml = function(tx) {
        return `<button type="button" class="list-row" data-id="${tx.id}" onclick="window.openTxSheet({tx: window.txDataStore[${tx.id}]})">
            <span class="avatar" style="background:${window.safeColor(tx.category_color)}">${esc((tx.category || '?').slice(0, 1))}</span>
            <div class="grow">
                <div class="title">${esc(tx.title || tx.category)}</div>
                <div class="meta"><span class="dot" style="width:8px;height:8px;background:${window.safeColor(tx.transactor_color)}"></span>${esc(tx.transactor)} · ${esc(tx.category)} · ${tx.time}
                    ${tx.exclude_analysis ? '<span class="badge">분석제외</span>' : ''}${tx.exclude_budget ? '<span class="badge">예산제외</span>' : ''}</div>
                ${tx.memo ? `<div class="meta" style="margin-top:2px;">${esc(tx.memo)}</div>` : ''}
            </div>
            <span class="amount ${tx.tx_type === '수입' ? 'income-text' : ''}">${tx.tx_type === '수입' ? '+' : '-'}${won(tx.amount)}</span>
        </button>`;
    };

    window.buildSearchQuery = function(page) {
        const fd = new FormData($('search-form'));
        const params = new URLSearchParams();
        for (const [k, v] of fd.entries()) {
            if (!v) continue;
            params.set(k, (k === 'min_amount' || k === 'max_amount') ? v.replace(/,/g, '') : v);
        }
        params.set('page', page);
        return params.toString();
    };

    window.searchRefreshing = false;
    let quietLoad = false;   // 월 이동 시: 흐림 + '불러오는 중' 대신 목록 스켈레톤
    const stopRefreshing = () => {
        if (window.searchRefreshing) { window.searchRefreshing = false; window.markRefreshing($('tx-results'), false); }
    };

    window.loadMoreResults = async function(reset) {
        const results = $('tx-results');
        if (reset) {
            window.searchState = { page: 1, hasNext: true, isLoading: false, lastDate: '' };
            if (quietLoad) { results.innerHTML = txSkeleton(5); }
            else if (!window.searchRefreshing) { window.searchRefreshing = true; window.markRefreshing(results, true); }
            updateFilterCount();
            updatePeriodText();
        }
        const s = window.searchState;
        if (s.isLoading || !s.hasNext) { quietLoad = false; return; }
        s.isLoading = true;
        const btn = document.querySelector('#load-more-wrap button');
        if (btn && !reset) { btn.textContent = '불러오는 중...'; }
        $('loading-text').style.display = 'none';

        try {
            const res = await fetch(`/api/transactions?${window.buildSearchQuery(s.page)}`);
            if (!res.ok) { window.showToast(await window.readError(res, '검색하지 못했어요.'), 'error'); stopRefreshing(); s.isLoading = false; return; }
            const data = await res.json();
            if (reset) {
                results.innerHTML = '';
                stopRefreshing();
                $('results-summary').innerHTML = `<span><b style="color:var(--text)">${data.total_count}건</b></span>
                    <span>${data.sum_income ? `수입 <b class="income-text">+${won(data.sum_income)}</b> · ` : ''}지출 <b style="color:var(--text)">-${won(data.sum_expense)}</b></span>`;
            }
            let group = results.lastElementChild && results.lastElementChild.classList.contains('day-group') ? results.lastElementChild : null;
            data.transactions.forEach(tx => {
                window.txDataStore[tx.id] = tx;
                if (tx.date !== s.lastDate) {
                    s.lastDate = tx.date;
                    results.insertAdjacentHTML('beforeend', `<div class="date-head" data-date="${tx.date}"><span>${window.getDowStr(tx.date)}</span></div><div class="day-group list"></div>`);
                    group = results.lastElementChild;
                }
                group.insertAdjacentHTML('beforeend', window.txItemHtml(tx));
            });
            s.hasNext = data.has_next;
            s.page++;
            if (s.page === 2 && data.transactions.length === 0) {
                results.innerHTML = `<div class="card"><div class="empty">조건에 맞는 내역이 없어요</div></div>`;
            }
            if (btn) { btn.textContent = '더보기'; btn.style.display = s.hasNext ? 'inline-flex' : 'none'; }
            $('loading-text').style.display = (!s.hasNext && data.total_count > 0) ? 'block' : 'none';
            window.refreshResultsObserver();
        } catch (e) {
            stopRefreshing();
        } finally { s.isLoading = false; quietLoad = false; }
    };

    if (window.txResultsObserver) window.txResultsObserver.disconnect();
    window.txResultsObserver = new IntersectionObserver(entries => {
        entries.forEach(e => { if (e.isIntersecting && window.searchState.page > 1) window.loadMoreResults(false); });
    }, { rootMargin: '300px' });
    window.refreshResultsObserver = function() {
        window.txResultsObserver.disconnect();
        const target = $('load-more-wrap');
        if (target) window.txResultsObserver.observe(target);
    };

    window.setSearchTxType = function(type) {
        $('search_tx_type').value = type;
        syncTypeChips();
        window.loadMoreResults(true);
    };
    window.setPeriod = function(offset, months) {
        if (offset === null) { $('search_start_date').value = ''; $('search_end_date').value = ''; }
        else {
            const now = new Date();
            const start = new Date(now.getFullYear(), now.getMonth() + offset, 1);
            const end = new Date(start.getFullYear(), start.getMonth() + (months || 1), 0);
            $('search_start_date').value = ymd(start);
            $('search_end_date').value = ymd(offset === 0 || months ? new Date(now.getFullYear(), now.getMonth() + 1, 0) : end);
        }
        window.loadMoreResults(true);
    };
    window.resetSearch = function() {
        $('search_keyword').value = '';
        $('search_start_date').value = window.defaultStart;
        $('search_end_date').value = window.defaultEnd;
        $('search_min_amount').value = '';
        $('search_max_amount').value = '';
        $('search_category_select').value = '';
        $('search_transactor').value = '';
        $('search_exclude_budget_only').checked = false;
        $('search_exclude_analysis_only').checked = false;
        $('search_tx_type').value = '';
        syncTypeChips();
        syncPersonChips();
        updateActivePerson();
        window.loadMoreResults(true);
    };

    $('search-form').addEventListener('submit', e => {
        e.preventDefault();
        $('search_keyword').blur();
        $('filter-panel').classList.remove('open');
        window.loadMoreResults(true);
    });
    ['search_category_select', 'search_start_date', 'search_end_date', 'search_exclude_budget_only', 'search_exclude_analysis_only']
        .forEach(id => $(id).addEventListener('change', () => window.loadMoreResults(true)));

    window.onTxChanged = () => window.loadMoreResults(true);
    window.onCategoriesChanged = function(cats) {
        const sel = $('search_category_select');
        const v = sel.value;
        sel.innerHTML = '<option value="">전체 분류</option>' + cats.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join('');
        sel.value = v;
    };

    syncTypeChips();
    syncPersonChips();
    updateActivePerson();
    updateFilterCount();
    updatePeriodText();
    // 진입 후 첫 조회가 끝난 뒤에만 오늘 날짜로 자동 스크롤 (이후 필터·더보기·수정 때는 하지 않는다)
    quietLoad = true;   // 첫 진입도 목록 스켈레톤으로 (상단 '불러오는 중' 알약 없이)
    window.loadMoreResults(true).then(focusTxId ? () => focusTxById(focusTxId) : autoScrollToToday);
});
