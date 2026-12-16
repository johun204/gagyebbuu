"""시간대(아침·점심·저녁) 선택 등록.

- 세 구간의 경계와 대표 시각이 서로 어긋나지 않는지 (분석 탭 구간과도 같은지)
- 예전에 등록된 임의의 시각(14:23, 00:15, 23:30 등)이 어느 버튼으로 보이는지
- 시간대가 필수인지, 고른 구간 밖의 시각이 오면 대표 시각으로 맞추는지
- 수정할 때 구간을 그대로 두면 저장돼 있던 시각이 바뀌지 않는지
"""
from datetime import datetime

import analytics
import timeslot
from models import db, Transaction


def add_tx(client, **over):
    form = {'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': '점심',
            'date': '2026-09-15', 'slot': '점심', 'memo': '', 'ajax': '1'}
    form.update(over)
    return client.post('/transaction', data=form)


# ---------------------------------------------------------------- 구간 경계

def test_every_hour_belongs_to_exactly_one_slot():
    """0~23시가 빠짐없이 세 구간 중 하나에 들어가고, 라벨도 세 개뿐이다."""
    labels = {timeslot.slot_for_hour(h)['label'] for h in range(24)}
    assert labels == {'아침', '점심', '저녁'}
    counts = {label: sum(1 for h in range(24) if timeslot.slot_for_hour(h)['label'] == label)
              for label in timeslot.LABELS}
    # 아침 11시간(00~11시), 점심 6시간, 저녁 7시간(17~24시)
    assert counts == {'아침': 11, '점심': 6, '저녁': 7}


def test_slot_boundaries():
    """경계 시각: 00시 아침 시작(새벽 포함), 11시 점심, 17시 저녁(22~24시도 저녁)."""
    assert timeslot.label_of(datetime(2026, 12, 17, 0, 0)) == '아침'
    assert timeslot.label_of(datetime(2026, 12, 17, 0, 15)) == '아침'
    assert timeslot.label_of(datetime(2026, 12, 17, 4, 59)) == '아침'
    assert timeslot.label_of(datetime(2026, 12, 17, 5, 0)) == '아침'
    assert timeslot.label_of(datetime(2026, 12, 17, 10, 59)) == '아침'
    assert timeslot.label_of(datetime(2026, 12, 17, 11, 0)) == '점심'
    assert timeslot.label_of(datetime(2026, 12, 17, 16, 59)) == '점심'
    assert timeslot.label_of(datetime(2026, 12, 17, 17, 0)) == '저녁'
    assert timeslot.label_of(datetime(2026, 12, 17, 21, 59)) == '저녁'
    assert timeslot.label_of(datetime(2026, 12, 17, 22, 0)) == '저녁'
    assert timeslot.label_of(datetime(2026, 12, 17, 23, 59)) == '저녁'


def test_canonical_time_falls_in_its_own_slot():
    """버튼 대표 시각(09:00/12:00/18:00)이 각자 그 구간 안에 있어야 한다."""
    assert timeslot.CANONICAL_TIME == {'아침': '09:00', '점심': '12:00', '저녁': '18:00'}
    for label, hhmm in timeslot.CANONICAL_TIME.items():
        dt = datetime.strptime('2026-09-15 ' + hhmm, '%Y-%m-%d %H:%M')
        assert timeslot.label_of(dt) == label


def test_analysis_buckets_use_same_boundaries():
    """분석 탭의 시간대 구간이 등록 버튼의 구간과 같아야 한다 (같은 내역이 다르게 보이면 안 됨)."""
    assert [b['key'] for b in analytics.TIME_BUCKETS] == [s['key'] for s in timeslot.SLOTS]
    assert [b['key'] for b in analytics.TIME_BUCKETS] == ['morning', 'afternoon', 'evening']
    for hour in range(24):
        assert analytics._bucket(hour) == timeslot.slot_key(hour)
    assert [b['label'] for b in analytics.TIME_BUCKETS] == ['아침', '점심', '저녁']
    assert [b['range'] for b in analytics.TIME_BUCKETS] == ['00–11시', '11–17시', '17–24시']


def test_normalize_accepts_label_and_key():
    assert timeslot.normalize('아침') == '아침'
    assert timeslot.normalize(' afternoon ') == '점심'
    assert timeslot.normalize('EVENING') == '저녁'
    # 없앤 구간(밤)과 모르는 값은 받지 않는다
    assert timeslot.normalize('밤') is None
    assert timeslot.normalize('night') is None
    assert timeslot.normalize('오후') is None
    assert timeslot.normalize('') is None
    assert timeslot.normalize(None) is None
    assert timeslot.canonical_time('저녁') == '18:00'
    assert timeslot.canonical_time('밤') is None
    assert timeslot.canonical_time('없는구간') is None


# ---------------------------------------------------------------- 등록 (필수 선택)

