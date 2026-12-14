/* home.js — 홈(이번 달 소비 요약)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다.
   구성: 이번 달 지출 요약(전월 동기간 대비) → 남은 예산/하루 권장/하루 평균 → 예산 진행 → 인사이트
        → 누적 지출 흐름 → 분류 → 사람별 → 최근 내역 */
window.GB.registerPage('home', function (cfg) {
    const initial = cfg.initial;
    window.homeY = cfg.y;
    window.homeM = cfg.m;


    const esc = window.escapeHtml, won = window.won;
    const cache = {};
    const key = (y, m) => `${y}-${m}`;
    cache[key(window.homeY, window.homeM)] = initial;

    function hexToRgba(hex, a) {
        const h = hex.replace('#', '');
        const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16);
        return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
    }

    const periodText = d => (d.is_current && !d.has_future) ? `${d.month}월 1일–${d.elapsed}일` : `${d.month}월`;

    function deltaChip(d) {
        if (d.expense_change_pct === null || d.prev_expense_same === 0) return `<span class="delta flat">비교할 기록 없음</span>`;
        const diff = d.expense - d.prev_expense_same;
        if (diff === 0) return `<span class="delta flat">전월과 같아요</span>`;
        const up = diff > 0;
        return `<span class="delta ${up ? 'up' : 'down'}">${up ? '▲' : '▼'} ${Math.abs(d.expense_change_pct)}%</span>`;
    }

    function deltaLine(d) {
        if (d.expense_change_pct === null || d.prev_expense_same === 0) return `${d.compare_label}에는 쓴 내역이 없어요`;
        const diff = d.expense - d.prev_expense_same;
        if (diff === 0) return `${d.compare_label}과 같은 금액을 썼어요`;
        return `${d.compare_label}보다 <b style="color:${diff > 0 ? 'var(--expense)' : 'var(--good)'}">${won(Math.abs(diff))}</b> ${diff > 0 ? '더 썼어요' : '덜 썼어요'}`;
    }

    /* 핵심 지표 3칸: 남은 예산 · 하루 권장 · 하루 평균 (+ 예산이 없으면 월말 예상) */
    function statRow(d) {
        const b = d.budget, sp = d.spending || {};
        const over = b && b.spent > b.budget;
        const items = [];
        if (b) {
            items.push({k: '남은 예산', v: over ? `−${won(Math.abs(b.remaining))}` : won(b.remaining),
                        color: over ? 'var(--expense)' : 'var(--text)'});
        }
        if (b && b.per_day !== null) items.push({k: '하루 권장', v: won(b.per_day)});
        else if (sp.projected !== null && sp.projected !== undefined) items.push({k: d.is_current ? '월말 예상' : '지출 합계', v: won(sp.projected)});
        items.push({k: '하루 평균', v: sp.daily_avg !== undefined ? won(sp.daily_avg) : won(b ? b.daily_avg : 0)});
        return `<div class="stat-row">${items.map(i => `
            <div class="stat"><div class="k">${esc(i.k)}</div>
                <div class="v" style="color:${i.color || 'var(--text)'}">${i.v}</div></div>`).join('')}</div>`;
    }

    function budgetBlock(d) {
        const b = d.budget;
        if (!b) {
            return `<a href="/settings#budget" class="budget-hint" style="text-decoration:none;margin-top:16px;">${window.ICONS.info}<span>월 예산을 정하면 <b>남은 금액</b>과 <b>하루에 쓸 수 있는 금액</b>을 알려드려요.</span></a>`;
        }
        const pct = Math.min(b.used_pct, 100);
        const over = b.spent > b.budget;
        const ahead = b.pace_pct !== null && b.used_pct > b.pace_pct + 5;
        const color = over ? 'var(--critical)' : ahead ? 'var(--warning)' : 'var(--brand)';
        const marker = b.pace_pct !== null ? `<div class="marker" style="left:calc(${b.pace_pct}% - 1px)" title="오늘까지 권장 사용률 ${b.pace_pct}%"></div>` : '';
        let hint;
        if (over) hint = `${window.ICONS.alert}<span>예산을 <b>${won(b.spent - b.budget)}</b> 넘었어요.</span>`;
        else if (b.per_day !== null) hint = `${window.ICONS.check}<span>남은 <b>${b.days_left}일</b> 동안 하루 <b>${won(b.per_day)}</b>씩 쓸 수 있어요.</span>`;
        else hint = `${window.ICONS.check}<span>예산 안에서 <b>${won(b.remaining)}</b> 남기고 마무리했어요.</span>`;
        return `
        <div class="budget-box">
            <div class="budget-top">
                <span><b style="color:${over ? 'var(--critical)' : 'var(--text)'};font-variant-numeric:tabular-nums">${b.used_pct}%</b> <span class="muted">사용</span>
                    <span class="muted" style="margin-left:6px">· ${won(b.spent)} / ${won(b.budget)}</span></span>
                <span class="muted">${over ? `초과 ${won(b.spent - b.budget)}` : `남음 ${won(b.remaining)}`}</span>
            </div>
            <div class="meter" role="img" aria-label="예산 사용률 ${b.used_pct}%${b.pace_pct !== null ? ', 오늘까지 권장 ' + b.pace_pct + '%' : ''}"><div class="fill" style="width:${pct}%;background:${color}"></div>${marker}</div>
            <div class="budget-hint ${over ? 'over' : ''}">${hint}</div>
        </div>`;
    }

    function insightsCard(d) {
        if (!d.insights.length) return '';
        const ico = {critical: 'alert', warning: 'alert', good: 'check', info: 'info'};
        const label = {critical: '초과', warning: '주의', good: '좋아요', info: '참고'};
        return `<div class="card tight">${d.insights.map(i =>
            `<div class="insight ${i.level}">${window.ICONS[ico[i.level]]}<span><span class="sr-only">${label[i.level]}: </span>${esc(i.text)}</span></div>`).join('')}</div>`;
    }

    function peopleCard(d) {
        if (!d.people.length) return '';
        const total = d.people.reduce((s, p) => s + p.amount, 0);
        // 사람을 누르면 그 사람의 이번 달 내역으로 바로 이동한다 (분류 행 → 내역 이동과 같은 결)
        const personHref = p => `/transactions?year=${d.year}&month=${d.month}&tx_type=지출&transactor=${encodeURIComponent(p.name)}`;
        return `<div class="card">
            <div class="section-head"><h2>누가 얼마나 썼을까</h2>
                <a class="more" href="/transactions?year=${d.year}&month=${d.month}&tx_type=지출">내역 전체 ${window.ICONS['chevron-right']}</a></div>
            <p class="caption" style="margin:-6px 0 8px;">예산 기준 · 사람을 누르면 그 사람 내역으로 이동해요</p>
            <div class="stack" role="img" aria-label="${d.people.map(p => `${esc(p.name)} ${p.share}%`).join(', ')}">
                ${d.people.map(p => `<span style="width:${total ? p.amount / total * 100 : 0}%;background:${window.safeColor(p.color)}"></span>`).join('')}</div>
            <div style="margin-top: 8px;">${d.people.map(p => `
                <a class="person-row" href="${personHref(p)}" aria-label="${esc(p.name)} 내역 보기"><span class="dot" style="background:${window.safeColor(p.color)}"></span>
                    <span class="name">${esc(p.name)}</span><span class="muted num" style="font-size:12.5px">${p.share}%</span>
                    <b class="num" style="min-width:96px;text-align:right;font-size:14px">${won(p.amount)}</b>
                    ${window.ICONS['chevron-right']}</a>`).join('')}</div>
        </div>`;
    }

    function categoryCard(d) {
        if (!d.categories.length) return '';
        const max = Math.max(...d.categories.map(c => c.amount));
        const rows = d.categories.map(c => {
            let ch = '';
            if (c.change_pct !== null && c.change_pct !== 0) ch = `<span class="change ${c.change_pct > 0 ? 'up' : 'down'}">${c.change_pct > 0 ? '▲' : '▼'}${Math.abs(c.change_pct) >= 1000 ? '999%+' : Math.abs(c.change_pct) + '%'}</span>`;
            else if (c.id && c.prev_amount === 0) ch = `<span class="change muted">새로 생김</span>`;
            const inner = `
                <span class="dot" style="background:${window.safeColor(c.color)};width:7px;height:7px"></span>
                <div class="grow">
                    <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline;">
                        <span class="title">${esc(c.name)}</span><b class="num" style="font-size:14.5px">${won(c.amount)}</b></div>
                    <div class="meta"><span>${c.share}%</span>${ch ? '·' + ch : ''}</div>
                    <div class="bar"><span style="width:${max ? c.amount / max * 100 : 0}%;background:${window.safeColor(c.color)}"></span></div>
                </div>`;
            return c.id
                ? `<a class="list-row cat-row" href="/transactions?category_id=${c.id}&year=${d.year}&month=${d.month}&tx_type=지출">${inner}</a>`
                : `<div class="list-row cat-row">${inner}</div>`;
        }).join('');
        const budgets = d.category_budgets.length ? `
            <div class="divider"></div>
            <div class="section-head" style="margin-bottom:8px;"><h2 style="font-size:13.5px;">분류별 예산</h2><a class="more" href="/settings#budget">설정 ${window.ICONS['chevron-right']}</a></div>
            ${d.category_budgets.map(b => {
                const over = b.spent > b.budget;
                return `<div style="padding:6px 0;"><div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:5px;">
                    <span>${esc(b.name)}</span><span class="num ${over ? 'expense-text' : 'muted'}">${won(b.spent)} / ${won(b.budget)}</span></div>
                    <div class="meter thin" role="img" aria-label="${esc(b.name)} 예산 ${b.used_pct}% 사용"><div class="fill" style="width:${Math.min(b.used_pct, 100)}%;background:${over ? 'var(--critical)' : b.used_pct >= 80 ? 'var(--warning)' : 'var(--brand)'}"></div></div></div>`;
            }).join('')}` : '';
        return `<div class="card">
            <div class="section-head"><h2>어디에 썼을까</h2><a class="more" href="/analysis?year=${d.year}&month=${d.month}">분석 ${window.ICONS['chevron-right']}</a></div>
            <div class="list">${rows}</div>${budgets}
            <p class="caption" style="margin-top:10px;">${esc(d.compare_label)} 대비 · 분류를 누르면 내역을 볼 수 있어요</p>
        </div>`;
    }

    function recentCard(d) {
        if (!d.recent.length) return '';
        return `<div class="card">
            <div class="section-head"><h2>최근 내역</h2><a class="more" href="/transactions?year=${d.year}&month=${d.month}">전체 ${window.ICONS['chevron-right']}</a></div>
            <div class="list">${d.recent.map(t => `
                <button type="button" class="list-row" onclick="window.homeEdit(${t.id})">
                    <span class="avatar" style="background:${window.safeColor(t.category_color)}">${esc((t.category || '?').slice(0, 1))}</span>
                    <div class="grow"><div class="title">${esc(t.title || t.category)}</div>
                        <div class="meta"><span class="dot" style="width:6px;height:6px;background:${window.safeColor(t.transactor_color)}"></span>${esc(t.transactor)} · ${esc(t.category)} · ${t.date.slice(5).replace('-', '.')}</div></div>
                    <span class="amount ${t.tx_type === '수입' ? 'income-text' : ''}">${t.tx_type === '수입' ? '+' : '-'}${won(t.amount)}</span>
                </button>`).join('')}</div>
        </div>`;
    }

    function render(d) {
        window.homeData = d;
        const body = document.getElementById('home-body');
        if (!d.has_data) {
            body.innerHTML = `<div class="card"><div class="empty">
                <p style="font-size:15px;font-weight:700;color:var(--text);margin-bottom:4px;">${d.month}월에 기록된 내역이 없어요</p>
                <p style="margin-bottom:16px;">아래 + 버튼으로 첫 내역을 추가해보세요.</p>
                <button type="button" class="btn small" onclick="window.openTxSheet()">내역 추가하기</button></div></div>`;
            return;
        }
        body.innerHTML = `
            <div class="card">
                <div class="hero-top">
                    <div style="min-width:0;">
                        <div class="hero-label">${periodText(d)} 지출</div>
                        <div class="hero-value">${won(d.expense).replace('원', '<span class="hero-unit">원</span>')}</div>
                    </div>
                    ${deltaChip(d)}
                </div>
                <div class="hero-sub">${deltaLine(d)}</div>
                ${statRow(d)}
                ${budgetBlock(d)}
            </div>
            ${insightsCard(d)}
            <div class="card">
                <div class="section-head"><h2>누적 지출 흐름</h2><span class="caption">${d.is_current ? `오늘까지 ${won((d.spending && d.has_future) ? d.spending.spent : d.expense)}` : `합계 ${won(d.expense)}`}</span></div>
                <div class="chart-box" style="height: 180px;"><canvas id="pace-chart" role="img" aria-label="일별 누적 지출: ${d.month}월 ${won(d.expense)}"></canvas></div>
                <div class="legend"><span><i class="line" style="background:var(--brand)"></i>${d.month}월</span><span><i class="line" style="background:var(--line-strong)"></i>지난달</span>${d.budget ? '<span><i class="line" style="background:var(--warning)"></i>예산</span>' : ''}</div>
            </div>
            ${categoryCard(d)}
            ${peopleCard(d)}
            ${recentCard(d)}`;
        drawPace(d);
        prefetchNeighbors();
    }

    // 앞뒤 달 데이터를 미리 받아 둔다 (화살표·스와이프가 기다림 없이 넘어가도록). 실패하면 그냥 다음에 받는다.
    function prefetchNeighbors() {
        window.prefetchNeighbors(function (y, m) {
            const k = key(y, m);
            if (cache[k]) return;
            fetch(`/api/home_data?year=${y}&month=${m}`)
                .then(r => r.ok ? r.json() : null)
                .then(d => { if (d) cache[k] = d; })
                .catch(() => {});
        }, window.homeY, window.homeM);
    }

    function drawPace(d) {
        const el = document.getElementById('pace-chart');
        if (!el || !window.Chart) return;
        window.applyChartTheme();
        const brand = window.cssVar('--brand'), gray = window.cssVar('--line-strong'), warn = window.cssVar('--warning'), surface = window.cssVar('--surface');
        const n = d.days_in_month;
        const labels = Array.from({length: n}, (_, i) => i + 1);
        const prev = labels.map((_, i) => i < d.pace.previous.length ? d.pace.previous[i] : null);
        const cur = d.pace.current;
        let last = -1; cur.forEach((v, i) => { if (v !== null) last = i; });
        const datasets = [
            { label: `${d.month}월`, data: cur, borderColor: brand, backgroundColor: hexToRgba(brand, .07), fill: 'origin', borderWidth: 2, tension: .25,
              pointRadius: cur.map((_, i) => i === last ? 4 : 0), pointBackgroundColor: brand, pointBorderColor: surface, pointBorderWidth: 2, pointHoverRadius: 4 },
            { label: '지난달', data: prev, borderColor: gray, borderWidth: 1.5, tension: .25, pointRadius: 0, pointHoverRadius: 4, borderDash: [4, 3] },
        ];
        if (d.budget) datasets.push({ label: '예산', data: labels.map(() => d.budget.budget), borderColor: warn, borderWidth: 1, borderDash: [2, 3], pointRadius: 0, pointHoverRadius: 0 });
        window.appCharts = window.appCharts || {};
        if (window.appCharts.pace) window.appCharts.pace.destroy();
        window.appCharts.pace = new Chart(el, {
            type: 'line', data: { labels, datasets },
            options: {
                maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
                layout: { padding: { top: 6, right: 2 } },
                scales: {
                    x: { grid: { display: false }, border: { color: window.cssVar('--line') }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 5, callback: (v, i) => labels[i] + '일' } },
                    y: { beginAtZero: true, grid: { color: window.cssVar('--line'), drawTicks: false }, border: { display: false }, ticks: { maxTicksLimit: 4, padding: 6, callback: v => window.wonShort(v) } },
                },
                plugins: { tooltip: { callbacks: { title: items => `${items[0].label}일까지`, label: it => it.raw === null ? null : ` ${it.dataset.label} ${won(it.raw)}` } } },
            },
        });
    }

    async function load(y, m, opts) {
        opts = opts || {};
        window.homeY = y; window.homeM = m;
        document.getElementById('home-month-label').textContent = `${y}년 ${m}월`;
        window.setStoredMonth(y, m);
        window.history.replaceState(window.history.state, '', `/home?year=${y}&month=${m}`);
        localStorage.setItem('gb_last_page', `/home?year=${y}&month=${m}`);
        const body = document.getElementById('home-body');
        if (!opts.fresh && cache[key(y, m)]) { render(cache[key(y, m)]); return; }
        // 달을 옮길 때: 흐린 옛 화면 + '불러오는 중' 대신 화면 모양의 스켈레톤
        body.innerHTML = window.pageSkeleton ? window.pageSkeleton('home') : '';
        try {
            const res = await fetch(`/api/home_data?year=${y}&month=${m}`);
            if (!res.ok) throw new Error();
            const d = await res.json();
            cache[key(y, m)] = d;
            if (window.homeY === y && window.homeM === m) render(d);
        } catch (e) {
            window.showToast('데이터를 불러오지 못했어요.', 'error');
            body.innerHTML = `<div class="card"><div class="empty">${m}월 내역을 불러오지 못했어요.<br>
                <button type="button" class="btn small" style="margin-top:10px;" onclick="window.homeShift(0)">다시 시도</button></div></div>`;
        }
    }

    // 좌우 이동·월 선택: 방향감 있는 전환과 함께 새 달을 불러온다 (스와이프는 router 가 넘겨준다)
    function shiftTo(y, m, dir) {
        const run = () => {
            window.homeY = y; window.homeM = m;
            const label = document.getElementById('home-month-label');
            if (label) label.textContent = `${y}년 ${m}월`;
            document.getElementById('home-body').innerHTML = window.pageSkeleton ? window.pageSkeleton('home') : '';
            load(y, m);
        };
        if (dir) window.slidePageShift(dir, run); else run();
    }

    window.homeShift = function(dir) {
        if (!dir) { load(window.homeY, window.homeM, {fresh: true}); return; }
        const t = dir > 0 ? window.getNextMonth(window.homeY, window.homeM) : window.getPrevMonth(window.homeY, window.homeM);
        shiftTo(t.y, t.m, dir);
    };
    window.swipeMonth = (dir) => window.homeShift(dir);
    window.onMonthJump = (y, m) => shiftTo(y, m, 0);
    window.onTxChanged = () => { Object.keys(cache).forEach(k => delete cache[k]); load(window.homeY, window.homeM, {fresh: true}); };
    window.homeEdit = function(id) {
        const t = (window.homeData.recent || []).find(x => x.id === id);
        if (t) window.openTxSheet({tx: t});
    };

    render(initial);
});
