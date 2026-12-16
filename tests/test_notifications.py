from datetime import datetime, timedelta

from models import db, Transaction, PushLog, DetectedTx

CARD = '[Web발신]\n신한카드(1234)승인 홍*동 12,000원(일시불)11/06 12:30 스타벅스 누적1,234,567원'


def detect(c, text=CARD, title='신한카드', **over):
    body = {'package': 'com.android.mms', 'app_label': '메시지', 'title': title, 'text': text,
            'posted_at': int(datetime.now().timestamp() * 1000)}
    body.update(over)
    return c.post('/api/detected', json=body)


def test_detect_stores_and_logs_notification(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    res = detect(c)
    data = res.get_json()
    assert res.status_code == 200 and data['id']
    assert '12,000원 지출' in data['notify']['title']
    assert data['notify']['url'] == f"/notifications?detected={data['id']}"
    d = db.session.get(DetectedTx, data['id'])
    assert (d.amount, d.title, d.tx_type, d.user_id) == (12000, '스타벅스', '지출', chulsoo.id)
    # 감지 알림은 본인 알림 목록에만 남는다
    assert PushLog.query.filter_by(user_id=chulsoo.id).count() == 1
    assert PushLog.query.filter_by(user_id=younghee.id).count() == 0
    # 상대방은 내 감지 내역을 볼 수 없다
    assert client_for(younghee).get('/api/detected').get_json()['items'] == []


def test_non_transaction_ignored_and_duplicates_merged(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert detect(c, text='오늘 저녁 뭐 먹지', title='카톡').get_json()['ignored'] is True
    sms = datetime.now().strftime('[Web발신]\n신한카드(1234)승인 홍*동 12,000원(일시불)%m/%d %H:%M 스타벅스')
    first = detect(c, text=sms).get_json()['id']
    assert detect(c, text=sms).get_json() == {'success': True, 'duplicate': True, 'id': first}
    # 같은 결제를 카드앱이 다른 문구로 다시 알려도 하나로 본다
    assert detect(c, title='신한 SOL페이', text='12,000원 결제 | 스타벅스').get_json()['duplicate'] is True
    assert DetectedTx.query.count() == 1


def test_same_amount_at_different_times_kept_separately(make_ledger, client_for):
    # 오프라인 동안 쌓인 알림이 한꺼번에 올라와도 거래 시각이 다르면 따로 남는다
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    day = (datetime.now() - timedelta(days=1)).strftime('%m/%d')
    a = detect(c, text=f'[Web발신]\n신한카드승인 홍*동 1,500원 {day} 08:10 티머니').get_json()
    b = detect(c, text=f'[Web발신]\n신한카드승인 홍*동 1,500원 {day} 18:40 티머니').get_json()
    assert 'duplicate' not in a and 'duplicate' not in b and a['id'] != b['id']


def test_register_from_sheet_consumes_detection(make_ledger, client_for):
    _, (chulsoo, younghee), cats = make_ledger()
    c = client_for(chulsoo)
    did = detect(c).get_json()['id']
    res = c.post('/transaction', data={'tx_type': '지출', 'amount': '12,000', 'transactor': '철수', 'title': '스타벅스 강남',
                                       'date': '2026-11-06', 'time': '12:30', 'category_id': str(cats['카페'].id),
                                       'detected_id': str(did), 'ajax': '1'})
    assert res.status_code == 200
    assert DetectedTx.query.count() == 0
    assert Transaction.query.one().title == '스타벅스 강남'
    # 상대방이 남의 감지 내역 id 를 보내도 지워지지 않는다
    did2 = detect(c, text=CARD.replace('12,000', '9,000')).get_json()['id']
    client_for(younghee).post('/transaction', data={'tx_type': '지출', 'amount': '1', 'date': '2026-11-06',
                                                   'slot': '점심', 'detected_id': str(did2), 'ajax': '1'})
    assert db.session.get(DetectedTx, did2) is not None


def test_bulk_register_uses_suggested_category(make_ledger, client_for):
    _, (chulsoo, younghee), cats = make_ledger()
    c = client_for(chulsoo)
    # 과거에 스타벅스를 카페로 기록한 적이 있으면 그 분류로
    db.session.add(Transaction(ledger_id=cats['카페'].ledger_id, user_id=chulsoo.id, transactor='철수', tx_type='지출',
                               title='스타벅스', amount=5000, category_id=cats['카페'].id,
                               datetime_val=datetime.now() - timedelta(days=3)))
    db.session.commit()
    a = detect(c).get_json()['id']
    b = detect(c, text='[KB]11/06 09:00\n123456**789\n홍길동\n입금\n50,000\n잔액1,000,000', title='KB').get_json()['id']
    items = {i['id']: i for i in c.get('/api/detected').get_json()['items']}
    assert items[a]['category'] == '카페' and items[b]['tx_type'] == '수입'

    res = c.post('/api/detected/register', json={'ids': [a, b]})
    assert res.get_json() == {'success': True, 'registered': 2}
    assert DetectedTx.query.count() == 0
    txs = {t.title: t for t in Transaction.query.all()}
    assert txs['스타벅스'].category_id == cats['카페'].id and txs['스타벅스'].transactor_user_id == chulsoo.id
    assert txs['홍길동'].tx_type == '수입' and txs['홍길동'].amount == 50000
    # 상대방에게 알림 기록 — 건수와 함께 무엇을 등록했는지도 알린다
    log = PushLog.query.filter_by(user_id=younghee.id).one()
    assert '2건을 등록했어요' in log.body and '스타벅스' in log.body and '홍길동' in log.body
    assert log.url.startswith('/transactions?year=') and 'tx=' in log.url
    assert c.post('/api/detected/register', json={'ids': [a]}).status_code == 404


def test_delete_and_expiry(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    did = detect(c).get_json()['id']
    client_for(younghee).post(f'/api/detected/{did}/delete')
    assert db.session.get(DetectedTx, did) is not None
    c.post(f'/api/detected/{did}/delete')
    assert db.session.get(DetectedTx, did) is None

    old = detect(c).get_json()['id']
    db.session.get(DetectedTx, old).created_at = datetime.now() - timedelta(days=8)
    db.session.add(PushLog(user_id=chulsoo.id, title='옛날', created_at=datetime.now() - timedelta(days=31)))
    db.session.commit()
    assert c.get('/api/detected').get_json()['items'] == []
    assert c.get('/notifications').status_code == 200  # 열면서 오래된 것 정리
    assert DetectedTx.query.count() == 0
    assert PushLog.query.filter_by(title='옛날').count() == 0


def test_partner_actions_logged_and_read_all(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    c.post('/transaction', data={'tx_type': '지출', 'amount': '3,000', 'title': '커피', 'date': '2026-11-06',
                                 'slot': '점심', 'ajax': '1'})
    log = PushLog.query.filter_by(user_id=younghee.id).one()
    assert '커피' in log.body and not log.is_read
    y = client_for(younghee)
    page = y.get('/home').get_data(as_text=True)
    assert 'data-unread="1"' in page
    html = y.get('/notifications').get_data(as_text=True)
    assert '커피'.encode('unicode_escape').decode() in html  # tojson 은 한글을 \uXXXX 로 내보낸다
    y.post('/api/notifications/read_all')
    assert PushLog.query.filter_by(user_id=younghee.id, is_read=False).count() == 0
    assert 'data-unread="0"' in y.get('/home').get_data(as_text=True)


def test_foreign_detection_requires_amount(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    data = detect(c, text='[Web발신]\n신한카드(1*2*)해외승인 홍*동 USD 12.99 11/06 03:12 NETFLIX.COM').get_json()
    assert data['notify']['title'] == '해외 결제를 감지했어요'
    d = db.session.get(DetectedTx, data['id'])
    assert d.amount == 0 and d.title == 'NETFLIX.COM (USD 12.99)'
    # 다른 해외 결제는 금액(0)이 같아도 별개로 저장
    assert 'duplicate' not in detect(c, text='[Web발신]\n신한카드 해외승인 홍*동 USD 5.00 11/06 03:20 STEAM').get_json()
    # 일괄 등록에서는 제외된다
    assert c.post('/api/detected/register', json={'ids': [data['id']]}).status_code == 404
    assert Transaction.query.count() == 0


def test_poll_for_app_notifications(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    y = client_for(younghee)
    first = y.get('/api/notifications/poll').get_json()
    assert first['items'] == []
    client_for(chulsoo).post('/transaction', data={'tx_type': '지출', 'amount': '3,000', 'title': '커피',
                                                  'date': '2026-11-06', 'slot': '점심', 'ajax': '1'})
    res = y.get(f"/api/notifications/poll?after={first['last_id']}").get_json()
    assert len(res['items']) == 1 and '커피' in res['items'][0]['body']
    assert y.get(f"/api/notifications/poll?after={res['last_id']}").get_json()['items'] == []


def test_asset_links_public_and_me(app, make_ledger, client_for):
    res = app.test_client().get('/.well-known/assetlinks.json')
    assert res.status_code == 200
    target = res.get_json()[0]['target']
    assert target['package_name'] == 'com.johun.gagyebbuu' and len(target['sha256_cert_fingerprints'][0]) == 95
    _, (chulsoo, _), _ = make_ledger()
    assert client_for(chulsoo).get('/api/me').get_json() == {'user_id': chulsoo.id, 'nickname': '철수', 'ledger': '우리집'}


def test_detect_parsed_by_app(make_ledger, client_for):
    # 앱 1.3 부터는 기기에서 해석한 결과를 함께 보낸다. 서버는 다시 해석하지 않고 그 값을 쓴다
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    parsed = {'tx_type': '지출', 'amount': 38000, 'title': '리안헤어 가재울점', 'datetime': '2026-11-13T13:22:00'}
    data = detect(c, title='KB국민카드', text='앱이 해석한 알림', parsed=parsed).get_json()
    d = db.session.get(DetectedTx, data['id'])
    assert (d.tx_type, d.amount, d.title, d.datetime_val) == ('지출', 38000, '리안헤어 가재울점', datetime(2026, 11, 13, 13, 22))
    assert d.raw_text == 'KB국민카드\n앱이 해석한 알림' and '38,000원 지출' in data['notify']['title']
    # 같은 건을 다른 문구로 다시 보내면 하나로 본다
    assert detect(c, text='다른 문구', parsed=parsed).get_json() == {'success': True, 'duplicate': True, 'id': d.id}
    # 형식이 틀린 값은 저장하지 않는다 (본문이 거래처럼 보여도 서버가 대신 해석하지 않는다)
    for bad in (None, {}, dict(parsed, tx_type='이체'), dict(parsed, amount='38000'), dict(parsed, amount=-1),
                dict(parsed, amount=10 ** 13), dict(parsed, title=None), dict(parsed, datetime='어제')):
        assert detect(c, parsed=bad).get_json() == {'success': True, 'ignored': True}
    assert DetectedTx.query.count() == 1
