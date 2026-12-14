/* analysis.js — 분석(소비 페이스·분류 증감·평일/주말·시간대·반복 지출·추이)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */
window.GB.registerPage('analysis', function (cfg) {
    const initial = cfg.initial;
    window.anY = cfg.y;
    window.anM = cfg.m;


    const esc = window.escapeHtml, won = window.won;
    const cache = {};
    const key = (y, m) => `${y}-${m}`;
    cache[key(window.anY, window.anM)] = initial;

    const chevron = window.ICONS['chevron-right'];
    // 배수로 커진 증감(예: ▲4956%)은 '999%+'로 줄여 숫자가 화면을 밀지 않게 한다
    const pctText = v => Math.abs(v) >= 1000 ? '999%+' : Math.abs(v) + '%';
    const changeHtml = c => (c.change_pct !== null && c.change_pct !== 0)
        ? `<span class="change ${c.change_pct > 0 ? 'up' : 'down'}">${c.change_pct > 0 ? '▲' : '▼'}${pctText(c.change_pct)}</span>`
        : (c.prev_amount === 0 ? '<span class="change muted">새로 생김</span>' : '');
    const signed = n => `${n > 0 ? '+' : '−'}${won(Math.abs(n))}`;

    function tiles(d) {
        const rate = d.savings_rate;
        const b = d.pace;
        const sub = b && b.budget ? `예산의 ${Math.round(d.expense / b.budget * 100)}%` : '이번 달';
        return `<div class="tiles">
            <div class="tile"><div class="k">지출</div><div class="v">${won(d.expense)}</div><div class="s">${sub}</div></div>
            <div class="tile"><div class="k">수입</div><div class="v income-text">${won(d.income)}</div><div class="s">이번 달</div></div>
            <div class="tile"><div class="k">저축률</div><div class="v" style="color:${rate === null ? 'var(--text-3)' : rate >= 0 ? 'var(--good)' : 'var(--critical)'}">${rate === null ? '—' : rate + '%'}</div><div class="s">수입 대비</div></div>
        </div>`;
    }

    /* 소비 페이스: 하루 평균 → 월말 예상 → 예산 대비 여유/초과 → 전월 동기간 대비 */
    function paceCard(d) {
        const p = d.pace;
        if (!p || !p.has_data) return '';
        const room = p.projected_budget_room;
        const dpt = p.diff_pct;
        const badge = dpt === null ? `<span class="delta flat">전월 기록 없음</span>`
            : dpt === 0 ? `<span class="delta flat">전월과 같아요</span>`
            : `<span class="delta ${dpt > 0 ? 'up' : 'down'}">${dpt > 0 ? '▲' : '▼'} ${Math.abs(dpt)}%</span>`;
        const proj = p.is_current
            ? `이 속도면 ${p.days_in_month}일까지 약 <b style="color:var(--text)">${won(p.projected)}</b> 쓸 것으로 보여요`
            : p.is_future ? '아직 오지 않은 달이에요' : `${p.days_in_month}일 동안 쓴 금액이에요`;
        const budgetLine = room === null ? '' : room >= 0
            ? `<div class="kv"><div class="k">예산 대비</div><div class="v" style="color:var(--good)">${won(room)} 남음</div><div class="s">예산 ${won(p.budget)}</div></div>`
            : `<div class="kv"><div class="k">예산 대비</div><div class="v" style="color:var(--expense)">${won(-room)} 초과</div><div class="s">예산 ${won(p.budget)}</div></div>`;
        return `<div class="card pace-card">
            <div class="section-head"><h2>소비 페이스</h2><span class="caption">${p.is_current ? `${p.elapsed}일 지남 / ${p.days_in_month}일` : `${p.days_in_month}일 마감`}</span></div>
            <div class="pace-head">
                <div><div class="caption">하루 평균 지출</div><div class="pace-value">${won(p.daily_avg).replace('원', '<small>원</small>')}</div></div>
                ${badge}
            </div>
            <div class="hero-sub">${proj}</div>
            <div class="pace-grid">
                <div class="kv"><div class="k">${p.is_current ? '월말 예상' : '지출 합계'}</div><div class="v">${p.projected === null ? '—' : won(p.projected)}</div>
                    <div class="s">${p.is_current ? `남은 ${p.days_left}일` : p.compare_label}</div></div>
                ${budgetLine}
                <div class="kv"><div class="k">${esc(p.compare_label)}</div><div class="v">${won(p.prev_amount)}</div>
                    <div class="s">${p.diff === 0 ? '같아요' : `${signed(p.diff)}`}</div></div>
                <div class="kv"><div class="k">${esc(p.compare_label)} 하루 평균</div><div class="v">${won(p.prev_daily_avg)}</div>
                    <div class="s">지금 ${won(p.daily_avg)}</div></div>
            </div>
        </div>`;
    }

    function trendCard(d) {
        const cur = d.trend[d.trend.length - 1];
        let note = '';
        if (d.trend_avg > 0) {
            const diff = cur.expense - d.trend_avg;
            note = `최근 ${d.trend.length - 1}개월 평균 <b style="color:var(--text)">${won(d.trend_avg)}</b> 대비 ${diff >= 0 ? `<b class="expense-text">${won(diff)} 많아요</b>` : `<b class="income-text">${won(-diff)} 적어요</b>`}${d.is_current ? ' (이번 달은 진행 중)' : ''}`;
        }
        return `<div class="card">
            <div class="section-head"><h2>월별 지출 추이</h2><button type="button" class="toggle-table" onclick="document.getElementById('trend-table').hidden = !document.getElementById('trend-table').hidden">표로 보기</button></div>
            ${note ? `<p class="caption" style="margin:-6px 0 10px;">${note}</p>` : ''}
            <div class="chart-box" style="height: 180px;"><canvas id="trend-chart" role="img" aria-label="최근 ${d.trend.length}개월 지출 막대 그래프"></canvas></div>
            <div class="legend"><span><i style="background:var(--brand)"></i>${d.month}월</span><span><i style="background:var(--surface-3)"></i>이전 달</span>${d.trend_avg ? '<span><i class="line" style="background:var(--text-3)"></i>최근 평균</span>' : ''}</div>
            <table class="data" id="trend-table" hidden><thead><tr><th>월</th><th>수입</th><th>지출</th><th>수입−지출</th></tr></thead><tbody>
                ${d.trend.map(t => `<tr><td>${t.year}.${t.month}</td><td>${won(t.income)}</td><td>${won(t.expense)}</td><td>${won(t.income - t.expense)}</td></tr>`).join('')}</tbody></table>
        </div>`;
    }

    function moversLine(d) {
        const m = d.movers || {};
        const parts = [];
        if (m.up) parts.push(`<b style="color:var(--expense)">${esc(m.up.name)}</b> ${signed(m.up.delta)} 늘었어요`);
        if (m.down) parts.push(`<b style="color:var(--good)">${esc(m.down.name)}</b> ${signed(m.down.delta)} 줄었어요`);
        if (!parts.length) return '';
        return `<p class="caption" style="margin:-6px 0 12px;">${parts.join(' · ')}</p>`;
    }

    function categoryCard(d) {
        if (!d.categories.length) return '';
        const max = Math.max(...d.categories.map(c => c.amount));
        // 구성비 막대: 상위 5개 + 기타 (색이 너무 많아지지 않도록)
        const top = d.categories.slice(0, 5);
        const rest = d.categories.slice(5).reduce((s, c) => s + c.amount, 0);
        const segs = top.map(c => ({name: c.name, amount: c.amount, color: window.safeColor(c.color)}));
        if (rest > 0) segs.push({name: '기타', amount: rest, color: 'var(--text-3)'});
        return `<div class="card">
            <div class="section-head"><h2>분류별 지출</h2><span class="caption">${esc(d.compare_label)} 대비</span></div>
            ${moversLine(d)}
            <div class="stack" role="img" aria-label="분류 구성비: ${segs.map(s => `${esc(s.name)} ${Math.round(s.amount / d.category_total * 100)}%`).join(', ')}">
                ${segs.map(s => `<span style="width:${s.amount / d.category_total * 100}%;background:${s.color}"></span>`).join('')}</div>
            <div class="list" style="margin-top:8px;">${d.categories.map(c => `
                <a class="list-row cat-row" href="/transactions?category_id=${c.id}&year=${d.year}&month=${d.month}&tx_type=지출">
                    <span class="dot" style="background:${window.safeColor(c.color)}"></span>
                    <div class="grow">
                        <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline;"><span class="title">${esc(c.name)}</span><b class="num" style="font-size:14.5px">${won(c.amount)}</b></div>
                        <div class="meta"><span>${c.share}%</span>${c.prev_amount ? (c.delta ? `<span style="color:${c.delta > 0 ? 'var(--expense)' : 'var(--good)'}">· ${signed(c.delta)}</span>` : '') + '· ' + (changeHtml(c) || '<span class="change muted">전월과 같음</span>') : ' · <span class="change muted">새로 생김</span>'}</div>
                        <div class="bar"><span style="width:${max ? c.amount / max * 100 : 0}%;background:${window.safeColor(c.color)}"></span></div>
                    </div>${chevron}
                </a>`).join('')}</div>
        </div>`;
    }

    /* 평일/주말 + 시간대별 소비 패턴 */
    function patternCard(d) {
        const ww = d.weekday_weekend || {};
        const tod = d.time_of_day || {rows: []};
        const hasSplit = ww.weekday && (ww.weekday.amount || ww.weekend.amount);
        if (!hasSplit && !tod.total) return '';
        const wd = ww.weekday || {}, we = ww.weekend || {};
        const ratioText = ww.ratio === null || ww.ratio === undefined ? '' :
            ww.ratio >= 1 ? `주말 하루 평균이 평일의 <b style="color:var(--text)">${ww.ratio}배</b>` :
            `평일 하루 평균이 주말의 <b style="color:var(--text)">${(1 / ww.ratio).toFixed(1)}배</b>`;
        const maxAmt = Math.max(1, ...tod.rows.map(r => r.amount));
        return `<div class="card">
            <div class="section-head"><h2>평일 · 주말</h2><span class="caption">${esc(d.compare_label)}</span></div>
            ${ratioText ? `<p class="caption" style="margin:-6px 0 10px;">${ratioText}</p>` : ''}
            <div class="split-row">
                <div class="split-box"><div class="k">평일 <span>${wd.days || 0}일</span></div>
                    <div class="v">${won(wd.amount || 0)}</div>
                    <div class="s">하루 ${won(wd.per_day || 0)} · 건당 ${won(wd.per_tx || 0)}</div></div>
                <div class="split-box"><div class="k">주말 <span>${we.days || 0}일</span></div>
                    <div class="v">${won(we.amount || 0)}</div>
                    <div class="s">하루 ${won(we.per_day || 0)} · 건당 ${won(we.per_tx || 0)}</div></div>
            </div>
            <div class="divider"></div>
            <div class="section-head" style="margin-bottom:2px;"><h2 style="font-size:13.5px;">시간대별 지출</h2>
                <span class="caption">${tod.top ? `${tod.top}에 가장 많아요` : ''}</span></div>
            ${tod.rows.map(r => `
                <div class="tod-row">
                    <div class="label">${esc(r.label)}<small>${esc(r.range)}</small></div>
                    <div class="track"><span style="width:${r.amount ? Math.max(3, r.amount / maxAmt * 100) : 0}%;background:${r.key === 'night' ? 'var(--brand-strong)' : 'var(--brand)'}"></span></div>
                    <div class="val">${r.amount ? won(r.amount) : '—'}<small>${r.count ? `${r.count}건 · ${r.share}%` : '기록 없음'}</small></div>
                </div>`).join('')}
        </div>`;
    }

    /* 반복/단골 지출: 구독·정기 결제 후보 + 자주 가는 곳 */
    function recurringCard(d) {
        const rows = d.recurring || [];
        if (!rows.length) return '';
        return `<div class="card">
            <div class="section-head"><h2>반복되는 지출</h2><span class="caption">최근 3개월</span></div>
            ${rows.map(r => `
                <a class="recur-row" href="/transactions?keyword=${encodeURIComponent(r.title)}&year=${d.year}&month=${d.month}">
                    <span class="kind ${r.kind === '정기' ? '' : 'regular'}">${esc(r.kind)}</span>
                    <div class="grow"><div class="title">${esc(r.title)}</div>
                        <div class="meta">${esc(r.category)} · ${r.count}회 · 최근 ${esc(r.last_date)}${r.kind === '정기' && r.interval_days ? ` · ${r.interval_days}일 간격` : ''}</div></div>
                    <div class="amt">${won(r.avg)}<small>평균</small></div>
                </a>`).join('')}
            <p class="caption" style="margin-top:10px;">정기 결제로 보이는 것부터 보여드려요. 같은 곳에서 되풀이된 결제이고, 누르면 내역을 볼 수 있어요.</p>
        </div>`;
    }

    function weekdayCard(d) {
        if (!d.weekdays.some(w => w.total > 0)) return '';
        const top = d.weekdays.reduce((a, b) => b.average > a.average ? b : a);
        return `<div class="card">
            <div class="section-head"><h2>요일별 하루 평균</h2></div>
            <p class="caption" style="margin:-6px 0 10px;"><b style="color:var(--text)">${top.label}요일</b>에 가장 많이 써요 · 평균 ${won(top.average)}</p>
            <div class="chart-box" style="height: 160px;"><canvas id="weekday-chart" role="img" aria-label="요일별 하루 평균 지출: ${d.weekdays.map(w => `${w.label} ${won(w.average)}`).join(', ')}"></canvas></div>
        </div>`;
    }

    function peopleCard(d) {
        if (!d.people.length) return '';
        // 사람 행을 누르면 그 사람의 이번 달 내역으로 이동 (분류 행 → 내역 이동과 같은 결)
        const href = p => `/transactions?year=${d.year}&month=${d.month}&tx_type=지출&transactor=${encodeURIComponent(p.name)}`;
        return `<div class="card">
            <div class="section-head"><h2>사람별 지출</h2>
                <a class="more" href="/transactions?year=${d.year}&month=${d.month}&tx_type=지출">내역 전체 ${chevron}</a></div>
            <p class="caption" style="margin:-6px 0 8px;">사람을 누르면 그 사람 내역으로 이동해요</p>
            <div class="list">${d.people.map(p => `
                <a class="list-row person-link" href="${href(p)}" aria-label="${esc(p.name)} 내역 보기">
                    <span class="dot" style="background:${window.safeColor(p.color)};margin-top:6px;"></span>
                    <div class="grow">
                        <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline;"><span class="title">${esc(p.name)}</span><b class="num" style="font-size:14.5px">${won(p.amount)} <span class="muted" style="font-weight:600;font-size:12px">${p.share}%</span></b></div>
                        <div class="chips" style="margin-top:6px;">${p.top_categories.map(tc => `<span class="chip" style="cursor:default;padding:4px 8px;font-size:11.5px;">${esc(tc.name)} ${window.wonShort(tc.amount)}</span>`).join('')}</div>
                    </div>${chevron}
                </a>`).join('')}</div>
        </div>`;
    }

    function placesCard(d) {
        if (!d.places.length) return '';
        return `<div class="card">
            <div class="section-head"><h2>자주 쓴 곳</h2><span class="caption">횟수 순</span></div>
            <div class="list">${d.places.map((p, i) => `
                <a class="list-row" href="/transactions?keyword=${encodeURIComponent(p.title)}&year=${d.year}&month=${d.month}">
                    <span class="rank">${i + 1}</span>
                    <div class="grow"><div class="title">${esc(p.title)}</div><div class="meta">${p.count}회 · 건당 평균 ${won(p.amount / p.count)}</div></div>
                    <b class="num" style="font-size:14.5px">${won(p.amount)}</b>
                </a>`).join('')}</div>
        </div>`;
    }

    function bigCard(d) {
        if (!d.top_expenses.length) return '';
        return `<div class="card">
            <div class="section-head"><h2>큰 지출</h2><span class="caption">금액 순 ${d.top_expenses.length}건</span></div>
            <div class="list">${d.top_expenses.map((t, i) => `
                <button type="button" class="list-row" onclick="window.anEdit(${t.id})">
                    <span class="rank">${i + 1}</span>
                    <div class="grow"><div class="title">${esc(t.title || t.category)}</div>
                        <div class="meta">${esc(t.category)} · ${esc(t.transactor)} · ${t.date.slice(5).replace('-', '.')}</div></div>
                    <b class="num" style="font-size:14.5px">${won(t.amount)}</b>
                </button>`).join('')}</div>
        </div>`;
    }

    function drawTrend(d) {
        const el = document.getElementById('trend-chart');
        if (!el || !window.Chart) return;
        const brand = window.cssVar('--brand'), gray = window.cssVar('--surface-3'), ink = window.cssVar('--text-3');
        const n = d.trend.length;
        window.appCharts.trend = new Chart(el, {
            type: 'bar',
            data: {
                labels: d.trend.map(t => t.label),
                datasets: [
                    { label: '지출', data: d.trend.map(t => t.expense), backgroundColor: d.trend.map((_, i) => i === n - 1 ? brand : gray),
                      borderRadius: 4, borderSkipped: 'bottom', maxBarThickness: 22, order: 2 },
                    ...(d.trend_avg ? [{ type: 'line', label: '평균', data: d.trend.map(() => d.trend_avg), borderColor: ink, borderWidth: 1, borderDash: [3, 3], pointRadius: 0, pointHoverRadius: 0, order: 1 }] : []),
                ],
            },
            options: {
                maintainAspectRatio: false,
                layout: { padding: { top: 12 } },
                scales: {
                    x: { grid: { display: false }, border: { color: window.cssVar('--line') } },
                    y: { beginAtZero: true, grid: { color: window.cssVar('--line'), drawTicks: false }, border: { display: false }, ticks: { maxTicksLimit: 4, padding: 6, callback: v => window.wonShort(v) } },
                },
                plugins: { tooltip: { callbacks: { label: it => ` ${it.dataset.label} ${won(it.raw)}` } } },
            },
            plugins: [{ id: 'capLabel', afterDatasetsDraw(chart) {
                // 이번 달 막대 위에만 값 표시 (나머지는 툴팁/표로)
                const meta = chart.getDatasetMeta(0), bar = meta.data[n - 1];
                if (!bar) return;
                const ctx = chart.ctx; ctx.save();
                ctx.font = `700 11.5px ${Chart.defaults.font.family}`; ctx.fillStyle = window.cssVar('--text'); ctx.textAlign = 'center';
                ctx.fillText(window.wonShort(d.trend[n - 1].expense), bar.x, bar.y - 6); ctx.restore();
            } }],
        });
    }

    function drawWeekday(d) {
        const el = document.getElementById('weekday-chart');
        if (!el || !window.Chart) return;
        const brand = window.cssVar('--brand'), gray = window.cssVar('--surface-3');
        const maxAvg = Math.max(...d.weekdays.map(w => w.average));
        window.appCharts.weekday = new Chart(el, {
            type: 'bar',
            data: { labels: d.weekdays.map(w => w.label), datasets: [{ label: '하루 평균', data: d.weekdays.map(w => w.average),
                backgroundColor: d.weekdays.map(w => w.average === maxAvg ? brand : gray), borderRadius: 4, borderSkipped: 'bottom', maxBarThickness: 22 }] },
            options: {
                maintainAspectRatio: false,
                scales: {
                    x: { grid: { display: false }, border: { color: window.cssVar('--line') } },
                    y: { beginAtZero: true, grid: { color: window.cssVar('--line'), drawTicks: false }, border: { display: false }, ticks: { maxTicksLimit: 3, padding: 6, callback: v => window.wonShort(v) } },
                },
                plugins: { tooltip: { callbacks: { label: it => { const w = d.weekdays[it.dataIndex]; return ` 하루 평균 ${won(w.average)} (${w.days}일, 합계 ${won(w.total)})`; } } } },
            },
        });
    }

    function render(d) {
        window.anData = d;
        window.applyChartTheme();
        Object.values(window.appCharts || {}).forEach(c => c && c.destroy());
        window.appCharts = {};
        const body = document.getElementById('an-body');
        body.innerHTML = tiles(d) + (d.has_data
            ? paceCard(d) + trendCard(d) + categoryCard(d) + patternCard(d) + recurringCard(d)
              + weekdayCard(d) + peopleCard(d) + placesCard(d) + bigCard(d)
            : `<div class="card"><div class="empty"><p style="font-size:15px;font-weight:700;color:var(--text);margin-bottom:4px;">${d.month}월에 기록된 내역이 없어요</p><p>내역이 쌓이면 소비 페이스·분류·시간대별 분석을 보여드려요.</p></div></div>`);
        if (d.has_data) { drawTrend(d); drawWeekday(d); }
        prefetchNeighbors();
    }

    // 앞뒤 달 데이터를 미리 받아 둔다 (화살표·스와이프가 기다림 없이 넘어가도록). 실패하면 그냥 다음에 받는다.
    function prefetchNeighbors() {
        window.prefetchNeighbors(function (y, m) {
            const k = key(y, m);
            if (cache[k]) return;
            fetch(`/api/analysis_data?year=${y}&month=${m}`)
                .then(r => r.ok ? r.json() : null)
                .then(d => { if (d) cache[k] = d; })
                .catch(() => {});
        }, window.anY, window.anM);
    }

    async function load(y, m, opts) {
        opts = opts || {};
        window.anY = y; window.anM = m;
        document.getElementById('an-month-label').textContent = `${y}년 ${m}월`;
        window.setStoredMonth(y, m);
        window.history.replaceState(window.history.state, '', `/analysis?year=${y}&month=${m}`);
        localStorage.setItem('gb_last_page', `/analysis?year=${y}&month=${m}`);
        if (!opts.fresh && cache[key(y, m)]) { render(cache[key(y, m)]); return; }
        const body = document.getElementById('an-body');
        // 달을 옮길 때: 흐린 옛 화면 + '불러오는 중' 대신 화면 모양의 스켈레톤
        body.innerHTML = window.pageSkeleton ? window.pageSkeleton('analysis') : '';
        try {
            const res = await fetch(`/api/analysis_data?year=${y}&month=${m}`);
            if (!res.ok) throw new Error();
            const d = await res.json();
            cache[key(y, m)] = d;
            if (window.anY === y && window.anM === m) render(d);
        } catch (e) {
            window.showToast('데이터를 불러오지 못했어요.', 'error');
            body.innerHTML = `<div class="card"><div class="empty">${m}월 분석을 불러오지 못했어요.<br>
                <button type="button" class="btn small" style="margin-top:10px;" onclick="window.anShift(0)">다시 시도</button></div></div>`;
        }
    }

    function shiftTo(y, m, dir) {
        const run = () => {
            window.anY = y; window.anM = m;
            const label = document.getElementById('an-month-label');
            if (label) label.textContent = `${y}년 ${m}월`;
            document.getElementById('an-body').innerHTML = window.pageSkeleton ? window.pageSkeleton('analysis') : '';
            load(y, m);
        };
        if (dir) window.slidePageShift(dir, run); else run();
    }

    window.anShift = function(dir) {
        if (!dir) { load(window.anY, window.anM, {fresh: true}); return; }
        const t = dir > 0 ? window.getNextMonth(window.anY, window.anM) : window.getPrevMonth(window.anY, window.anM);
        shiftTo(t.y, t.m, dir);
    };
    window.swipeMonth = (dir) => window.anShift(dir);
    window.onMonthJump = (y, m) => shiftTo(y, m, 0);
    window.onTxChanged = () => { Object.keys(cache).forEach(k => delete cache[k]); load(window.anY, window.anM, {fresh: true}); };
    window.anEdit = function(id) {
        const t = (window.anData.top_expenses || []).find(x => x.id === id);
        if (t) window.openTxSheet({tx: t});
    };

    render(initial);
});
