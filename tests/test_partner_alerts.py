"""상대방이 등록한 내역이 내 알림에 뜨는지 (등록·일괄 등록·수정·삭제·가져오기).

사용자 요청: "가계쀼에서 알림에 상대방이 등록한 내역도 알림에 뜨도록 해줘".
실제 원인은 (1) 알림 화면이 감지 내역이 1건이라도 있으면 항상 '감지된 내역' 탭으로 열려
상대방 등록 알림이 보이지 않던 것, (2) 알림을 눌러도 그 내역이 아니라 홈으로만 가던 것,
(3) 일부 등록 경로(가져오기)는 알림이 아예 없고 일괄 등록은 건수만 알리던 것이었다.
"""
import io
import os
from datetime import datetime

from models import db, Transaction, PushLog, DetectedTx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return f.read()


def _add(client, **over):
    form = {'tx_type': '지출', 'amount': '12,000', 'transactor': '철수', 'title': '스타벅스',
            'date': '2026-11-06', 'time': '12:30', 'memo': '', 'ajax': '1'}
    form.update(over)
    return client.post('/transaction', data=form)


def _partner_logs(user_id):
    return PushLog.query.filter_by(user_id=user_id).order_by(PushLog.id.asc()).all()


# ---------------------------------------------------------------- 등록
def test_partner_registration_alert_points_at_the_entry(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    assert _add(c).status_code == 200
    tx = Transaction.query.one()

    log = _partner_logs(younghee.id)[0]
    assert log.title == '가계쀼'
    assert log.body == "철수님이 '스타벅스' 12,000원을 등록했어요"
    # 알림을 누르면 그 내역이 있는 달의 내역 화면에서 그 줄로 간다
    assert log.url == f'/transactions?year=2026&month=11&tx={tx.id}'
    assert not log.is_read
    # 등록한 사람 자신에게는 알림이 가지 않는다
    assert _partner_logs(chulsoo.id) == []


def test_partner_sees_it_in_notifications_page_and_poll(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    _add(client_for(chulsoo))
    tx = Transaction.query.one()
    y = client_for(younghee)

    html = y.get('/notifications').get_data(as_text=True)
    assert 'GB_CFG' in html
    # 템플릿은 GB_CFG 로 알림 목록을 넘기고, tojson 은 & 를 \\u0026 으로 내보낸다
    assert f'/transactions?year=2026\\u0026month=11\\u0026tx={tx.id}' in html
    assert '스타벅스' in html.encode('utf-8').decode('unicode_escape', 'ignore') or \
        '스타벅스'.encode('unicode_escape').decode() in html

    items = y.get('/api/notifications/poll?after=0').get_json()['items']
    assert len(items) == 1 and "'스타벅스' 12,000원을 등록했어요" in items[0]['body']
    assert items[0]['url'].startswith('/transactions?year=2026&month=11&tx=')


# ---------------------------------------------------------------- 일괄 등록(감지 내역)
def test_bulk_register_alert_lists_what_was_registered(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    for i, title in enumerate(['점심', '커피', '마트']):
        db.session.add(DetectedTx(user_id=chulsoo.id, source_app='com.android.mms', source_label='메시지',
                                  raw_text=f'raw{i}', tx_type='지출', amount=1000 * (i + 1), title=title,
                                  datetime_val=datetime(2026, 11, 6, 12 + i), created_at=datetime.now()))
    db.session.commit()
    ids = [d.id for d in DetectedTx.query.order_by(DetectedTx.id.asc()).all()]

    res = client_for(chulsoo).post('/api/detected/register', json={'ids': ids})
    assert res.get_json() == {'success': True, 'registered': 3}

    log = _partner_logs(younghee.id)[0]
    assert '내역 3건을 등록했어요' in log.body
    for title in ('점심', '커피', '마트'):   # 건수만이 아니라 무엇을 등록했는지도
        assert title in log.body
    assert log.url.startswith('/transactions?year=2026&month=11&tx=')


def test_bulk_alert_summarizes_many_titles(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    for i in range(5):
        db.session.add(DetectedTx(user_id=chulsoo.id, source_app='com.android.mms', source_label='메시지',
                                  raw_text=f'raw{i}', tx_type='지출', amount=1000 + i, title=f'내역{i}',
                                  datetime_val=datetime(2026, 11, 6, 9 + i), created_at=datetime.now()))
    db.session.commit()
    ids = [d.id for d in DetectedTx.query.all()]
    client_for(chulsoo).post('/api/detected/register', json={'ids': ids})
    body = _partner_logs(younghee.id)[0].body
    assert '내역 5건을 등록했어요' in body and '외 2건' in body


# ---------------------------------------------------------------- 수정·삭제
def test_edit_and_delete_alerts_carry_the_entry(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    _add(c)
    tx = Transaction.query.one()

    assert _add(c, title='스타벅스 강남', amount='9,000').status_code == 200
    c.post(f'/transaction/{tx.id}/edit', data={'tx_type': '지출', 'amount': '13,000', 'transactor': '철수',
                                              'title': '스타벅스', 'date': '2026-11-06', 'time': '12:30',
                                              'ajax': '1'})
    edit_log = _partner_logs(younghee.id)[-1]
    assert edit_log.body == "철수님이 '스타벅스' 내역을 수정했어요"
    assert edit_log.url == f'/transactions?year=2026&month=11&tx={tx.id}'

    c.post(f'/transaction/{tx.id}/delete', data={'ajax': '1'})
    del_log = _partner_logs(younghee.id)[-1]
    assert del_log.body == "철수님이 '스타벅스' 내역을 삭제했어요"
    assert del_log.url == '/transactions?year=2026&month=11'


# ---------------------------------------------------------------- 가져오기(CSV)
def test_csv_import_alerts_partner(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    csv_text = '\n'.join([
        '#TX_ROW,2026-09-01,10:00,지출,철수,미분류,과자,,3000,0,철수,0',
        '2026-09-05,11:00,수입,함께,미분류,월급,,5000000',
    ])
    res = client_for(chulsoo).post('/import', data={'csv_file': (io.BytesIO(csv_text.encode('utf-8-sig')), 'a.csv'),
                                                   'ajax': '1'}, content_type='multipart/form-data')
    assert 'imported=2' in res.get_json()['redirect']
    log = _partner_logs(younghee.id)[0]
    assert log.body == '철수님이 내역 2건을 가져왔어요' and log.url == '/transactions'


def test_csv_import_without_new_rows_does_not_alert(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    _add(client_for(chulsoo))
    before = len(_partner_logs(younghee.id))
    exported = client_for(chulsoo).get('/export').data
    client_for(chulsoo).post('/import', data={'csv_file': (io.BytesIO(exported), 'ledger.csv'), 'ajax': '1'},
                             content_type='multipart/form-data')
    assert len(_partner_logs(younghee.id)) == before   # 중복만 있으면 알리지 않는다


# ---------------------------------------------------------------- 화면(JS·템플릿)
def test_notifications_screen_shows_partner_alerts_first(app):
    """종 배지를 보고 들어왔을 때 상대방 등록 알림이 바로 보여야 한다 (감지 내역 탭에 가려지지 않게)."""
    html = _read('templates/notifications.html')
    js = _read('static/js/pages/notifications.js')
    # '알림 목록' 칩에 안 읽은 알림 수 배지
    assert 'id="log-count"' in html
    assert 'log-count' in js and "cnt.textContent = unread" in js
    # 안 읽은 알림이 있으면 '알림 목록' 탭으로 열린다
    assert 'hasUnreadLog' in js and "else if (hasUnreadLog) tab = 'logs'" in js
    # 감지 내역을 열어 보려던 ?detected=ID 진입은 그대로 감지 탭
    assert "if (openId) tab = 'detected'" in js
    assert app.test_client().get('/static/js/pages/notifications.js').status_code == 200


def test_transactions_highlight_entry_from_alert(app):
    """알림의 /transactions?...&tx=ID 로 들어오면 그 줄까지 내려가 강조한다."""
    js = _read('static/js/pages/transactions.js')
    css = _read('static/css/app.css')
    assert 'data-id="${tx.id}"' in js                      # 줄마다 내역 id
    assert "get('tx')" in js and 'focusTxById' in js
    assert 'loadMoreResults(false)' in js                  # 뒤 페이지에 있으면 더 받아 본다
    assert "el.classList.add('hl')" in js
    assert '.list-row.hl' in css and 'tx-flash' in css
    assert app.test_client().get('/static/js/pages/transactions.js').status_code == 200


def test_alert_url_helper():
    from helpers import tx_url

    class _Tx:
        id = 7
        datetime_val = datetime(2026, 3, 2, 8, 5)

    assert tx_url(_Tx()) == '/transactions?year=2026&month=3&tx=7'
