/* mypage.js — 내 정보·가계부(닉네임·색상·초대·백업)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */
window.GB.registerPage('mypage', function (cfg) {
    window.__myColor = cfg.myColor;
    window.__togetherColor = cfg.togetherColor;

    // 처리 결과 안내 (서버가 ?msg=... 로 돌려보낸 경우)

        // 처리 결과 안내 (서버가 ?msg=... 로 돌려보낸 경우). 새로고침 시 다시 뜨지 않도록 주소를 정리한다.
        const MESSAGES = {
            nickname_empty: ['닉네임을 입력해주세요.', 'error'],
            nickname_taken: ["'함께' 또는 다른 사람과 같은 닉네임은 쓸 수 없어요.", 'error'],
            invite_regenerated: ['초대 링크를 새로 만들었어요. 이전 링크는 더 이상 쓸 수 없어요.', 'success'],
            import_nofile: ['불러올 CSV 파일을 선택해주세요.', 'error'],
            import_encoding: ['CSV 파일을 읽을 수 없어요. UTF-8 형식인지 확인해주세요.', 'error'],
            import_failed: ['CSV를 불러오는 중 오류가 나서 아무것도 반영하지 않았어요.', 'error'],
        };
        const msg = cfg.msg;
        if (msg === 'imported') {
            let text = `내역 ${cfg.imported || 0}건을 불러왔어요.`;
            if (cfg.skippedDup) text += ` (중복 ${cfg.skippedDup}건 건너뜀)`;
            if (cfg.skippedBad) text += ` (형식 오류 ${cfg.skippedBad}건 건너뜀)`;
            window.showToast(text, 'success');
        } else if (MESSAGES[msg]) {
            window.showToast(MESSAGES[msg][0], MESSAGES[msg][1]);
        }
        if (msg) {
            window.history.replaceState(window.history.state, '', '/mypage');
            localStorage.setItem('gb_last_page', '/mypage');
        }

    const PALETTE = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#4a3aa7', '#e34948'];

    function renderSwatches(containerId, selected, kind) {
        document.getElementById(containerId).innerHTML = PALETTE.map(c =>
            `<button type="button" class="${c === selected ? 'selected' : ''}" aria-label="색 선택" aria-pressed="${c === selected}" onclick="window.pickColor('${kind}', '${c}')" style="background:${window.safeColor(c)}"></button>`).join('');
    }
    renderSwatches('my-color-swatches', window.__myColor, 'mine');
    renderSwatches('together-color-swatches', window.__togetherColor, 'together');

    window.pickColor = async function(kind, color) {
        const fd = new FormData();
        fd.append('color', color); fd.append('ajax', '1');
        try {
            const res = await fetch(kind === 'mine' ? '/update_color' : '/update_together_color', { method: 'POST', body: fd });
            if (!res.ok) { window.showToast(await window.readError(res, '색상을 바꾸지 못했어요.'), 'error'); return; }
            if (kind === 'mine') { window.__myColor = color; renderSwatches('my-color-swatches', color, 'mine'); }
            else { window.__togetherColor = color; renderSwatches('together-color-swatches', color, 'together'); }
            window.showToast('색상을 바꿨어요.', 'success');
        } catch (err) {
            window.showToast('네트워크 오류로 처리하지 못했어요.', 'error');
        }
    };

    window.copyText = async function(id, message) {
        const el = document.getElementById(id);
        try { await navigator.clipboard.writeText(el.value); }
        catch (e) { el.select(); el.setSelectionRange(0, 99999); document.execCommand('copy'); }
        window.showToast(message, 'success');
    };
    window.shareInvite = async function() {
        const url = document.getElementById('invite-link').value;
        if (navigator.share) {
            try { await navigator.share({ title: '가계쀼 초대', text: cfg.inviteText, url }); return; }
            catch (e) { if (e && e.name === 'AbortError') return; }
        }
        window.copyText('invite-link', '초대 링크를 복사했어요.');
    };

    window.confirmLeave = function(userCount) {
        return confirm(userCount <= 1
            ? "혼자 쓰는 가계부예요.\n나가면 모든 내역·분류·설정이 영구적으로 삭제돼요.\n(먼저 CSV로 백업하는 것을 권장해요)\n\n정말 삭제하고 나갈까요?"
            : "가계부에서 나갈까요?\n함께하는 사람은 계속 쓸 수 있어요.");
    };

    window.downloadCSV = async function() {
        try {
            const res = await fetch('/export');
            if (!res.ok) { window.showToast('내보내지 못했어요. 다시 시도해주세요.', 'error'); return; }
            const blob = await res.blob();
            // 안드로이드 앱(WebView)은 blob 다운로드를 못 하므로 앱에 내용을 넘겨 저장한다
            if (window.GagyebbuuAndroid && window.GagyebbuuAndroid.saveText) {
                window.GagyebbuuAndroid.saveText(await blob.text(), 'ledger.csv', 'text/csv');
                return;
            }
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.style.display = 'none'; a.href = url; a.download = 'ledger.csv';
            document.body.appendChild(a); a.click();
            window.URL.revokeObjectURL(url); a.remove();
        } catch (e) {
            window.showToast('네트워크 오류로 내보내지 못했어요.', 'error');
        }
    };
});
