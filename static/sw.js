/* 서비스워커: 오프라인에서도 마지막 화면을 열 수 있게 하고, 정적 파일을 빠르게 준다.
   - 설치 시 미리 받는 목록은 하나씩 따로 받아, 하나가 실패해도(오프라인·CDN 차단) 설치는 계속된다.
   - 외부 CDN 은 미리 받지 않는다 (오프라인이면 어차피 실패하고, 실패하면 예전엔 설치가 통째로 취소됐다).
   - 로그인 토큰이 필요한 HTML 과 API 응답은 캐시에 남기지 않는다 (공용 기기에서 로그아웃해도 남지 않게).
   - CSS·JS 는 네트워크 우선이다. 화면 구조(HTML)와 함께 바뀌는 파일이라, 옛 캐시를 먼저 주면
     새 HTML 에 없는 스타일·옛 스크립트가 실행돼 화면이 깨진다 (프롬프트 미리보기 CSS 누락·복사 버튼 무반응).
     이미지·아이콘·vendor 라이브러리는 내용이 잘 안 바뀌므로 캐시 우선(뒤에서 갱신)을 유지한다. */
const CACHE_NAME = 'gagye-bbu-cache-v14';

// 온라인일 때 항상 최신본을 받아 쓰는 파일들 (CSS·JS)
const NETWORK_FIRST_PREFIXES = ['/static/css/', '/static/js/'];
const NETWORK_FIRST_FILES = ['/static/txsuggest.js'];

function isNetworkFirstAsset(path) {
    return NETWORK_FIRST_FILES.indexOf(path) !== -1 ||
        NETWORK_FIRST_PREFIXES.some(prefix => path.indexOf(prefix) === 0);
}

// 설치 시 미리 받아 두는 정적 파일 (앱 셸).
// base.html 은 ?v=내용해시 를 붙여 부르지만, 캐시에는 경로만으로 저장해 두어 버전이 바뀌어도 같은 파일로 찾는다.
const PRECACHE = [
    '/static/css/app.css',
    '/static/txsuggest.js',
    '/static/vendor/chart-4.5.1.umd.min.js',
    '/static/js/core.js',
    '/static/js/router.js',
    '/static/js/push.js',
    '/static/js/sheet.js',
    '/static/js/pages/home.js',
    '/static/js/pages/analysis.js',
    '/static/js/pages/calendar.js',
    '/static/js/pages/transactions.js',
    '/static/js/pages/notifications.js',
    '/static/js/pages/settings.js',
    '/static/js/pages/mypage.js',
    '/static/js/pages/misc.js',
    '/static/manifest.json',
    '/static/icon-32.png',
    '/static/icon-180.png',
    '/static/icon-192.png',
    '/static/icon-512.png',
    '/static/badge-96.png',
];

// 로그인 정보가 없고 사용자 데이터도 없는 로딩 셸. 오프라인 첫 진입 때 이 화면을 보여준다.
const OFFLINE_SHELL = '/';

self.addEventListener('install', event => {
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE_NAME);
        // 한 파일이 실패해도 나머지는 캐시한다 (예전에는 cache.addAll 이라 하나만 실패해도 설치 전체가 취소됐다)
        await Promise.allSettled(PRECACHE.map(async url => {
            const res = await fetch(url, { cache: 'reload' });
            if (res.ok) await cache.put(url, res);
        }));
        await self.skipWaiting();
    })());
});

self.addEventListener('activate', event => {
    event.waitUntil((async () => {
        const keys = await caches.keys();
        await Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key)));
        await self.clients.claim();
    })());
});

self.addEventListener('push', event => {
    let data = { title: '가계쀼', body: '' };
    try { data = event.data.json(); } catch (e) {
        if (event.data) data.body = event.data.text();
    }
    event.waitUntil(
        self.registration.showNotification(data.title || '가계쀼', {
            body: data.body || '',
            icon: '/static/icon-192.png',
            // 상태 표시줄 아이콘. 안드로이드는 투명도만 쓰므로 배경이 투명한 흰색 그림이어야 한다 (앱 아이콘을 주면 흰 네모로 보인다)
            badge: '/static/badge-96.png',
            data: { url: data.url || '/home' }
        })
    );
});