def test_add_uses_slot_canonical_time(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    for slot, hhmm in (('아침', '09:00'), ('점심', '12:00'), ('저녁', '18:00')):
        assert add_tx(c, slot=slot, title=slot).status_code == 200
        tx = Transaction.query.filter_by(title=slot).one()
        assert tx.datetime_val.strftime('%Y-%m-%d %H:%M') == '2026-09-15 ' + hhmm


def test_slot_is_required_and_removed_slot_rejected(make_ledger, client_for):
    """시간대도 시각도 없거나, 없앤 '밤'·모르는 값이면 등록되지 않는다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    res = add_tx(c, slot='', time='')
    assert res.status_code == 400
    assert '시간대' in res.get_json()['error']
    assert add_tx(c, slot='밤').status_code == 400
    assert add_tx(c, slot='night').status_code == 400
    assert add_tx(c, slot='오후').status_code == 400
    assert Transaction.query.count() == 0


def test_time_outside_chosen_slot_becomes_canonical(make_ledger, client_for):
    """고른 구간 밖의 시각이 함께 와도 저장은 그 구간의 대표 시각으로 맞춘다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, slot='저녁', time='08:10', title='어긋난 시각').status_code == 200
    tx = Transaction.query.one()
    assert tx.datetime_val.strftime('%H:%M') == '18:00'
    assert timeslot.label_of(tx.datetime_val) == '저녁'
    # 예전 '밤' 구간이던 22시대도 이제는 저녁 구간 밖이 아니다
    assert add_tx(c, slot='아침', time='22:30', title='아침에 밤 시각').status_code == 200
    tx = Transaction.query.filter_by(title='아침에 밤 시각').one()
    assert tx.datetime_val.strftime('%H:%M') == '09:00'


def test_time_inside_chosen_slot_is_kept(make_ledger, client_for):
    """구간 안의 시각이 오면 그 시각을 그대로 쓴다 (수정할 때 저장돼 있던 시각을 지킬 때)."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, slot='아침', time='00:15', title='자정 직후').status_code == 200
    tx = Transaction.query.filter_by(title='자정 직후').one()
    assert tx.datetime_val.strftime('%Y-%m-%d %H:%M') == '2026-09-15 00:15'
    assert timeslot.label_of(tx.datetime_val) == '아침'
    assert add_tx(c, slot='저녁', time='23:30', title='자정 전').status_code == 200
    tx = Transaction.query.filter_by(title='자정 전').one()
    assert tx.datetime_val.strftime('%H:%M') == '23:30'
    assert timeslot.label_of(tx.datetime_val) == '저녁'


def test_legacy_time_only_still_accepted(make_ledger, client_for):
    """시간대 없이 시각만 보내는 예전 화면·스크립트도 그대로 동작한다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, slot=None, time='14:23').status_code == 200
    assert Transaction.query.one().datetime_val.strftime('%H:%M') == '14:23'


def test_edit_keeps_legacy_time_when_slot_unchanged(make_ledger, client_for):
    """예전 내역(14:23, 00:38, 23:30)을 열어 같은 구간 그대로 저장하면 시각이 바뀌지 않는다."""
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    for hhmm, slot in (('14:23', '점심'), ('00:38', '아침'), ('23:30', '저녁')):
        title = '예전 ' + hhmm
        assert add_tx(c, slot=None, time=hhmm, title=title).status_code == 200
        tx = Transaction.query.filter_by(title=title).one()
        # 화면은 열 때 그 시각을 함께 보내고, 구간은 그 시각이 속한 구간으로 골라져 있다
        res = c.post(f'/transaction/{tx.id}/edit',
                     data={'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': title,
                           'date': '2026-09-15', 'slot': slot, 'time': hhmm,
                           'category_id': str(cats['외식'].id), 'ajax': '1'})
        assert res.status_code == 200
        db.session.refresh(tx)
        assert tx.datetime_val.strftime('%H:%M') == hhmm
        assert tx.category_id == cats['외식'].id


def test_edit_slot_change_moves_to_canonical_time(make_ledger, client_for):
    """구간을 바꾸면 그 구간의 대표 시각으로 옮겨간다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, slot=None, time='14:23', title='예전 내역').status_code == 200
    tx = Transaction.query.one()
    res = c.post(f'/transaction/{tx.id}/edit',
                 data={'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': '예전 내역',
                       'date': '2026-09-16', 'slot': '저녁', 'time': '18:00', 'ajax': '1'})
    assert res.status_code == 200
    db.session.refresh(tx)
    assert tx.datetime_val.strftime('%Y-%m-%d %H:%M') == '2026-09-16 18:00'


# ---------------------------------------------------------------- 화면

def test_sheet_has_three_slot_buttons_and_no_time_input(app, make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/transactions').get_data(as_text=True)
    assert 'id="txf-slot"' in html
    for label in ('아침', '점심', '저녁'):
        assert f'data-slot="{label}"' in html
    assert 'data-slot="밤"' not in html
    # 시각을 직접 고르는 입력은 없어졌다 (시간대 버튼이 대신한다)
    assert 'type="time"' not in html
    assert 'name="slot"' in html


def test_home_analysis_still_works_with_slot_data(make_ledger, client_for):
    """시간대 등록 내역이 분석 탭 시간대 집계에 그대로 잡힌다."""
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, slot='저녁', amount='30000', category_id=str(cats['외식'].id)).status_code == 200
    data = c.get('/api/analysis_data?year=2026&month=9').get_json()
    tod = data['time_of_day']
    assert tod['top'] == '저녁'
    evening = next(r for r in tod['rows'] if r['key'] == 'evening')
    assert evening['amount'] == 30000 and evening['count'] == 1
    # 없앤 밤(심야) 구간은 분석에도 남지 않는다
    assert [r['key'] for r in tod['rows']] == ['morning', 'afternoon', 'evening']
