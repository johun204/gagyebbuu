/* settings.js — 설정(예산·알림·테마)
   화면 값은 base.html/템플릿이 window.GB_CFG 로 넘기고, router 가 GB.mountPage() 로 이 파일의 mount 를 부른다. */
window.GB.registerPage('settings', function (cfg) {

    if (window.gbApp) {
        document.getElementById('android-detect-row').style.display = '';
        document.getElementById('android-version-row').style.display = '';
        document.getElementById('android-version').textContent = window.gbApp.version;
        const info = window.getAppUpdateInfo && window.getAppUpdateInfo();
        if (info) document.getElementById('android-version-caption').textContent = info.newer ? `새 버전 ${info.version}이 있어요 · 눌러서 업데이트` : '최신 버전이에요';
    }

    let theme = 'system';
    try { theme = localStorage.getItem('gb_theme') || 'system'; } catch (e) {}
    document.querySelectorAll('[data-theme-opt]').forEach(b => b.classList.toggle('active', b.dataset.themeOpt === theme));

    const parse = v => parseInt((v || '').replace(/,/g, ''), 10) || 0;
    window.updateBudgetSum = function() {
        const total = parse(document.getElementById('total_budget').value);
        let sum = 0; document.querySelectorAll('.cat-budget').forEach(i => sum += parse(i.value));
        const el = document.getElementById('budget-sum');
        if (!el) return;
        el.innerHTML = sum ? `분류별 예산 합계 <b>${window.won(sum)}</b>${total ? (sum > total ? ' · <span class="expense-text">전체 예산보다 많아요</span>' : ` · 전체 예산의 ${Math.round(sum / total * 100)}%`) : ''}` : '';
    };
    window.updateBudgetSum();

    window.validateAndConfirmBudget = function() {
        const total = parse(document.getElementById('total_budget').value);
        let catSum = 0; document.querySelectorAll('.cat-budget').forEach(i => catSum += parse(i.value));
        if (total > 0 && catSum > total) {
            window.showToast('분류별 예산 합계가 전체 예산보다 많아요.', 'error');
            return false;
        }
        return true;
    };

    const params = new URLSearchParams(location.search);
    if (params.get('saved') === 'budget') {
        window.showToast('예산을 저장했어요.', 'success');
        window.history.replaceState(window.history.state, '', '/settings');
    }
    if (location.hash === '#budget') setTimeout(() => document.getElementById('budget').scrollIntoView({behavior: 'smooth', block: 'start'}), 100);

    const urlBase64ToUint8Array = (base64String) => {
        const padding = '='.repeat((4 - base64String.length % 4) % 4);
        const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
        const rawData = atob(base64);
        return Uint8Array.from([...rawData].map(c => c.charCodeAt(0)));
    };
    const getPushSubscription = async () => {
        if (!('serviceWorker' in navigator) || !('PushManager' in window)) return null;
        const reg = await navigator.serviceWorker.ready;
        return reg.pushManager.getSubscription();
    };
    // 설치한 PWA(홈 화면에 추가한 앱)인지: 안드로이드는 display-mode 미디어쿼리, 아이폰 Safari 는 navigator.standalone.
    const isStandalonePWA = () => !!(window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true;
    // 삼성 인터넷 PWA 에서는 Notification.requestPermission() 이 응답 없이 멈추는 버그가 있다.
    const isSamsungBrowser = () => /SamsungBrowser/i.test(navigator.userAgent || '');
    // 권한 요청이 영영 끝나지 않는 경우를 실패로 처리하기 위한 타임아웃 (Promise.race).
    const withTimeout = (promise, ms) => {
        let timer;
        return Promise.race([
            promise,
            new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), ms); }),
        ]).finally(() => clearTimeout(timer));
    };
    const notificationPermission = () => ('Notification' in window ? Notification.permission : 'denied');
    const PWA_REINSTALL_TOAST = '알림을 켤 수 없어요. 설치한 앱(PWA)을 지우고 다시 설치해 보세요.';   // 켜기 시도 자체가 실패(PWA 버그·subscribe 오류)
    const PWA_BLOCKED_TOAST = '알림 권한이 막혀 있어요. 설치한 앱(PWA)을 지우고 다시 설치해 보세요.'; // 권한이 막혀 있을 때
    const BROWSER_DENIED_TOAST = '알림 권한이 거부되었어요. 브라우저 설정에서 허용하거나 앱을 다시 설치해 보세요.';
    // 안드로이드 앱 v1.0~1.1(WebView)에는 웹 푸시(PushManager)가 없어서 v1.1은 앱이 직접 새 알림을 확인해 띄운다.
    // v1.2+(크롬 TWA)는 크롬 그대로라 아래의 일반 웹 푸시를 쓴다.
    const bridge = window.gbApp && window.gbApp.kind === 'webview' ? window.GagyebbuuAndroid : null;
    const appPush = !!(bridge && typeof bridge.setPushEnabled === 'function');
    const setCaption = t => { const c = document.getElementById('push-caption'); if (c) c.textContent = t; };
    const refreshPushToggle = async () => {
        const input = document.getElementById('push-toggle-input');
        if (!input) return;
        if (appPush) {
            input.disabled = false;
            input.checked = bridge.getPushEnabled();
            setCaption('상대방이 내역을 등록·수정·삭제하면 알려드려요 (앱이 약 15분마다 확인 · 최신 버전은 바로 알림)');
            return;
        }
        if (bridge) {
            input.disabled = true;
            setCaption('앱을 최신 버전으로 업데이트하면 켤 수 있어요');
            return;
        }
        if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
            input.disabled = true;
            setCaption(/iPhone|iPad/i.test(navigator.userAgent)
                ? '아이폰은 Safari에서 홈 화면에 추가한 앱에서만 켤 수 있어요'
                : '이 브라우저는 푸시 알림을 지원하지 않아요');
            return;
        }
        const sub = await getPushSubscription();
        input.checked = !!sub;
    };

    window.togglePushSubscription = async function() {
        const input = document.getElementById('push-toggle-input');
        if (appPush) {
            const r = bridge.setPushEnabled(input.checked);
            if (r === 'need_permission') window.showToast('알림 권한을 허용하면 알림이 와요.', 'error');
            else window.showToast(input.checked ? '푸시 알림을 켰어요.' : '푸시 알림을 껐어요.', input.checked ? 'success' : undefined);
            return;
        }
        const turningOn = input.checked;   // 실패했을 때 '켜기'인지 '끄기'인지에 따라 안내가 달라진다
        try {
            if (!turningOn) {
                const existing = await getPushSubscription();
                if (existing) {
                    await fetch('/api/push/unsubscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ endpoint: existing.endpoint }) });
                    await existing.unsubscribe();
                    window.showToast('푸시 알림을 껐어요.');
                }
                return;
            }
            const standalone = isStandalonePWA();
            // 이미 'denied' 면 다시 물어도 곧바로 거부되거나 아무 창도 뜨지 않는다.
            // 설치형 PWA(특히 삼성 인터넷)는 권한이 기기에 묶여 있어 브라우저 설정으로는 안 풀리고,
            // 앱을 지우고 다시 설치해야 권한을 새로 물어볼 수 있는 경우가 많다.
            const alreadyDenied = notificationPermission() === 'denied';
            let permission = 'denied';
            if (!alreadyDenied) {
                // 삼성 인터넷 PWA 는 requestPermission 이 응답 없이 멈출 수 있어 약 5초에서 끊는다.
                const timeoutMs = (isSamsungBrowser() && standalone) ? 4000 : 5000;
                permission = await withTimeout(Notification.requestPermission(), timeoutMs);
            }
            if (permission !== 'granted') {
                input.checked = false;
                if (standalone || alreadyDenied) {   // 설치형 PWA 이거나, 물어보기 전부터 막혀 있던 경우
                    window.showToast(PWA_BLOCKED_TOAST, 'error');
                } else {
                    window.showToast(BROWSER_DENIED_TOAST, 'error');
                }
                return;
            }
            const keyRes = await fetch('/api/push/vapid_public_key');
            const { key } = await keyRes.json();
            if (!key) { window.showToast('푸시 알림이 아직 서버에 설정되지 않았어요.', 'error'); input.checked = false; return; }
            const reg = await navigator.serviceWorker.ready;
            const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(key) });
            await fetch('/api/push/subscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(sub.toJSON()) });
            window.showToast('푸시 알림을 켰어요.', 'success');
        } catch (e) {
            input.checked = !turningOn;
            if (turningOn) window.showToast(PWA_REINSTALL_TOAST, 'error');   // 켜기 실패: PWA 재설치 안내
            else window.showToast('알림 설정을 바꾸지 못했어요.', 'error');
        }
    };
    refreshPushToggle();
});
