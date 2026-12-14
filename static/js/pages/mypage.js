/* mypage.js — 내 정보·가계부(닉네임·색상·초대·백업)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */

/* AI 분석 프롬프트 복사는 화면이 마운트되기 전에 버튼이 눌려도 동작해야 한다
   (mount 안에서 window.copyAIPrompt 를 정의하면, 마운트가 늦거나 그 전에 오류가 나면 버튼이 무반응이 된다).
   버튼은 onclick="window.copyAIPrompt()" 로 부르므로 스크립트가 로드될 때 바로 준비해 둔다. */
(function () {
    // 긴 글(프롬프트)을 클립보드에 넣는다. 클립보드 API 가 막힌 브라우저(설치된 PWA·앱 내 웹뷰·구형)는 임시 입력칸으로 복사한다.
    async function copyLongText(text) {
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(text);
                return true;
            }
        } catch (e) { /* 아래 폴백으로 */ }
        try {
            const ta = document.createElement('textarea');
            ta.value = text;
            // 모바일 PWA(안드로이드·iOS standalone)에서 execCommand('copy') 가 선택을 잡으려면
            // 화면 안에 실제로 그려져 있어야 하고, 16px 미만 글자는 iOS 가 확대해 버린다.
            // 위치를 옮기지 않고(preventScroll) 화면 밖으로 밀지 않도록 top:0/left:0 + 투명으로 둔다.
            ta.readOnly = true;
            ta.setAttribute('aria-hidden', 'true');
            ta.style.position = 'fixed';
            ta.style.top = '0';
            ta.style.left = '0';
            ta.style.width = '1px';
            ta.style.height = '1px';
            ta.style.padding = '0';
            ta.style.border = '0';
            ta.style.opacity = '0';
            ta.style.fontSize = '16px';
            document.body.appendChild(ta);
            const previous = document.activeElement;
            ta.focus({ preventScroll: true });
            ta.select();
            ta.setSelectionRange(0, text.length);
            const ok = document.execCommand('copy');
            ta.remove();
            if (previous && previous.focus) { try { previous.focus({ preventScroll: true }); } catch (e) {} }
            return ok;
        } catch (e) {
            return false;
        }
    }

    // 데이터 백업 카드: CSV 와 함께 AI 에 붙여넣을 분석 프롬프트를 복사한다 (미리보기 본문을 그대로 복사)
    window.copyAIPrompt = async function () {
        const el = document.getElementById('ai-prompt-text');
        const text = el ? el.textContent.trim() : '';
        if (!text) {
            window.showToast('프롬프트를 불러오지 못했어요. 새로고침 후 다시 시도해주세요.', 'error');
            return false;
        }
        if (await copyLongText(text)) {
            window.showToast('AI 분석 프롬프트를 복사했어요. CSV 파일과 함께 붙여넣어 보세요!', 'success');
            return true;
        }
        window.showToast('복사하지 못했어요. 미리보기를 길게 눌러 직접 복사해 주세요.', 'error');
        return false;
    };
})();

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
