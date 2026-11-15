const CACHE_NAME = 'gagye-bbu-cache-v10';
const STATIC_URLS = [
    '/',
    '/home',
    '/calendar',
    '/transactions',
    '/analysis',
    '/settings',
    '/static/manifest.json',
    '/static/icon-32.png',
    '/static/icon-180.png',
    '/static/icon-192.png',
    '/static/icon-512.png',
    '/static/txsuggest.js',
    '/static/vendor/chart-4.5.1.umd.min.js',
    'https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css'
];

self.addEventListener('install', event => {
    event.waitUntil(
        caches.open(CACHE_NAME).then(cache => cache.addAll(STATIC_URLS))
    );
    self.skipWaiting();
});

self.addEventListener('activate', event => {
    event.waitUntil(
        caches.keys().then(keys => Promise.all(
            keys.map(key => {
                if (key !== CACHE_NAME) return caches.delete(key);
            })
        ))
    );
    self.clients.claim();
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

self.addEventListener('fetch', event => {
    if (event.request.method !== 'GET') return;

    // API 통신은 캐시하지 않고 항상 네트워크 요청
    if (event.request.url.includes('/api/')) {
        return;
    }

    // 로그인/OAuth 콜백/로그아웃은 캐시하면 안 된다. 캐시된 /login 이 오래된 state 를
    // 담고 있으면 카카오 콜백에서 인증키가 계속 어긋나 로그인 루프에 빠진다.
    const path = new URL(event.request.url).pathname;
    if (path === '/login' || path === '/logout' || path.startsWith('/oauth/')) {
        return;
    }
    // 내보내기 CSV 는 개인 데이터 파일이라 캐시하지 않는다.
    if (path === '/export') {
        return;
    }

    // 정상 응답(2xx)만 캐시한다. 서버 오류 페이지가 캐시돼 오프라인/재실행 때 계속 보이는 문제 방지.
    // (CDN 스크립트처럼 상태를 알 수 없는 opaque 응답은 기존처럼 캐시해 오프라인에서도 쓰이게 둔다)
    const cacheable = response => response && (response.ok || response.type === 'opaque');

    if (event.request.mode === 'navigate') {
        // 최상위 페이지 진입(PWA 아이콘 실행, 새로고침)은 브라우저가 인증 헤더를 붙일 수 없어서
        // 서버가 항상 로그인 여부와 무관한 로딩 셸(bootstrap.html)을 내려준다. 이 셸은 사용자
        // 데이터가 없는 고정 UI라 캐시가 있으면 즉시 그려주고, 최신본은 백그라운드로 갱신해
        // 다음 실행 때 반영한다 (매번 서버 응답을 기다리느라 흰 화면이 오래 뜨는 문제 방지).
        event.respondWith(
            caches.match(event.request).then(cached => {
                const network = fetch(event.request).then(response => {
                    if (cacheable(response)) {
                        const resClone = response.clone();
                        caches.open(CACHE_NAME).then(cache => cache.put(event.request, resClone));
                    }
                    return response;
                }).catch(() => cached || caches.match('/'));
                return cached || network;
            })
        );
        return;
    }

    event.respondWith(
        fetch(event.request)
            .then(response => {
                if (cacheable(response)) {
                    let resClone = response.clone();
                    caches.open(CACHE_NAME).then(cache => cache.put(event.request, resClone));
                }
                return response;
            })
            .catch(() => {
                // 오프라인 상태 시 캐시된 화면 및 스켈레톤을 렌더링하도록 맵핑.
                // 화면이 '오프라인(예전 내용)'임을 알 수 있도록 같은 출처 응답에는 X-GB-Offline 헤더를 붙인다.
                return caches.match(event.request).then(res => {
                    if (res && res.type !== 'opaque') {
                        const headers = new Headers(res.headers);
                        headers.set('X-GB-Offline', '1');
                        return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
                    }
                    if (res) return res;
                    if (event.request.mode === 'navigate') {
                        return caches.match('/');
                    }
                });
            })
    );
});