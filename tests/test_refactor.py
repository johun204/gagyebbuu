"""리팩토링(2단계)으로 바뀐 동작과, 그동안 테스트가 없던 라우트를 검사한다.

- 목록 페이지 상한(P0-3), 0원 등록 거부, 예산 잘못된 입력 보호(P2-5)
- 감지 내역 자동 분류 배치 조회가 건별 조회와 같은 결과를 내는지(P1-2)
- 시간대 도우미(clock)와 푸시 병렬 전송(P1-10)
- 자주 쓰이는데 테스트가 없던 라우트들(P2-7)
"""
from datetime import datetime, timedelta
from unittest import mock

from models import db, Category, Transaction, DetectedTx, PushSubscription
import clock
from blueprints import notifications as notif_mod
from blueprints import push as push_mod


def add_tx(client, **over):
    form = {'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': '점심',
            'date': '2026-09-15', 'time': '12:30', 'memo': '', 'ajax': '1'}
    form.update(over)
    return client.post('/transaction', data=form)


# ---------------------------------------------------------------- P0-3 페이지 상한
def test_transactions_page_is_clamped(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    for i in range(25):
        assert add_tx(c, title=f'내역{i}', date='2026-09-15').status_code == 200

    huge = c.get('/api/transactions?page=999999999999999999999')
    assert huge.status_code == 200
    assert huge.get_json()['transactions'] == []  # 500 이 아니라 빈 페이지
    assert c.get('/api/transactions?page=0').get_json()['transactions']  # 1페이지로
    assert c.get('/api/transactions?page=-3').get_json()['transactions']
    assert c.get('/api/transactions?page=abc').get_json()['transactions']
    assert len(c.get('/api/transactions?page=2').get_json()['transactions']) == 5


# ---------------------------------------------------------------- P2-5 입력 검증
def test_zero_amount_is_rejected(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, amount='0').status_code == 400
    assert add_tx(c, amount='0원').status_code == 400
    assert Transaction.query.count() == 0


def test_invalid_budget_input_does_not_wipe_saved_budget(make_ledger, client_for):
    ledger, (chulsoo, _), cats = make_ledger()
    ledger.monthly_budget = 500_000
    cats['외식'].budget = 200_000
    db.session.commit()
    c = client_for(chulsoo)

    assert c.post('/set_budget', data={'total_budget': '이만원', f'cat_budget_{cats["외식"].id}': 'abc'}).status_code in (200, 302)
    db.session.expire_all()
    assert db.session.get(type(ledger), ledger.id).monthly_budget == 500_000
    assert db.session.get(Category, cats['외식'].id).budget == 200_000

    # 정상 입력은 저장되고, 빈 칸은 0(삭제)으로 반영된다
    assert c.post('/set_budget', data={'total_budget': '1,200,000', f'cat_budget_{cats["외식"].id}': ''}).status_code in (200, 302)
    db.session.expire_all()
    assert db.session.get(type(ledger), ledger.id).monthly_budget == 1_200_000
    assert db.session.get(Category, cats['외식'].id).budget == 0


def test_future_month_budget_is_marked_as_future(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    c.post('/set_budget', data={'total_budget': '1000000'})
    now = clock.kst_now()
    y, m = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    data = c.get(f'/api/home_data?year={y}&month={m}').get_json()
    assert data['budget']['is_future'] is True
    assert data['budget']['per_day'] is None  # 미래 달에는 '하루에 쓸 수 있는 금액'이 없다
    this = c.get(f'/api/home_data?year={now.year}&month={now.month}').get_json()
    assert this['budget']['is_current'] is True


# ---------------------------------------------------------------- P1-2 배치 조회
def test_batch_category_suggestion_matches_per_item(make_ledger, client_for):
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    now = clock.kst_now()
    recent = (now - timedelta(days=5)).strftime('%Y-%m-%d')  # 자동 분류는 최근 90일 내역을 본다
    # 과거에 '점심' 을 외식으로, '커피' 를 카페로 썼다
    assert add_tx(c, title='점심', amount='12000', category_id=str(cats['외식'].id), date=recent).status_code == 200
    assert add_tx(c, title='커피', amount='4000', category_id=str(cats['카페'].id), date=recent).status_code == 200
    for i, (title, amount) in enumerate([('점심', 12000), ('커피', 4000), ('처음보는곳', 7000)]):
        db.session.add(DetectedTx(user_id=chulsoo.id, source_app='p', source_label='문자', raw_text=f'r{i}',
                                  tx_type='지출', amount=amount, title=title,
                                  datetime_val=now, created_at=now))
    db.session.commit()

    items = c.get('/api/detected').get_json()['items']
    got = {i['title']: i['category'] for i in items}
    assert got == {'점심': '외식', '커피': '카페', '처음보는곳': None}

    # 한 번에 등록하면 같은 분류로 들어간다
    ids = [i['id'] for i in items]
    assert c.post('/api/detected/register', json={'ids': ids}).get_json()['registered'] == 3
    by_title = {t.title: t.category_id for t in Transaction.query.filter(Transaction.title.in_(['점심', '커피', '처음보는곳']))}
    assert by_title['커피'] == cats['카페'].id
    assert by_title['처음보는곳'] == cats['미분류'].id


# ---------------------------------------------------------------- P1-10 푸시
def test_push_sends_in_parallel_with_short_timeout(make_ledger, client_for, monkeypatch):
    ledger, (chulsoo, younghee), _ = make_ledger()
    subs = [PushSubscription(user_id=younghee.id, endpoint=f'https://push.example.com/{i}', p256dh='k', auth='a')
            for i in range(4)]
    db.session.add_all(subs)
    db.session.commit()

    calls = []

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, timeout, ttl, headers):
        assert ttl > 0 and headers == {'Urgency': 'high'}  # 절전 중인 기기에도 전달되게
        calls.append((subscription_info['endpoint'], timeout))
        if endpoint_is_gone[0] and subscription_info['endpoint'].endswith('/3'):
            raise push_mod.WebPushException('gone', response=mock.Mock(status_code=410))

    endpoint_is_gone = [True]
    monkeypatch.setattr(push_mod, 'webpush', fake_webpush)
    monkeypatch.setattr(push_mod.config, 'VAPID_PRIVATE_KEY', 'fake-key')

    push_mod.notify_partner(ledger.id, chulsoo.id, '가계쀼', '영희님이 10,000원을 등록했어요')
    assert len(calls) == 4
    assert all(timeout == 2 for _, timeout in calls)  # 5초 → 2초
    assert db.session.get(PushSubscription, subs[3].id) is None  # 410 은 정리된다


def test_push_to_android_app_goes_through_fcm(make_ledger, client_for, monkeypatch):
    """앱(FCM) 구독 등록 → 발송 → 앱이 지워지면(UNREGISTERED) 구독 정리. 설정 오류 404 로는 지우지 않는다."""
    import json
    import fcm
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    ledger, (chulsoo, younghee), _ = make_ledger()
    c = client_for(younghee)
    for _ in range(2):  # 같은 기기가 다시 등록해도 하나
        assert c.post('/api/push/subscribe', json={'fcm_token': 'tok:1'}).status_code == 200
    assert PushSubscription.query.one().endpoint == 'fcm:tok:1'

    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    monkeypatch.setattr(push_mod.config, 'FCM_SERVICE_ACCOUNT',
                        json.dumps({'project_id': 'p1', 'client_email': 'a@b', 'private_key': pem}))
    monkeypatch.setattr(fcm, '_access', {'token': None, 'expires': 0})
    monkeypatch.setattr(push_mod, 'webpush', mock.Mock(side_effect=AssertionError('앱에는 웹 푸시로 보내지 않는다')))

    reply, sent = {'status': 200, 'text': ''}, []

    def fake_post(url, timeout, headers=None, json=None, data=None):
        if 'oauth2' in url:
            return mock.Mock(json=lambda: {'access_token': 'AT', 'expires_in': 3600})
        sent.append((url, headers['Authorization'], json['message']))
        return mock.Mock(ok=reply['status'] == 200, status_code=reply['status'], text=reply['text'])

    monkeypatch.setattr(fcm.requests, 'post', fake_post)

    push_mod.notify_partner(ledger.id, chulsoo.id, '가계쀼', '점심', url='/transactions?tx=1')
    url, auth, message = sent[0]
    assert url.endswith('/projects/p1/messages:send') and auth == 'Bearer AT'
    assert message['token'] == 'tok:1' and message['data'] == {'path': '/transactions?tx=1'}
    assert message['android']['priority'] == 'HIGH' and message['android']['ttl'] == '86400s'

    reply.update(status=404, text='project not found')
    push_mod.notify_partner(ledger.id, chulsoo.id, '가계쀼', '점심')
    assert PushSubscription.query.count() == 1
    reply.update(status=404, text='{"errorCode": "UNREGISTERED"}')
    push_mod.notify_partner(ledger.id, chulsoo.id, '가계쀼', '점심')
    assert PushSubscription.query.count() == 0


# ---------------------------------------------------------------- clock
def test_clock_helpers():
    now = clock.kst_now()
    assert now.tzinfo is None
    utc_now = datetime.now(clock.ZoneInfo('UTC')).replace(tzinfo=None)
    assert abs((now - (utc_now + timedelta(hours=9))).total_seconds()) < 5
    start, end = clock.month_range(2026, 12)
    assert (start, end) == (datetime(2026, 12, 1), datetime(2027, 1, 1))
    assert clock.to_kst(datetime(2026, 1, 1, 0, 0, tzinfo=clock.ZoneInfo('UTC'))) == datetime(2026, 1, 1, 9, 0)
    assert clock.from_timestamp_ms(0).year == 1970


# ---------------------------------------------------------------- P2-7 미테스트 라우트
def test_home_analysis_calendar_and_suggest_routes(make_ledger, client_for):
    _, (chulsoo, younghee), cats = make_ledger()
    c = client_for(chulsoo)
    # /api/title_suggest 는 '최근 90일' 내역만 본다. 날짜를 고정하면 90일이 지나는 순간 실패하므로 오늘로 넣는다.
    today = clock.kst_now().strftime('%Y-%m-%d')
    assert add_tx(c, title='점심', amount='12000', category_id=str(cats['외식'].id), date=today).status_code == 200
    url = c.c.get('/logout')  # 로그아웃 라우트도 죽지 않는다
    assert url.status_code in (200, 302)

    assert c.get('/api/home_data?year=2026&month=9').status_code == 200
    assert c.get('/api/analysis_data?year=2026&month=9').status_code == 200
    assert c.get('/api/calendar_data?year=2026&month=9').status_code == 200
    assert c.get('/api/title_suggest?amount=12000&tx_type=지출').get_json() == ['점심']
    sug = c.get('/api/category_suggest?title=점심&tx_type=지출&amount=12000').get_json()
    assert sug['matched_id'] == cats['외식'].id


def test_category_routes_edit_color_move(make_ledger, client_for):
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    assert c.post('/api/category/add', json={'name': '교통'}).status_code == 200
    assert c.post(f"/api/category/{cats['외식'].id}/edit", json={'name': '식비'}).status_code == 200
    assert db.session.get(Category, cats['외식'].id).name == '식비'
    assert c.post(f"/api/category/{cats['외식'].id}/set_color", json={'color': '#1baf7a'}).status_code == 200
    assert db.session.get(Category, cats['외식'].id).color == '#1baf7a'
    assert c.post(f"/api/category/{cats['외식'].id}/move", json={'dir': 'down'}).status_code == 200
    assert c.get('/api/categories').status_code == 200


def test_update_color_and_edit_delete_routes(make_ledger, client_for):
    ledger, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    assert c.post('/update_color', data={'color': '#eb6834', 'ajax': '1'}).status_code == 200
    db.session.expire_all()
    assert db.session.get(type(chulsoo), chulsoo.id).color == '#eb6834'

    assert add_tx(c, title='수정전').status_code == 200
    tx = Transaction.query.one()
    res = c.post(f'/transaction/{tx.id}/edit', data={'tx_type': '지출', 'amount': '30,000', 'transactor': '철수',
                                                     'title': '수정후', 'date': '2026-09-16', 'time': '09:00',
                                                     'category_id': str(cats['카페'].id), 'ajax': '1'})
    assert res.status_code == 200
    db.session.expire_all()
    assert (Transaction.query.one().title, Transaction.query.one().amount) == ('수정후', 30000)
    assert c.post(f'/transaction/{tx.id}/delete', data={'ajax': '1'}).status_code == 200
    assert Transaction.query.count() == 0


def test_push_subscription_routes(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert c.get('/api/push/vapid_public_key').status_code == 200
    sub = {'endpoint': 'https://push.example.com/abc', 'keys': {'p256dh': 'x' * 20, 'auth': 'y' * 10}}
    assert c.post('/api/push/subscribe', json=sub).status_code == 200
    assert c.post('/api/push/subscribe', json=sub).status_code == 200  # 같은 기기에서 두 번 구독해도 하나
    assert PushSubscription.query.count() == 1
    assert c.post('/api/push/unsubscribe', json={'endpoint': sub['endpoint']}).status_code == 200
    assert PushSubscription.query.count() == 0


def test_invite_page_is_public(app):
    """초대 링크는 로그인 없이 열려야 한다 (카카오 로그인 후 참여)."""
    from models import Ledger
    with app.app_context():
        ledger = Ledger(name='초대집')
        db.session.add(ledger)
        db.session.commit()
        hash_val = ledger.invite_hash
    client = app.test_client()
    res = client.get(f'/invite/{hash_val}')
    assert res.status_code == 200
    assert b'bootstrap' in res.data or b'\xea\xb0\x80\xea\xb3\x84\xec\x80\xbc' in res.data  # 한국어 인코딩


def test_detected_list_constant_queries(make_ledger, client_for, app):
    """감지 내역이 늘어도 요청당 SQL 수가 늘지 않는다 (건당 +2 → 고정)."""
    from sqlalchemy import event
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    now = clock.kst_now()
    counts = []
    for n in (5, 30):
        DetectedTx.query.delete()
        for i in range(n):
            db.session.add(DetectedTx(user_id=chulsoo.id, source_app='p', source_label='문자', raw_text=f'r{i}',
                                      tx_type='지출', amount=1000 + i, title=f'가게{i}',
                                      datetime_val=now, created_at=now))
        db.session.commit()
        queries = []
        listener = lambda conn, cursor, stmt, params, ctx, many: queries.append(stmt)
        event.listen(db.engine, 'before_cursor_execute', listener)
        try:
            assert c.get('/api/detected').status_code == 200
        finally:
            event.remove(db.engine, 'before_cursor_execute', listener)
        counts.append(len(queries))
    assert counts[0] == counts[1], counts


# ---------------------------------------------------------------- 화면 구조(템플릿)
PAGES = [('/home', 'home'), ('/analysis', 'analysis'), ('/calendar', 'calendar'),
         ('/transactions', 'transactions'), ('/settings', 'settings'), ('/mypage', 'mypage'),
         ('/notifications', 'notifications')]


def test_pages_render_without_inline_assets(make_ledger, client_for):
    """CSS/JS 를 static 으로 옮긴 뒤에도 모든 화면이 그려지고, 인라인 스타일/스크립트가 남지 않았는지."""
    import re
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    for url, page in PAGES:
        res = c.get(url)
        assert res.status_code == 200, url
        html = res.get_data(as_text=True)
        # CSS·JS 주소에는 캐시 무효화용 내용 해시(?v=)가 붙는다 (test_app 의 정적 자산 테스트 참고)
        assert re.search(r'<link rel="stylesheet" href="/static/css/app\.css\?v=[0-9a-f]{10}">', html), url
        assert f"window.GB_CFG = {{page: '{page}'" in html, url
        assert '<style>' not in html, url                      # 인라인 CSS 없음
        # 인라인 스크립트는 화면 값(GB_CFG)과 테마 부트스트랩 두 곳뿐
        inline = re.findall(r'<script>(.*?)</script>', html, re.S)
        assert all('GB_CONFIG' in s or 'GB_CFG' in s or 'gb_theme' in s for s in inline), (url, [s[:40] for s in inline])
        for asset in ('core.js', 'router.js', 'push.js', 'sheet.js'):
            assert f'/static/js/{asset}' in html, (url, asset)
        assert f'/static/js/pages/{page}.js' in html, url


def test_shared_ui_partials_and_assets_exist(app):
    """공용 partial/정적 파일이 실제로 서빙되고, 화면마다 복사돼 있던 코드가 한 곳에 있는지."""
    client = app.test_client()
    for path in ('/static/css/app.css', '/static/js/core.js', '/static/js/router.js', '/static/js/push.js',
                 '/static/js/sheet.js') + tuple(f'/static/js/pages/{p}.js' for _, p in PAGES):
        assert client.get(path).status_code == 200, path

    import os
    css = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static/css/app.css'), encoding='utf-8').read()
    assert '--color-canvas' in css            # 디자인 토큰
    core = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static/js/core.js'), encoding='utf-8').read()
    assert core.count('window.escapeHtml =') == 1   # escapeHtml 단일 정의
    assert core.count('window.txItemHtml =') == 1   # 내역 한 줄 렌더 단일 정의
    txsuggest = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static/txsuggest.js'), encoding='utf-8').read()
    assert 'function escapeHtml' not in txsuggest    # 공용 escapeHtml 을 쓴다


# ---------------------------------------------------------------- PWA 알림 켜기 실패 안내
import os
import re

SETTINGS_JS = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static/js/pages/settings.js')


def _settings_js():
    with open(SETTINGS_JS, encoding='utf-8') as f:
        return f.read()


def test_settings_push_failure_guides_pwa_reinstall(app):
    """PWA 알림 켜기가 실패하거나 권한이 막혔을 때 '앱을 지우고 다시 설치' 안내가 뜨는지 (settings.js).

    삼성 인터넷 PWA 에서 Notification.requestPermission() 이 응답 없이 멈추는 버그 때문에
    실패를 놓치면 토글만 켜진 채 알림이 오지 않는다. 그래서 (1) 켜기 실패(catch) 안내,
    (2) 권한 차단 안내, (3) 약 5초 타임아웃이 코드에 남아 있는지 검사한다.
    """
    # 서빙되는 파일과 저장소 파일이 같다(캐시 무효화용 ?v= 는 HTML 쪽에서 붙는다)
    assert app.test_client().get('/static/js/pages/settings.js').status_code == 200
    js = _settings_js()

    # 1) 안내 문구 3종 — 켜기 실패 / 권한 차단(PWA) / 일반 브라우저 탭
    assert '알림을 켤 수 없어요. 설치한 앱(PWA)을 지우고 다시 설치해 보세요.' in js
    assert '알림 권한이 막혀 있어요. 설치한 앱(PWA)을 지우고 다시 설치해 보세요.' in js
    assert '알림 권한이 거부되었어요. 브라우저 설정에서 허용하거나 앱을 다시 설치해 보세요.' in js

    # 2) 설치형 PWA(standalone)와 삼성 인터넷 판별
    assert '(display-mode: standalone)' in js
    assert 'navigator.standalone' in js
    assert 'SamsungBrowser' in js

    # 3) requestPermission 무한 대기를 끊는 타임아웃 (Promise.race, 약 5초)
    assert 'Promise.race' in js
    assert re.search(r"withTimeout\(Notification\.requestPermission\(\)", js)
    assert re.search(r"setTimeout\(\(\) => reject\(new Error\('timeout'\)\), ms\)", js)
    assert re.search(r"\? 4000 : 5000|5000", js)

    # 4) 재설치 안내는 '켜기' 시도 실패일 때만 — 끄기 실패는 기존 문구 그대로
    assert "if (turningOn) window.showToast(PWA_REINSTALL_TOAST, 'error')" in js
    assert '알림 설정을 바꾸지 못했어요.' in js

    # 5) 권한이 막힌 경우는 standalone/denied 로 갈라 안내한다
    assert "notificationPermission() === 'denied'" in js
    assert "window.showToast(PWA_BLOCKED_TOAST, 'error')" in js
    assert "window.showToast(BROWSER_DENIED_TOAST, 'error')" in js


def test_settings_toasts_are_error_type():
    """안내 토스트는 error 색으로 떠야 눈에 띈다 (재설치 안내 3종 모두 'error')."""
    js = _settings_js()
    for const, text in (('PWA_REINSTALL_TOAST', 'PWA_REINSTALL_TOAST'),
                        ('PWA_BLOCKED_TOAST', 'PWA_BLOCKED_TOAST'),
                        ('BROWSER_DENIED_TOAST', 'BROWSER_DENIED_TOAST')):
        assert f"const {const} = '" in js, const
        assert f"window.showToast({text}, 'error')" in js, text