self.addEventListener('notificationclick', event => {
    event.notification.close();
    const url = (event.notification.data && event.notification.data.url) || '/home';
    event.waitUntil(
        clients.matchAll({ type: 'window', includeUncontrolled: true }).then(clientList => {
            for (const client of clientList) {
                if ('focus' in client) return client.focus();
            }
            if (clients.openWindow) return clients.openWindow(url);
        })
    );
});

/** 캐시에 넣어도 되는 응답인지: 정상 응답이고, 로그인 정보가 필요한 내용이 아닌 것 */
function cacheable(request, response) {
    if (!response || !response.ok) return false;
    if (request.headers.get('Authorization')) return false;      // 로그인한 사용자의 응답
    const type = response.headers.get('Content-Type') || '';
    if (type.includes('text/html')) return false;                // 화면 HTML 은 개인 데이터가 섞인다
    return true;
}

self.addEventListener('fetch', event => {
    const request = event.request;
    if (request.method !== 'GET') return;

    let url;
    try { url = new URL(request.url); } catch (e) { return; }
    if (url.origin !== self.location.origin) return;             // 외부 CDN 은 브라우저에 맡긴다

    const path = url.pathname;
    // API·로그인·OAuth·CSV 내보내기는 캐시하지 않고 항상 네트워크로
    if (path.startsWith('/api/') || path === '/login' || path === '/logout' ||
        path.startsWith('/oauth/') || path === '/export') return;

    // ?v=내용해시 가 붙어 와도 캐시에는 경로만으로 저장한다:
    //  - 배포로 해시가 바뀌어도 같은 파일로 찾을 수 있고(오프라인 폴백),
    //  - 버전마다 같은 파일이 여러 벌 캐시에 쌓이지 않는다.
    const cacheKey = url.origin + path;

    if (path.startsWith('/static/')) {
        // CSS·JS: 네트워크 우선 (온라인이면 늘 최신본을 받아 캐시에 저장하고, 실패했을 때만 캐시로)
        if (isNetworkFirstAsset(path)) {
            event.respondWith((async () => {
                const cache = await caches.open(CACHE_NAME);
                try {
                    const res = await fetch(request);
                    // 응답을 돌려준 뒤 워커가 종료돼도 캐시가 남도록 저장까지 기다린다
                    if (cacheable(request, res)) { try { await cache.put(cacheKey, res.clone()); } catch (e) {} }
                    return res;
                } catch (e) {
                    // 오프라인·네트워크 오류: 캐시에 있는 같은 파일을 준다
                    const cached = await cache.match(cacheKey) || await cache.match(request, { ignoreSearch: true });
                    return cached || new Response('', { status: 504 });
                }
            })());
            return;
        }

        // 이미지·아이콘·vendor 라이브러리: 캐시 먼저, 뒤에서 최신본으로 갱신
        event.respondWith((async () => {
            const cache = await caches.open(CACHE_NAME);
            const cached = await cache.match(cacheKey) || await cache.match(request, { ignoreSearch: true });
            const network = fetch(request).then(res => {
                if (cacheable(request, res)) cache.put(cacheKey, res.clone());
                return res;
            }).catch(() => null);
            return cached || (await network) || new Response('', { status: 504 });
        })());
        return;
    }

    if (request.mode === 'navigate') {
        // 최상위 진입(PWA 아이콘 실행, 새로고침)은 서버가 늘 같은 로딩 셸(bootstrap.html)을 준다.
        // 이 셸에는 사용자 데이터가 없으므로 캐시해 두고, 있으면 즉시 보여준 뒤 최신본을 받아 둔다.
        event.respondWith((async () => {
            const cache = await caches.open(CACHE_NAME);
            const cached = await cache.match(OFFLINE_SHELL);
            const network = fetch(request).then(res => {
                if (res.ok) cache.put(OFFLINE_SHELL, res.clone());
                return res;
            }).catch(() => cached);
            return cached || (await network) || new Response('', { status: 504 });
        })());
        return;
    }

    // 그 밖의 같은 출처 GET(로그인 후 화면 HTML 등)은 캐시하지 않는다
});
