// 거래내역 등록 폼 공용 모듈
//  1) 분류 선택 팝업 레이어 (자동분류 유력 후보 순 정렬, 그리드로 표시)
//  2) 금액 입력 시 제목 자동완성 (동일 금액의 최근 3개월 내역 최대 3건)
//  3) 입력 중 실시간 분류 추천 (사용처명·금액·결제 시각을 함께 보내 '추천: 카페' 힌트를 띄운다)
// calendar.html / transactions.html 의 등록·수정 시트에서 initTxSuggest() 로 초기화한다.
(function () {
    var STYLE_ID = 'txsuggest-style';
    var CSS = [
        '#txcat-overlay{position:fixed;inset:0;background:var(--overlay,rgba(17,19,24,.42));z-index:2000;display:none;align-items:flex-end;}',
        '#txcat-overlay.active{display:flex;}',
        '#txcat-panel{background:var(--surface,var(--color-canvas));width:100%;max-width:640px;margin:0 auto;border-radius:20px 20px 0 0;padding:20px 18px calc(env(safe-area-inset-bottom) + 20px);box-sizing:border-box;max-height:80vh;display:flex;flex-direction:column;}',
        '#txcat-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;}',
        '#txcat-head h3{font-size:17px;font-weight:700;}',
        '#txcat-hint{font-size:12.5px;color:var(--text-3,var(--color-muted));margin-bottom:10px;line-height:1.45;}',
        '#txcat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:7px;overflow-y:auto;}',
        '.txcat-chip{padding:11px 8px;border-radius:10px;border:1px solid var(--line,var(--color-line));background:var(--surface,var(--color-canvas));color:var(--text,var(--color-foreground));font-size:13.5px;font-weight:600;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:6px;text-align:center;line-height:1.3;}',
        '.txcat-chip .dot{width:7px;height:7px;border-radius:50%;flex-shrink:0;}',
        '.txcat-chip.suggested{border-color:var(--brand,var(--color-action));background:var(--brand-soft,transparent);color:var(--brand,var(--color-action));}',
        '#txcat-close{background:none;border:none;color:var(--text-3,var(--color-muted));font-size:16px;padding:4px 8px;cursor:pointer;}',
        '.txcat-btn{text-align:left;cursor:pointer;}',
        '.txtitle-ac{position:absolute;left:0;right:0;top:100%;margin-top:2px;background:var(--surface,var(--color-canvas));border:1px solid var(--line,var(--color-line));border-radius:10px;z-index:20;box-shadow:0 8px 20px rgba(0,0,0,.12);overflow:hidden;display:none;}',
        '.txtitle-ac.active{display:block;}',
        '.txtitle-ac button{display:block;width:100%;text-align:left;padding:10px 13px;background:none;border:none;border-bottom:1px solid var(--line,var(--color-line));font-size:14px;font-family:inherit;color:var(--text,var(--color-foreground));cursor:pointer;}',
        '.txtitle-ac button:last-child{border-bottom:none;}'
    ].join('');

    var overlay, panel, grid, hint, activeInst = null;

    function ensureStyle() {
        if (document.getElementById(STYLE_ID)) return;
        var s = document.createElement('style');
        s.id = STYLE_ID;
        s.textContent = CSS;
        document.head.appendChild(s);
    }

    function ensureModal() {
        // SPA 네비게이션으로 이 스크립트가 다시 실행돼도 모달은 body에 하나만 유지한다.
        var existing = document.getElementById('txcat-overlay');
        if (existing) {
            overlay = existing;
            panel = overlay.querySelector('#txcat-panel');
            grid = overlay.querySelector('#txcat-grid');
            hint = overlay.querySelector('#txcat-hint');
            return;
        }
        overlay = document.createElement('div');
        overlay.id = 'txcat-overlay';
        overlay.innerHTML =
            '<div id="txcat-panel">' +
            '  <div id="txcat-head">' +
            '    <h3>분류 선택</h3>' +
            '    <button type="button" id="txcat-close" aria-label="닫기">✕</button>' +
            '  </div>' +
            '  <p id="txcat-hint"></p>' +
            '  <div id="txcat-grid"></div>' +
            '</div>';
        document.body.appendChild(overlay);
        panel = overlay.querySelector('#txcat-panel');
        grid = overlay.querySelector('#txcat-grid');
        hint = overlay.querySelector('#txcat-hint');
        overlay.addEventListener('click', function (e) { if (e.target === overlay) closeModal(); });
        overlay.querySelector('#txcat-close').addEventListener('click', closeModal);
    }

    function closeModal() {
        if (overlay) overlay.classList.remove('active');
        activeInst = null;
    }

    // Esc 로 분류 팝업 닫기 (리스너는 한 번만 등록한다)
    if (!window.__txcatEscBound) {
        window.__txcatEscBound = true;
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && overlay && overlay.classList.contains('active')) closeModal();
        });
    }

    /* 추천에 함께 보낼 금액·결제 시각 (시트에 없으면 생략) */
    function suggestParams(inst) {
        var cfg = inst.cfg;
        var params = new URLSearchParams({
            title: (cfg.titleInput.value || '').trim(),
            amount: (cfg.amountInput.value || '').replace(/[^0-9]/g, ''),
            tx_type: cfg.txTypeInput.value || '지출'
        });
        if (cfg.dateInput && cfg.dateInput.value) params.set('date', cfg.dateInput.value);
        if (cfg.timeInput && cfg.timeInput.value) params.set('time', cfg.timeInput.value);
        return params;
    }

    function matchText(m) {
        if (!m) return '';
        var when = (m.date || '').slice(5).replace('-', '.');
        return "지난번 '" + m.title + "' " + (m.amount ? Number(m.amount).toLocaleString() + '원' : '') + (when ? ' · ' + when : '') + ' 기준이에요.';
    }

    async function openModal(inst) {
        ensureModal();
        activeInst = inst;
        grid.innerHTML = '<div style="color:var(--text-3,var(--color-muted));font-size:13px;padding:8px;">불러오는 중...</div>';
        hint.textContent = '';
        overlay.classList.add('active');

        var data;
        try {
            var res = await fetch('/api/category_suggest?' + suggestParams(inst).toString());
            data = await res.json();
        } catch (e) {
            grid.innerHTML = '<div style="color:var(--expense,var(--color-danger));font-size:13px;padding:8px;">분류를 불러오지 못했습니다.</div>';
            return;
        }
        if (activeInst !== inst) return; // 그 사이 다른 폼이 열었으면 무시

        (data.items || []).forEach(function (c) { inst.catMap[c.id] = c; });
        if (data.matched) hint.textContent = matchText(data.matched);
        grid.innerHTML = '';
        (data.items || []).forEach(function (c) {
            var b = document.createElement('button');
            b.type = 'button';
            b.className = 'txcat-chip' + (data.matched_id && c.id === data.matched_id ? ' suggested' : '');
            var safeColor = /^#[0-9a-fA-F]{6}$/.test(c.color || '') ? c.color : null;
            b.innerHTML = (safeColor ? '<span class="dot" style="background:' + safeColor + ';"></span>' : '') +
                '<span>' + window.escapeHtml(c.name) + '</span>';
            b.addEventListener('click', function () {
                inst.setCategoryId(c.id, c.name, {user: true});
                closeModal();
            });
            grid.appendChild(b);
        });
    }

    window.initTxSuggest = function (cfg) {
        // cfg: { amountInput, titleInput, txTypeInput, catValueInput(hidden), catButton,
        //        dateInput?, timeInput?, hintEl? }
        ensureStyle();

        var inst = { cfg: cfg, catMap: {}, uncatId: null, userPicked: false };
        var hintEl = cfg.hintEl || null;
        var suggestSeq = 0, suggestTimer = null;

        // --- 분류 값/라벨 ---
        inst.setCategoryId = function (id, name, opts) {
            if (opts && opts.user) inst.userPicked = true;
            cfg.catValueInput.value = (id == null ? '' : id);
            var label = name || (inst.catMap[id] && inst.catMap[id].name) || '분류 선택';
            cfg.catButton.textContent = label;
            if (opts && opts.user) inst.hideHint();
        };
        inst.hideHint = function () {
            if (!hintEl) return;
            hintEl.style.display = 'none';
            hintEl.innerHTML = '';
        };
        inst.reset = async function () {
            inst.hideTitleAC();
            inst.userPicked = false;
            if (inst.uncatId == null) await loadCats();
            inst.setCategoryId(inst.uncatId, '미분류');
            inst.hideHint();
        };

        async function loadCats() {
            try {
                var res = await fetch('/api/categories');
                var cats = await res.json();
                cats.forEach(function (c) {
                    inst.catMap[c.id] = c;
                    if (c.name === '미분류') inst.uncatId = c.id;
                });
            } catch (e) { /* 팝업 열 때 다시 시도됨 */ }
        }
        loadCats();

        cfg.catButton.addEventListener('click', function () { openModal(inst); });

        // --- 입력 중 실시간 추천 힌트 ---
        function renderHint(data) {
            if (!hintEl) return;
            var current = Number(cfg.catValueInput.value) || null;
            // 사용자가 분류를 직접 골랐거나, 이미 같은 분류면 힌트를 띄우지 않는다
            if (!data.matched_id || inst.userPicked || data.matched_id === current) { inst.hideHint(); return; }
            var cat = (data.items || []).filter(function (c) { return c.id === data.matched_id; })[0];
            if (!cat) { inst.hideHint(); return; }
            var safeColor = /^#[0-9a-fA-F]{6}$/.test(cat.color || '') ? cat.color : null;
            hintEl.innerHTML = '<span>추천</span><button type="button">' +
                (safeColor ? '<span class="dot" style="background:' + safeColor + '"></span>' : '') +
                window.escapeHtml(cat.name) + '</button>' +
                '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' +
                window.escapeHtml(data.matched ? data.matched.title || '' : '') + '</span>';
            hintEl.style.display = 'flex';
            var btn = hintEl.querySelector('button');
            if (btn) btn.addEventListener('click', function () { inst.setCategoryId(cat.id, cat.name, {user: true}); });
        }

        async function querySuggest() {
            if (!hintEl) return;
            var title = (cfg.titleInput.value || '').trim();
            if (!title) { inst.hideHint(); return; }
            var seq = ++suggestSeq;
            try {
                var res = await fetch('/api/category_suggest?' + suggestParams(inst).toString());
                if (!res.ok) return;
                var data = await res.json();
                if (seq !== suggestSeq || !document.body.contains(hintEl)) return;
                renderHint(data);
            } catch (e) { /* 추천은 없어도 입력에는 지장이 없다 */ }
        }

        inst.refresh = function () {
            clearTimeout(suggestTimer);
            suggestTimer = setTimeout(querySuggest, 320);
        };

        if (hintEl) {
            cfg.titleInput.addEventListener('input', inst.refresh);
            cfg.amountInput.addEventListener('input', inst.refresh);
            if (cfg.dateInput) cfg.dateInput.addEventListener('change', inst.refresh);
            if (cfg.timeInput) cfg.timeInput.addEventListener('change', inst.refresh);
            cfg.titleInput.addEventListener('blur', function () { setTimeout(function () { /* 힌트는 남겨 둔다 */ }, 0); });
        }

        // --- 제목 자동완성 ---
        var wrap = cfg.titleInput.parentElement;
        wrap.style.position = 'relative';
        var ac = document.createElement('div');
        ac.className = 'txtitle-ac';
        wrap.appendChild(ac);

        inst.hideTitleAC = function () { ac.classList.remove('active'); };

        function renderAC(titles) {
            if (!titles || !titles.length) { inst.hideTitleAC(); return; }
            ac.innerHTML = '';
            titles.forEach(function (t) {
                var b = document.createElement('button');
                b.type = 'button';
                b.textContent = t;
                b.addEventListener('mousedown', function (e) {
                    e.preventDefault(); // blur 보다 먼저 처리
                    cfg.titleInput.value = t;
                    inst.hideTitleAC();
                    inst.refresh();
                });
                ac.appendChild(b);
            });
            ac.classList.add('active');
        }

        async function queryAC() {
            var amt = (cfg.amountInput.value || '').replace(/[^0-9]/g, '');
            if (!amt) { inst.hideTitleAC(); return; }
            var params = new URLSearchParams({ amount: amt, tx_type: cfg.txTypeInput.value || '지출' });
            try {
                var res = await fetch('/api/title_suggest?' + params.toString());
                renderAC(await res.json());
            } catch (e) { inst.hideTitleAC(); }
        }

        var t;
        cfg.amountInput.addEventListener('input', function () {
            clearTimeout(t);
            t = setTimeout(queryAC, 250);
        });
        cfg.titleInput.addEventListener('focus', queryAC);
        cfg.titleInput.addEventListener('blur', function () { setTimeout(inst.hideTitleAC, 150); });
        cfg.titleInput.addEventListener('keydown', function (e) { if (e.key === 'Escape') inst.hideTitleAC(); });

        return inst;
    };
})();
