/* push.js — 앱 셸: 서비스워커 등록, 오프라인 표시, 안드로이드 앱 업데이트 안내 */
(function () {
        if ('serviceWorker' in navigator) {
            window.addEventListener('load', () => {
                navigator.serviceWorker.register('/sw.js').catch(err => console.log('SW registration failed:', err));
            });
        }

        window.setOffline(navigator.onLine === false);
        window.addEventListener('offline', () => window.setOffline(true));
        window.addEventListener('online', () => window.setOffline(false));
        // 다시 연결되면 지금 화면을 최신 데이터로 새로 그린다
        window.onBackOnline = function() {
            window.showToast('다시 연결됐어요. 최신 내용으로 새로고침할게요.', 'success');
            if (!document.querySelector('.sheet.active, dialog[open]')) navigate(window.location.pathname + window.location.search, false);
        };

        // 각 화면 상단 바 오른쪽에 알림(종) 버튼을 붙인다. 배지 = 안 읽은 알림 + 대기 중인 감지 내역
        const APP_RELEASES = 'https://api.github.com/repos/johun204/gagyebbuu/releases?per_page=20';
        const verNum = v => (v || '').split('.').map(n => parseInt(n, 10) || 0);
        const isNewer = (a, b) => { const x = verNum(a), y = verNum(b); for (let i = 0; i < 3; i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; };
        window.getAppUpdateInfo = function() {
            const app = window.gbApp;
            if (!app) return null;
            let latest = null;
            try { latest = JSON.parse(localStorage.getItem('gb_app_latest') || 'null'); } catch (e) {}
            if (!latest) return null;
            return Object.assign({}, latest, { current: app.version, newer: isNewer(latest.version, app.version) });
        };
        window.checkAppUpdate = async function(force) {
            if (!window.gbApp) return;
            let latest = null;
            try { latest = JSON.parse(localStorage.getItem('gb_app_latest') || 'null'); } catch (e) {}
            if (force || !latest || Date.now() - latest.checkedAt > 6 * 3600 * 1000) {
                try {
                    const res = await window.rawFetch(APP_RELEASES, { headers: { 'Accept': 'application/vnd.github+json' } });
                    if (!res.ok) throw new Error();
                    const rel = (await res.json()).find(r => !r.draft && !r.prerelease && /^android-v\d+\.\d+\.\d+$/.test(r.tag_name));
                    if (rel) {
                        const apk = (rel.assets || []).find(a => a.name.endsWith('.apk'));
                        latest = { version: rel.tag_name.replace('android-v', ''), url: apk ? apk.browser_download_url : rel.html_url,
                                   page: rel.html_url, checkedAt: Date.now() };
                        localStorage.setItem('gb_app_latest', JSON.stringify(latest));
                    }
                } catch (e) { if (force) window.showToast('새 버전을 확인하지 못했어요.', 'error'); }
            }
            const info = window.getAppUpdateInfo();
            if (!info) return;
            if (!info.newer) { if (force) window.showToast(`최신 버전(${info.current})을 쓰고 있어요.`, 'success'); return; }
            // '나중에'를 누른 버전은 3일 동안 다시 묻지 않는다 (직접 확인하면 항상 보여줌)
            let dismissed = null;
            try { dismissed = JSON.parse(localStorage.getItem('gb_app_update_dismissed') || 'null'); } catch (e) {}
            if (!force && dismissed && dismissed.version === info.version && Date.now() - dismissed.at < 3 * 86400 * 1000) return;
            window.showAppUpdateDialog(info);
        };
        const UPDATE_ICON = (window.ICONS && window.ICONS.download) || '';
        window.showAppUpdateDialog = function(info) {
            let dlg = document.getElementById('app-update-dialog');
            if (!dlg) {
                dlg = document.createElement('dialog');
                dlg.id = 'app-update-dialog';
                document.body.appendChild(dlg);
            }
            const esc = window.escapeHtml;
            dlg.innerHTML = `<div style="text-align: center; padding: 4px 0;">
                <div style="color: var(--brand); display: flex; justify-content: center; margin-bottom: 10px;">${UPDATE_ICON}</div>
                <h3 style="margin-bottom: 6px;">새 버전 ${esc(info.version)}이 나왔어요</h3>
                <p style="font-size: 14px; color: var(--text-2); margin-bottom: 18px; line-height: 1.5;">지금 버전은 ${esc(info.current)}이에요.<br>설치 파일을 받아 설치하면 그대로 업데이트돼요.</p>
                <a class="btn no-spa" href="${esc(info.url)}" target="_blank" rel="noopener" style="margin-bottom: 8px;" onclick="document.getElementById('app-update-dialog').close()">업데이트 받기</a>
                <a class="btn secondary no-spa" href="${esc(info.page)}" target="_blank" rel="noopener" style="margin-bottom: 8px;">바뀐 내용 보기</a>
                <button type="button" class="btn secondary" id="app-update-later">나중에</button>
            </div>`;
            dlg.querySelector('#app-update-later').onclick = () => {
                localStorage.setItem('gb_app_update_dismissed', JSON.stringify({ version: info.version, at: Date.now() }));
                dlg.close();
            };
            if (!dlg.open) dlg.showModal();
        };
        if (window.gbApp) setTimeout(() => window.checkAppUpdate(false), 1500);

        // 크롬 TWA 앱을 처음 열면 알림 자동 감지 설정을 한 번 권한다 (앱 설정을 여는 건 사용자가 눌러야 가능)
        if (window.gbApp && window.gbApp.kind === 'twa' && localStorage.getItem('jwt_token') && !localStorage.getItem('gb_app_intro_shown')
                && document.getElementById('gb-badge')) {
            localStorage.setItem('gb_app_intro_shown', '1');
            setTimeout(() => {
                const dlg = document.createElement('dialog');
                dlg.innerHTML = `<h3 style="margin-bottom: 8px;">문자·카드 알림으로 자동 기록</h3>
                    <p style="font-size: 14px; color: var(--text-2); margin-bottom: 18px; line-height: 1.5;">문자나 카드앱 알림에서 지출·입금을 찾아 바로 등록할 수 있게 도와드려요. 어떤 앱의 알림을 읽을지 지금 고를까요?<br><small>나중에 설정 &gt; 알림 자동 감지에서도 할 수 있어요.</small></p>
                    <button type="button" class="btn" style="margin-bottom: 8px;" id="gb-intro-go">설정하기</button>
                    <button type="button" class="btn secondary" id="gb-intro-later">나중에</button>`;
                document.body.appendChild(dlg);
                dlg.querySelector('#gb-intro-go').onclick = () => { dlg.close(); window.gbApp.openSettings(); };
                dlg.querySelector('#gb-intro-later').onclick = () => dlg.close();
                dlg.showModal();
            }, 2500);
        }


})();
