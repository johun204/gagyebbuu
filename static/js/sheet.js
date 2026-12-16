/* sheet.js — 내역 등록/수정 시트와 분류 관리
   시트 마크업은 base.html 이 _tx_sheet.html 로 넣고(화면 전환 때마다 새로 만들어진다),
   이 파일은 한 번만 로드되어 시트가 새로 그려질 때마다 initTxSheet() 로 연결된다.
   - document 에 붙는 리스너(Esc)는 여기서 딱 한 번만 등록한다 (예전에는 화면 이동마다 쌓였다)
   - 폼 제출 리스너는 그때그때의 폼 요소에 붙으므로 DOM 과 함께 사라진다 */
(function () {
    const $ = id => document.getElementById(id);
    const PALETTE = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#4a3aa7', '#e34948'];
    let ME = '';  // 시트를 연 사용자 닉네임 (시트 DOM 의 data-me)
    window.txSheetEditingId = null;

    // Esc 로 시트/분류 창 닫기: 한 번만 등록하고, 그때 화면에 있는 요소를 찾아 처리한다.
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        const cat = document.getElementById('cat-dialog');
        if (cat && cat.open) { cat.close(); return; }
        if (document.getElementById('tx-sheet')) window.closeTxSheet();
    });

    const pad = n => String(n).padStart(2, '0');
    const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const hm = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

    // ---------------- 시간대 (아침·점심·저녁·밤) ----------------
    // 저장은 지금처럼 시각으로 하고, 화면에서만 네 구간 중 하나를 필수로 고른다.
    // 경계는 서버(timeslot.py)와 같다: 아침 05–11시, 점심 11–17시, 저녁 17–22시, 밤 22–05시.
    // 수정·감지 내역을 열 때의 원래 시각. 그 구간을 그대로 두면 저장돼 있던 시각을 지킨다.
    let slotSeedTime = '';

    function slotForTime(hhmm) {
        const h = parseInt(String(hhmm || '').split(':')[0], 10);
        if (isNaN(h)) return null;
        if (h >= 5 && h < 11) return '아침';
        if (h >= 11 && h < 17) return '점심';
        if (h >= 17 && h < 22) return '저녁';
        return '밤';
    }

    window.txSheetSetSlot = function (label) {
        const group = $('txf-slot');
        if (!group || !label) return;
        $('txf-slot-value').value = label;
        const btn = group.querySelector('[data-slot="' + label + '"]');
        const keep = slotSeedTime && slotForTime(slotSeedTime) === label;
        $('txf-time').value = keep ? slotSeedTime : (btn ? btn.dataset.time : '');
        group.querySelectorAll('button').forEach(function (b) {
            const on = b.dataset.slot === label;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
        });
        // 고른 시각이 바뀌면 분류 추천도 다시 (같은 가게라도 점심과 밤을 구분한다)
        if (window.txSheetSuggest) window.txSheetSuggest.refresh();
    };

    window.txSheetSetType = function(type) {
        $('txf-type').value = type;
        $('txf-type-expense').classList.toggle('active', type === '지출');
        $('txf-type-income').classList.toggle('active', type === '수입');
        // 수입/지출이 바뀌면 추천도 다시 (수입은 추천하지 않는다)
        if (window.txSheetSuggest) window.txSheetSuggest.refresh();
    };
    window.txSheetAddAmount = function(n) {
        const cur = parseInt(($('txf-amount').value || '0').replace(/[^0-9]/g, ''), 10) || 0;
        $('txf-amount').value = (cur + n).toLocaleString();
        $('txf-amount').dispatchEvent(new Event('input'));
    };
    window.txSheetSetDay = function(offset) {
        const d = new Date(); d.setDate(d.getDate() + offset);
        $('txf-date').value = ymd(d);
    };

    window.openTxSheet = function(opts) {
        opts = opts || {};
        const tx = opts.tx;
        const draft = !tx && opts.draft ? opts.draft : null;
        const form = $('tx-form');
        $('txf-detected-id').value = draft && draft.detected_id ? draft.detected_id : '';
        $('txf-detected-note').style.display = draft && draft.note ? '' : 'none';
        $('txf-detected-note').textContent = draft && draft.note ? draft.note : '';
        window.txSheetEditingId = tx ? tx.id : null;
        $('tx-sheet-title').textContent = tx ? '내역 수정' : '내역 추가';
        form.action = tx ? `/transaction/${tx.id}/edit` : '/transaction';
        $('txf-delete').style.display = tx ? '' : 'none';
        // 앞서 열었던 화면의 제목 자동완성이 남아 있으면 지금 금액과 다른 목록이 떠 보인다
        if (window.txSheetSuggest) window.txSheetSuggest.hideTitleAC();

        const now = new Date();
        const defDate = opts.date || (typeof window.txSheetDefaultDate === 'function' && window.txSheetDefaultDate()) || ymd(now);
        const src = tx || draft;
        window.txSheetSetType(src ? src.tx_type : '지출');
        $('txf-amount').value = src && Number(src.amount) > 0 ? Number(src.amount).toLocaleString() : '';
        window.syncTransactorGroup($('txf-who'), tx ? (tx.transactor_value || tx.transactor) : ME);
        $('txf-title').value = src ? (src.title || '') : '';
        $('txf-date').value = src ? src.date : defDate;
        // 지금 시각(또는 그 내역의 시각)이 속한 구간을 미리 골라 둔다. 그래도 서버는 구간 없이는 받지 않는다.
        slotSeedTime = src && src.time ? src.time : '';
        window.txSheetSetSlot(slotForTime(slotSeedTime || hm(now)) || '밤');
        $('txf-memo').value = tx ? (tx.memo || '') : '';
        $('txf-exclude-budget').checked = !!(tx && tx.exclude_budget);
        $('txf-exclude-analysis').checked = !!(tx && tx.exclude_analysis);
        $('txf-more').open = !!(tx && (tx.memo || tx.exclude_budget || tx.exclude_analysis));
        if (tx) {
            window.txSheetSuggest.userPicked = false;
            window.txSheetSuggest.setCategoryId(tx.category_id, tx.category);
            window.txSheetSuggest.hideHint();
        } else window.txSheetSuggest.reset().then(() => {
            if (draft && draft.category_id) window.txSheetSuggest.setCategoryId(draft.category_id, draft.category);
            window.txSheetSuggest.refresh();   // 미리 채운 사용처·금액·시각으로 추천 힌트
        });

        $('tx-sheet-overlay').classList.add('active');
        $('tx-sheet').classList.add('active');
        if (!tx) setTimeout(() => $('txf-amount').focus(), 250);
    };

    window.closeTxSheet = function() {
        $('tx-sheet-overlay').classList.remove('active');
        $('tx-sheet').classList.remove('active');
        if (window.txSheetSuggest) window.txSheetSuggest.hideTitleAC();
    };
    const notifyChanged = () => { if (typeof window.onTxChanged === 'function') window.onTxChanged(); };

    /** 시트 DOM 이 새로 그려질 때마다 호출된다 (router → GB.mountPage). */
    window.initTxSheet = function () {
        const sheet = $('tx-sheet');
        const form = $('tx-form');
        if (!sheet || !form) return;  // 가계부가 없는 화면
        ME = sheet.dataset.me || '';

        document.querySelectorAll('#txf-who .dot').forEach(d => d.style.background = window.safeColor(d.dataset.color));

        window.txSheetSuggest = window.initTxSuggest({
            amountInput: $('txf-amount'), titleInput: $('txf-title'), txTypeInput: $('txf-type'),
            catValueInput: $('txf-category'), catButton: $('txf-category-btn'),
            dateInput: $('txf-date'), timeInput: $('txf-time'), hintEl: $('txf-suggest'),
        });
        bindFormSubmit(form);
    };

    function bindFormSubmit(form) {
        form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const btn = $('txf-submit');
        if (btn.disabled) return;
        if (!$('txf-slot-value').value) {   // 필수: 네 구간 중 하나를 고르지 않으면 보내지 않는다
            window.showToast('시간대를 선택해주세요.', 'error');
            return;
        }
        btn.disabled = true;
        const isAdd = !window.txSheetEditingId;
        const fd = new FormData(e.target); fd.append('ajax', '1');
        try {
            const res = await fetch(e.target.action, { method: 'POST', body: fd });
            if (res.ok) {
                let data = {};
                try { data = await res.json(); } catch (_) {}
                window.closeTxSheet();
                if (isAdd && $('txf-detected-id').value && typeof window.onDetectedRegistered === 'function') window.onDetectedRegistered($('txf-detected-id').value);
                if (isAdd && data.auto_category) window.showToast(`과거 내역을 참고해 '${data.auto_category}' 분류로 등록했어요`, 'success');
                else window.showToast(isAdd ? '등록했어요' : '수정했어요', 'success');
                notifyChanged();
            } else {
                window.showToast(await window.readError(res, '저장하지 못했어요. 다시 시도해주세요.'), 'error');
            }
        } catch (err) {
            window.showToast('네트워크 오류로 저장하지 못했어요.', 'error');
        } finally {
            btn.disabled = false;
        }
    });
    }

    window.deleteTx = async function(id) {
        if (!id || !confirm('이 내역을 삭제할까요?')) return;
        try {
            const fd = new FormData(); fd.append('ajax', '1');
            const res = await fetch(`/transaction/${id}/delete`, { method: 'POST', body: fd });
            if (res.ok) {
                window.closeTxSheet();
                window.showToast('삭제했어요', 'success');
                notifyChanged();
            } else {
                window.showToast('삭제하지 못했어요. 다시 시도해주세요.', 'error');
            }
        } catch (err) {
            window.showToast('네트워크 오류로 삭제하지 못했어요.', 'error');
        }
    };

    // ---------------- 분류 관리 ----------------
    window.openCatModal = function() { $('cat-dialog').showModal(); window.loadCategories(); };

    window.loadCategories = async function() {
        const res = await fetch('/api/categories');
        const cats = await res.json();
        window.catDataById = {}; cats.forEach(c => window.catDataById[c.id] = c);
        const esc = window.escapeHtml;
        const list = $('cat-list');
        if (!list) return;
        list.innerHTML = cats.filter(c => c.name !== '미분류').map(c => `
            <div style="padding: 10px 0; border-top: 1px solid var(--line);">
                <div style="display: flex; align-items: center; gap: 8px;">
                    <button type="button" onclick="window.toggleCatColorPicker(${c.id})" aria-label="색상 변경" style="width:22px;height:22px;border-radius:50%;background:${window.safeColor(c.color)};border:none;cursor:pointer;flex-shrink:0;"></button>
                    <input type="text" id="cat-name-${c.id}" value="${esc(c.name)}" maxlength="50" class="input-field" style="display:none; padding:8px 10px; flex:1;">
                    <span id="cat-span-${c.id}" style="font-size: 15px; font-weight: 600; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${esc(c.name)}</span>
                    <button type="button" class="icon-btn" style="width:32px;height:32px;" onclick="window.moveCat(${c.id}, 'up')" aria-label="위로">▲</button>
                    <button type="button" class="icon-btn" style="width:32px;height:32px;" onclick="window.moveCat(${c.id}, 'down')" aria-label="아래로">▼</button>
                    <button type="button" id="cat-edit-btn-${c.id}" class="icon-btn" style="width:32px;height:32px;" onclick="window.enableEdit(${c.id})" aria-label="이름 수정">${window.ICONS.pencil}</button>
                    <button type="button" id="cat-save-btn-${c.id}" class="btn small" style="display:none;" onclick="window.saveCat(${c.id})">저장</button>
                    <button type="button" class="icon-btn" style="width:32px;height:32px;color:var(--critical);" onclick="window.deleteCat(${c.id})" aria-label="삭제">${window.ICONS.trash}</button>
                </div>
                <div id="cat-color-picker-${c.id}" style="display:none; gap:8px; flex-wrap:wrap; padding: 10px 0 0 30px;"></div>
            </div>`).join('');
        if (typeof window.onCategoriesChanged === 'function') window.onCategoriesChanged(cats);
    };

    window.toggleCatColorPicker = function(id) {
        const el = $(`cat-color-picker-${id}`);
        if (!el) return;
        if (el.style.display === 'flex') { el.style.display = 'none'; return; }
        const cat = window.catDataById ? window.catDataById[id] : null;
        const current = cat ? cat.color : null;
        el.innerHTML = PALETTE.map(c => `<button type="button" onclick="window.setCatColor(${id}, '${c}')" aria-label="색 ${c}" style="width:28px;height:28px;border-radius:50%;background:${window.safeColor(c)};border:${c === current ? '3px solid var(--text)' : '3px solid transparent'};cursor:pointer;"></button>`).join('');
        el.style.display = 'flex';
    };
    window.setCatColor = async function(id, color) {
        const res = await fetch(`/api/category/${id}/set_color`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({color}) });
        if (!res.ok) { window.showToast(await window.readError(res, '색상을 바꾸지 못했어요.'), 'error'); return; }
        window.loadCategories();
    };
    window.addCat = async function() {
        const n = $('new_cat_name'); if (!n || !n.value.trim()) return;
        const res = await fetch('/api/category/add', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: n.value}) });
        if (!res.ok) { window.showToast(await window.readError(res, '분류를 추가하지 못했어요.'), 'error'); return; }
        n.value = ''; window.loadCategories();
    };
    window.enableEdit = function(id) {
        $(`cat-span-${id}`).style.display = 'none'; $(`cat-name-${id}`).style.display = 'block';
        $(`cat-edit-btn-${id}`).style.display = 'none'; $(`cat-save-btn-${id}`).style.display = 'inline-flex';
        $(`cat-name-${id}`).focus();
    };
    window.saveCat = async function(id) {
        const name = $(`cat-name-${id}`).value;
        const res = await fetch(`/api/category/${id}/edit`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name}) });
        if (!res.ok) { window.showToast(await window.readError(res, '분류를 수정하지 못했어요.'), 'error'); return; }
        window.loadCategories(); notifyChanged();
    };
    window.deleteCat = async function(id) {
        if (!confirm("분류를 삭제할까요?\n이 분류의 내역은 삭제되지 않고 '미분류'로 옮겨져요.")) return;
        const res = await fetch(`/api/category/${id}/delete`, { method: 'POST' });
        if (!res.ok) { window.showToast(await window.readError(res, '분류를 삭제하지 못했어요.'), 'error'); return; }
        const d = await res.json().catch(() => ({}));
        if (d.moved) window.showToast(`내역 ${d.moved}건을 '미분류'로 옮겼어요.`, 'success');
        window.loadCategories(); notifyChanged();
    };
    window.moveCat = async function(id, dir) {
        const res = await fetch(`/api/category/${id}/move`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({dir}) });
        if (res.ok) window.loadCategories();
    };

})();
