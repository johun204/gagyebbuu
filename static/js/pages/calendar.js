/* calendar.js — 달력(월별 내역)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */
window.GB.registerPage('calendar', function (cfg) {
    const initialData = cfg.initialData;
    window.currentY = cfg.y;
    window.currentM = cfg.m;
    window.todayDate = cfg.today;


    const esc = window.escapeHtml, won = window.won;
    window.allMonthsData = {};
    window.txDataStore = {};

    window.fetchMonthData = async function(y, m) {
        const key = `${y}-${m}`;
        if (window.allMonthsData[key]) return window.allMonthsData[key];
        const res = await fetch(`/api/calendar_data?year=${y}&month=${m}`);
        if (!res.ok) throw new Error('calendar_data ' + res.status);
        const data = await res.json();
        window.allMonthsData[key] = data;
        return data;
    };

    function brandRgb() {
        const h = window.cssVar('--brand').replace('#', '');
        const n = parseInt(h, 16);
        return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
    }

    window.renderCalendarGrid = function(data) {
        const totals = Object.values(data.daily_totals).map(t => t.expense);
        const max = Math.max(0, ...totals);
        const rgb = brandRgb();
        let html = '<div class="cal-grid">';
        data.month_days.forEach(week => week.forEach((d, i) => {
            if (d === 0) { html += '<div></div>'; return; }
            const dateStr = `${data.year}-${String(data.month).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
            const t = data.daily_totals[dateStr] || {income: 0, expense: 0};
            (data.tx_by_date[dateStr] || []).forEach(tx => window.txDataStore[tx.id] = tx);
            // 지출이 클수록 진한 한 가지 색 (0이면 투명)
            const alpha = t.expense > 0 && max > 0 ? (0.08 + 0.32 * t.expense / max).toFixed(2) : 0;
            const cls = ['cal-cell', dateStr === window.todayDate ? 'today' : '', dateStr === window.selectedDate ? 'selected' : ''].join(' ');
            const dayColor = i === 0 ? 'color:var(--expense);' : i === 6 ? 'color:var(--brand);' : '';
            html += `<button type="button" class="${cls}" id="cal-cell-${dateStr}" style="background:rgba(${rgb},${alpha})" onclick="window.selectDate('${dateStr}')"
                        aria-label="${data.month}월 ${d}일${t.expense ? ' 지출 ' + won(t.expense) : ''}${t.income ? ' 수입 ' + won(t.income) : ''}">
                <span class="d" style="${dateStr === window.todayDate ? '' : dayColor}">${d}</span>
                ${t.income ? `<span class="inc">+${window.wonShort(t.income)}</span>` : ''}
                ${t.expense ? `<span class="exp">-${window.wonShort(t.expense)}</span>` : ''}
            </button>`;
        }));
        return html + '</div>';
    };

    // 현재 달 높이에 맞춰 감싸는 영역 높이를 맞춘다 (앞뒤 달이 6주여도 빈 공간이 생기지 않게)
    function fitHeight() {
        const curr = document.getElementById('slide-curr');
        document.getElementById('calendar-slider-wrapper').style.height = curr.offsetHeight + 'px';
    }

    function renderMonthSum(data) {
        let inc = 0, exp = 0;
        Object.values(data.daily_totals).forEach(t => { inc += t.income; exp += t.expense; });
        document.getElementById('cal-month-sum').innerHTML = `<span>수입 <b class="income-text">+${won(inc)}</b></span><span>지출 <b>-${won(exp)}</b></span>`;
    }

    window.selectDate = function(dateStr) {
        window.selectedDate = dateStr;
        document.querySelectorAll('#slide-curr .cal-cell').forEach(el => el.classList.toggle('selected', el.id === 'cal-cell-' + dateStr));
        document.getElementById('daily-list-title').textContent = window.getDowStr(dateStr);

        const data = window.allMonthsData[`${window.currentY}-${window.currentM}`];
        if (!data) return;
        const txs = data.tx_by_date[dateStr] || [];
        const list = document.getElementById('daily-tx-list');
        if (!txs.length) {
            list.innerHTML = `<div class="empty">이 날 기록된 내역이 없어요</div>`;
            return;
        }
        list.innerHTML = txs.map(tx => `
            <button type="button" class="list-row" onclick="window.openTxSheet({tx: window.txDataStore[${tx.id}]})">
                <span class="avatar" style="background:${window.safeColor(tx.category_color)}">${esc((tx.category || '?').slice(0, 1))}</span>
                <div class="grow">
                    <div class="title">${esc(tx.title || tx.category)}</div>
                    <div class="meta"><span class="dot" style="width:8px;height:8px;background:${window.safeColor(tx.transactor_color)}"></span>${esc(tx.transactor)} · ${esc(tx.category)} · ${tx.time}
                        ${tx.exclude_analysis ? '<span class="badge">분석제외</span>' : ''}${tx.exclude_budget ? '<span class="badge">예산제외</span>' : ''}</div>
                    ${tx.memo ? `<div class="meta" style="margin-top:2px;">${esc(tx.memo)}</div>` : ''}
                </div>
                <span class="amount ${tx.tx_type === '수입' ? 'income-text' : ''}">${tx.tx_type === '수입' ? '+' : '-'}${won(tx.amount)}</span>
            </button>`).join('');
    };

    function defaultDateFor(y, m) {
        const prefix = `${y}-${String(m).padStart(2, '0')}`;
        return window.todayDate.startsWith(prefix) ? window.todayDate : `${prefix}-01`;
    }

    function renderNeighbors() {
        const p = window.getPrevMonth(window.currentY, window.currentM);
        const n = window.getNextMonth(window.currentY, window.currentM);
        window.fetchMonthData(p.y, p.m).then(d => document.getElementById('slide-prev').innerHTML = window.renderCalendarGrid(d));
        window.fetchMonthData(n.y, n.m).then(d => document.getElementById('slide-next').innerHTML = window.renderCalendarGrid(d));
    }

    async function showMonth(y, m, keepDate) {
        window.currentY = y; window.currentM = m;
        document.getElementById('cal-month-header').textContent = `${y}년 ${m}월`;
        window.setStoredMonth(y, m);
        window.history.replaceState(window.history.state, '', `/calendar?year=${y}&month=${m}`);
        localStorage.setItem('gb_last_page', `/calendar?year=${y}&month=${m}`);
        const wrap = document.getElementById('calendar-slider-wrapper');
        const loading = !window.allMonthsData[`${y}-${m}`];
        // 앞뒤 달을 미리 받아 두므로 보통은 바로 그려진다. 못 받았을 때만 잠깐 흐려지고,
        // 위쪽 '최신 데이터 불러오는 중' 알약은 띄우지 않는다 (달력은 그리드 자체가 피드백).
        if (loading) window.markRefreshing(wrap, true, true);
        let data;
        try { data = await window.fetchMonthData(y, m); }
        catch (e) { window.showToast('데이터를 불러오지 못했어요.', 'error'); return; }
        finally { if (loading) window.markRefreshing(wrap, false, true); }
        if (!keepDate) window.selectedDate = defaultDateFor(y, m);
        document.getElementById('slide-curr').innerHTML = window.renderCalendarGrid(data);
        fitHeight();
        renderMonthSum(data);
        window.selectDate(window.selectedDate);
        renderNeighbors();
    }

    window.allMonthsData[`${window.currentY}-${window.currentM}`] = initialData;
    window.selectedDate = defaultDateFor(window.currentY, window.currentM);
    document.getElementById('slide-curr').innerHTML = window.renderCalendarGrid(initialData);
    fitHeight();
    renderMonthSum(initialData);
    window.selectDate(window.selectedDate);
    renderNeighbors();

    window.shiftMonth = function(dir) {
        const slider = document.getElementById('calendar-slider');
        slider.style.transition = 'transform 0.3s cubic-bezier(0.25, 0.8, 0.25, 1)';
        slider.style.transform = dir === 1 ? 'translateX(-66.666%)' : 'translateX(0%)';
        const t = dir === 1 ? window.getNextMonth(window.currentY, window.currentM) : window.getPrevMonth(window.currentY, window.currentM);
        setTimeout(async () => {
            slider.style.transition = 'none';
            slider.style.transform = 'translateX(-33.333%)';
            await showMonth(t.y, t.m, false);
        }, 300);
    };
    window.onMonthJump = (y, m) => showMonth(y, m, false);
    window.swipeMonth = (dir) => window.shiftMonth(dir);   // 달력 그리드 밖에서 민 경우 (router 가 넘김)
    window.txSheetDefaultDate = () => window.selectedDate;
    window.onTxChanged = async () => { window.allMonthsData = {}; await showMonth(window.currentY, window.currentM, true); };

    const view = document.getElementById('calendar-slider-wrapper');
    let startX = 0, startY = 0, diffX = 0, isSwiping = false, isScrolling = false;
    view.addEventListener('touchstart', e => {
        startX = e.touches[0].clientX; startY = e.touches[0].clientY;
        isSwiping = true; isScrolling = false; diffX = 0;
        document.getElementById('calendar-slider').style.transition = 'none';
    }, {passive: true});
    view.addEventListener('touchmove', e => {
        if (!isSwiping) return;
        diffX = e.touches[0].clientX - startX;
        const diffY = e.touches[0].clientY - startY;
        if (!isScrolling && Math.abs(diffY) > Math.abs(diffX) && Math.abs(diffY) > 5) isScrolling = true;
        if (isScrolling) { isSwiping = false; return; }
        const percent = (diffX / view.offsetWidth) * 33.333;
        document.getElementById('calendar-slider').style.transform = `translateX(${-33.333 + percent}%)`;
    }, {passive: true});
    view.addEventListener('touchend', () => {
        if (!isSwiping) return;
        isSwiping = false;
        if (diffX < -60) window.shiftMonth(1);
        else if (diffX > 60) window.shiftMonth(-1);
        else {
            const s = document.getElementById('calendar-slider');
            s.style.transition = 'transform 0.3s ease'; s.style.transform = 'translateX(-33.333%)';
        }
    });
});
