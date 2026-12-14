/* calendar.js — 달력(월별 내역)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다.

   달 이동은 홈·내역·분석과 똑같이 화면 전체가 넘어간다 (router 의 페이지 슬라이드).
   달력 그리드만 따로 도는 슬라이더는 없앴다: 월 합계와 하단 일별 내역까지 한 페이지로 함께 넘어가고,
   화살표·월 선택도 같은 전환을 쓴다. 앞뒤 달 데이터는 미리 받아 두어(allMonthsData) 곧바로 넘어간다. */
window.GB.registerPage('calendar', function (cfg) {
    const initialData = cfg.initialData;
    window.currentY = cfg.y;
    window.currentM = cfg.m;
    window.todayDate = cfg.today;


    const esc = window.escapeHtml, won = window.won;
    const $ = id => document.getElementById(id);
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

    function renderMonthSum(data) {
        let inc = 0, exp = 0;
        Object.values(data.daily_totals).forEach(t => { inc += t.income; exp += t.expense; });
        const el = $('cal-month-sum');
        if (el) el.innerHTML = `<span>수입 <b class="income-text">+${won(inc)}</b></span><span>지출 <b>-${won(exp)}</b></span>`;
    }

    window.selectDate = function(dateStr) {
        window.selectedDate = dateStr;
        document.querySelectorAll('#cal-grid .cal-cell').forEach(el => el.classList.toggle('selected', el.id === 'cal-cell-' + dateStr));
        const title = $('daily-list-title');
        if (title) title.textContent = window.getDowStr(dateStr);

        const data = window.allMonthsData[`${window.currentY}-${window.currentM}`];
        if (!data) return;
        const txs = data.tx_by_date[dateStr] || [];
        const list = $('daily-tx-list');
        if (!list) return;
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

    // 앞뒤 달 데이터를 미리 받아 둔다 (화살표·스와이프가 기다림 없이 넘어가도록)
    function prefetchNeighbors() {
        const p = window.getPrevMonth(window.currentY, window.currentM);
        const n = window.getNextMonth(window.currentY, window.currentM);
        [p, n].forEach(t => { window.fetchMonthData(t.y, t.m).catch(() => {}); });
    }

    // 달을 넘기는 동안 잠깐 보여 줄 뼈대 (id 는 그대로 두고 내용만 바꾼다)
    function showSkeleton() {
        const cell = '<div class="skeleton" style="height:58px"></div>';
        const g = $('cal-grid');
        if (g) g.innerHTML = `<div class="sk-cal">${cell.repeat(35)}</div>`;
        const sum = $('cal-month-sum');
        if (sum) sum.innerHTML = window.sk.line(12, '44%', 0);
        const list = $('daily-tx-list');
        if (list) list.innerHTML = window.sk.rows(3);
    }

    // 그 달을 화면에 그린다 (그리드·월 합계·하단 일별 내역을 한꺼번에)
    function paintMonth(y, m, data, keepDate) {
        if (!keepDate) window.selectedDate = defaultDateFor(y, m);
        const grid = $('cal-grid');
        if (grid) grid.innerHTML = window.renderCalendarGrid(data);
        renderMonthSum(data);
        window.selectDate(window.selectedDate);
    }

    async function showMonth(y, m, keepDate) {
        window.currentY = y; window.currentM = m;
        const header = $('cal-month-header');
        if (header) header.textContent = `${y}년 ${m}월`;
        window.setStoredMonth(y, m);
        window.history.replaceState(window.history.state, '', `/calendar?year=${y}&month=${m}`);
        localStorage.setItem('gb_last_page', `/calendar?year=${y}&month=${m}`);
        // 미리 받아 둔 달이면 기다리지 않고 바로 그린다 (넘어가는 동안 이미 새 달이 보인다)
        if (window.allMonthsData[`${y}-${m}`]) {
            paintMonth(y, m, window.allMonthsData[`${y}-${m}`], keepDate);
            prefetchNeighbors();
            return;
        }
        let data;
        try { data = await window.fetchMonthData(y, m); }
        catch (e) { window.showToast('데이터를 불러오지 못했어요.', 'error'); return; }
        // 넘어가는 도중에 다른 달로 또 넘겼으면 이 결과는 버린다 (엉뚱한 달이 덮어쓰지 않게)
        if (window.currentY !== y || window.currentM !== m) return;
        paintMonth(y, m, data, keepDate);
        prefetchNeighbors();
    }

    window.allMonthsData[`${window.currentY}-${window.currentM}`] = initialData;
    window.selectedDate = defaultDateFor(window.currentY, window.currentM);
    $('cal-grid').innerHTML = window.renderCalendarGrid(initialData);
    renderMonthSum(initialData);
    window.selectDate(window.selectedDate);
    prefetchNeighbors();

    // 화살표 < > : 달력 그리드·월 합계·하단 내역이 한 화면으로 함께 넘어간다
    window.shiftMonth = function(dir) {
        const t = dir === 1 ? window.getNextMonth(window.currentY, window.currentM) : window.getPrevMonth(window.currentY, window.currentM);
        const run = () => {
            if (!window.allMonthsData[`${t.y}-${t.m}`]) showSkeleton();   // 캐시가 없을 때만 뼈대
            showMonth(t.y, t.m, false);                                    // 있는 달은 기다림 없이 바로
        };
        window.slidePageShift(dir, run);
    };
    window.onMonthJump = (y, m) => showMonth(y, m, false);
    window.swipeMonth = (dir) => window.shiftMonth(dir);   // 화면 어디를 밀어도 (달력 칸 포함) 화면 전체가 넘어간다
    window.txSheetDefaultDate = () => window.selectedDate;
    window.onTxChanged = async () => { window.allMonthsData = {}; await showMonth(window.currentY, window.currentM, true); };
});
