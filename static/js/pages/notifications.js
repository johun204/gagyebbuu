/* notifications.js — 알림(감지된 내역·알림 목록)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */
window.GB.registerPage('notifications', function (cfg) {
    window.ntDetected = cfg.detected;
    window.ntLogs = cfg.logs;


    const $ = id => document.getElementById(id);
    const esc = window.escapeHtml, won = window.won;
    const selected = new Set();

    window.ntShowTab = function(tab) {
        document.querySelectorAll('.ntabs .chip').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
        $('tab-detected').style.display = tab === 'detected' ? '' : 'none';
        $('tab-logs').style.display = tab === 'logs' ? '' : 'none';
    };

    const draftOf = d => ({
        detected_id: d.id, tx_type: d.tx_type, amount: d.amount, title: d.title, date: d.date, time: d.time,
        category_id: d.category_id, category: d.category,
        note: d.amount > 0 ? `${d.source_label || '알림'}에서 감지한 내역이에요. 확인 후 등록하세요.`
                           : `${d.source_label || '알림'}에서 감지한 해외 결제예요. 원화 금액을 입력해 등록하세요.`,
    });

    function renderDetected() {
        const items = window.ntDetected;
        const cnt = $('det-count');
        cnt.textContent = items.length; cnt.style.display = items.length ? '' : 'none';
        [...selected].forEach(id => { if (!items.some(d => d.id === id)) selected.delete(id); });
        if (!items.length) {
            const inApp = !!window.gbApp;
            const isAndroid = /Android/i.test(navigator.userAgent);
            $('det-list').innerHTML = `<div class="empty">감지된 내역이 없어요${!inApp && isAndroid
                ? `<br><br><a class="btn small secondary no-spa" href="https://github.com/johun204/gagyebbuu/releases/latest" target="_blank" rel="noopener">안드로이드 앱 받기</a><br><small>앱을 설치하면 문자·카드앱 알림으로 지출을 자동으로 찾아드려요.</small>` : ''}</div>`;
            $('det-bar').style.display = 'none';
            return;
        }
        $('det-list').innerHTML = items.map(d => {
            const sign = d.tx_type === '수입' ? '+' : '-';
            return `<div class="det-row">
                <input type="checkbox" aria-label="선택" ${selected.has(d.id) ? 'checked' : ''} ${d.amount > 0 ? '' : 'disabled title="금액을 입력해야 등록할 수 있어요"'} onchange="window.detToggle(${d.id}, this.checked)">
                <div class="grow">
                    <div style="display: flex; gap: 8px; align-items: baseline;">
                        <div class="title" style="flex: 1;">${esc(d.title || '(내용 없음)')}</div>
                        <div class="amount ${d.tx_type === '수입' ? 'income-text' : ''}">${d.amount > 0 ? sign + won(d.amount) : '<span class="expense-text" style="font-size:13px">금액 입력 필요</span>'}</div>
                    </div>
                    <div class="meta">${esc(d.date.slice(5).replace('-', '.'))} ${esc(d.time)} · ${esc(d.source_label || '알림')}${d.category ? ` · ${esc(d.category)}` : ''} · <span style="color: ${d.days_left <= 1 ? 'var(--critical)' : 'inherit'}">${d.days_left <= 0 ? '오늘 삭제' : d.days_left + '일 후 삭제'}</span></div>
                    <details><summary>알림 원문</summary><pre>${esc(d.raw_text)}</pre></details>
                    <div class="actions">
                        <button type="button" class="btn small" onclick="window.detEdit(${d.id})">${window.ICONS.pencil} 확인 후 등록</button>
                        <button type="button" class="btn small secondary" onclick="window.detDelete(${d.id})">${window.ICONS.trash} 삭제</button>
                    </div>
                </div>
            </div>`;
        }).join('');
        $('det-bar').style.display = '';
        $('det-all').checked = selected.size > 0 && selected.size === items.filter(d => d.amount > 0).length;
        $('det-register-btn').textContent = selected.size ? `선택한 ${selected.size}건 등록` : '등록할 내역을 선택하세요';
        $('det-register-btn').disabled = !selected.size;
    }

    function renderLogs() {
        const logs = window.ntLogs;
        // 상대방이 등록·수정·삭제한 새 알림이 몇 건인지 탭에 표시한다 (종 배지를 보고 들어왔을 때 어디를 봐야 하는지 보이게)
        const unread = logs.filter(l => !l.is_read).length;
        const cnt = $('log-count');
        if (cnt) { cnt.textContent = unread; cnt.style.display = unread ? '' : 'none'; }
        $('log-list').innerHTML = logs.length ? logs.map(l => `
            <a class="log-row ${l.is_read ? 'read' : ''}" href="${esc(l.url)}">
                <span class="dot"></span>
                <div style="flex: 1; min-width: 0;">
                    <div class="t">${esc(l.title)}</div>
                    ${l.body ? `<div class="b">${esc(l.body)}</div>` : ''}
                    <div class="when">${esc(l.created_at.replace(/-/g, '.'))}</div>
                </div>
            </a>`).join('') : `<div class="empty">받은 알림이 없어요</div>`;
    }

    async function reloadDetected() {
        window.markRefreshing($('det-card'), true);
        try {
            const res = await fetch('/api/detected');
            if (res.ok) { window.ntDetected = (await res.json()).items; renderDetected(); }
        } catch (e) {} finally { window.markRefreshing($('det-card'), false); }
    }

    window.detToggle = function(id, on) { on ? selected.add(id) : selected.delete(id); renderDetected(); };
    window.detSelectAll = function(on) { selected.clear(); if (on) window.ntDetected.forEach(d => { if (d.amount > 0) selected.add(d.id); }); renderDetected(); };
    window.detEdit = function(id) {
        const d = window.ntDetected.find(x => x.id === id);
        if (d) window.openTxSheet({ draft: draftOf(d) });
    };
    window.detDelete = async function(id) {
        if (!confirm('이 감지 내역을 삭제할까요? (가계부에는 등록되지 않아요)')) return;
        try {
            const res = await fetch(`/api/detected/${id}/delete`, { method: 'POST' });
            if (!res.ok) throw new Error();
            window.ntDetected = window.ntDetected.filter(d => d.id !== id);
            renderDetected();
            window.showToast('삭제했어요', 'success');
        } catch (e) { window.showToast('삭제하지 못했어요.', 'error'); }
    };
    window.detRegisterSelected = async function() {
        if (!selected.size) return;
        const btn = $('det-register-btn');
        btn.disabled = true;
        try {
            const res = await fetch('/api/detected/register', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ids: [...selected] }),
            });
            if (!res.ok) { window.showToast(await window.readError(res, '등록하지 못했어요.'), 'error'); }
            else { window.showToast(`${(await res.json()).registered}건을 등록했어요`, 'success'); selected.clear(); }
        } catch (e) { window.showToast('네트워크 오류로 등록하지 못했어요.', 'error'); }
        await reloadDetected();
    };
    window.onDetectedRegistered = id => { window.ntDetected = window.ntDetected.filter(d => String(d.id) !== String(id)); renderDetected(); };
    window.onTxChanged = reloadDetected;

    if (window.gbApp) $('app-settings-card').style.display = '';

    renderDetected();
    renderLogs();

    const params = new URLSearchParams(location.search);
    const openId = parseInt(params.get('detected'), 10);
    const hasUnreadLog = window.ntLogs.some(l => !l.is_read);
    const tabParam = params.get('tab');
    // 종 배지를 보고 들어왔을 때는 새 알림(상대방의 등록·수정·삭제)이 있는 '알림 목록'부터 보여준다.
    //  감지 대기 내역은 쌓여 있는 것이지 방금 온 알림이 아니므로 뒤로 밀어 둔다.
    let tab;
    if (openId) tab = 'detected';
    else if (tabParam === 'logs' || tabParam === 'detected') tab = tabParam;
    else if (hasUnreadLog) tab = 'logs';
    else if (window.ntDetected.length) tab = 'detected';
    else tab = 'logs';
    window.ntShowTab(tab);
    if (openId) {
        window.history.replaceState(window.history.state, '', '/notifications');
        const d = window.ntDetected.find(x => x.id === openId);
        if (d) setTimeout(() => window.openTxSheet({ draft: draftOf(d) }), 150);
        else window.showToast('이미 처리됐거나 보관 기간이 지난 내역이에요.', 'error');
    }

    // 목록을 열었으면 모두 읽음 처리 (화면의 강조 표시와 탭의 새 알림 수는 이번에는 그대로 둔다 —
    //  방금 온 알림이 몇 건이었는지 보이게. 다음에 이 화면을 열면 서버가 읽은 상태로 내려 준다)
    if (hasUnreadLog) fetch('/api/notifications/read_all', { method: 'POST' }).catch(() => {});
});
