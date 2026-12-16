import csv
import io
import json
import re
from datetime import datetime

from models import db, User, Ledger, Category, Transaction


def add_tx(client, **over):
    form = {'tx_type': '지출', 'amount': '10,000', 'transactor': '철수', 'title': '점심',
            'date': '2026-09-15', 'time': '12:30', 'memo': '', 'ajax': '1'}
    form.update(over)
    return client.post('/transaction', data=form)


# ---------------------------------------------------------------- 분류 삭제

def test_delete_used_category_moves_transactions_to_uncategorized(make_ledger, client_for):
    ledger, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, category_id=str(cats['카페'].id), title='커피').status_code == 200

    res = c.post(f"/api/category/{cats['카페'].id}/delete", json={})
    assert res.status_code == 200
    assert res.get_json()['moved'] == 1

    tx = Transaction.query.one()
    assert tx.category_id == cats['미분류'].id
    assert db.session.get(Category, cats['카페'].id) is None
    # 삭제 후에도 홈/달력 데이터가 정상
    assert c.get('/api/home_data?year=2026&month=9').status_code == 200
    assert c.get('/api/calendar_data?year=2026&month=9').status_code == 200


def test_uncategorized_cannot_be_deleted_or_renamed(make_ledger, client_for):
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    assert c.post(f"/api/category/{cats['미분류'].id}/delete", json={}).status_code == 404
    assert c.post(f"/api/category/{cats['미분류'].id}/edit", json={'name': 'x'}).status_code == 404


def test_category_name_rules(make_ledger, client_for):
    _, (chulsoo, _), cats = make_ledger()
    c = client_for(chulsoo)
    assert c.post('/api/category/add', json={'name': '카페'}).status_code == 400       # 중복
    assert c.post('/api/category/add', json={'name': '미분류'}).status_code == 400     # 예약어
    assert c.post('/api/category/add', json={'name': '   '}).status_code == 400        # 빈 값
    assert c.post('/api/category/add', json={}).status_code == 400
    assert c.post(f"/api/category/{cats['외식'].id}/edit", json={'name': '카페'}).status_code == 400
    assert c.post(f"/api/category/{cats['외식'].id}/edit", json={'name': '외식'}).status_code == 200  # 그대로 저장
    res = c.post('/api/category/add', json={'name': '가' * 80})                          # 50자로 잘림
    assert res.status_code == 200
    assert Category.query.filter(Category.name == '가' * 50).count() == 1


# ---------------------------------------------------------------- 입력 검증

def test_invalid_year_month_returns_400_not_500(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    for q in ['year=2026&month=13', 'year=abc&month=1', '', 'year=2026']:
        assert c.get(f'/api/home_data?{q}').status_code == 400
        assert c.get(f'/api/calendar_data?{q}').status_code == 400
    # 화면은 잘못된 값이면 이번 달로 대체
    assert c.get('/home?year=2026&month=99').status_code == 200
    assert c.get('/transactions?year=x&month=1').status_code == 200


def test_add_transaction_validation(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert add_tx(c, tx_type='기타').status_code == 400
    assert add_tx(c, amount='').status_code == 400
    assert add_tx(c, amount='-5').status_code == 400
    assert add_tx(c, amount='9' * 13).status_code == 400
    assert add_tx(c, date='2026-02-30').status_code == 400
    assert add_tx(c, date='').status_code == 400
    assert Transaction.query.count() == 0
    # 시간대(아침·점심·저녁)는 필수다: 시각도 시간대도 없으면 받지 않는다
    assert add_tx(c, time='').status_code == 400
    # 시간대만 오면 그 구간의 대표 시각으로 저장한다
    assert add_tx(c, time='', slot='저녁').status_code == 200
    assert Transaction.query.one().datetime_val.hour == 18


def test_large_amount_and_long_text_are_stored(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    # 21억(INTEGER 한계)을 넘는 금액, 컬럼 길이를 넘는 제목/메모 -> 오류 없이 저장
    res = add_tx(c, amount='3,000,000,000', title='t' * 300, memo='m' * 600)
    assert res.status_code == 200, res.data
    tx = Transaction.query.one()
    assert tx.amount == 3_000_000_000
    assert len(tx.title) == 100 and len(tx.memo) == 255
    data = c.get('/api/home_data?year=2026&month=9').get_json()
    assert data['expense'] == 3_000_000_000


def test_title_missing_is_not_500(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    form = {'tx_type': '지출', 'amount': '1000', 'date': '2026-09-15', 'time': '10:00', 'ajax': '1'}
    assert c.post('/transaction', data=form).status_code == 200
    tx = Transaction.query.one()
    assert tx.title == '' and tx.transactor == '철수' and tx.transactor_user_id == chulsoo.id


def test_foreign_category_id_falls_back_to_uncategorized(make_ledger, client_for):
    _, (chulsoo, _), cats = make_ledger()
    _, _, other_cats = make_ledger(nicknames=('남',), name='남의집')
    c = client_for(chulsoo)
    assert add_tx(c, category_id=str(other_cats['카페'].id), title='새가게').status_code == 200
    assert add_tx(c, category_id='abc', title='새가게2').status_code == 200
    assert {t.category_id for t in Transaction.query.all()} == {cats['미분류'].id}


def test_search_api(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, title='Starbucks 라떼')
    add_tx(c, title='100% 환불')
    add_tx(c, title='1000원 할인')

    def search(q):
        return c.get('/api/transactions?' + q).get_json()

    assert search('keyword=starbucks')['total_count'] == 1          # 대소문자 무시
    assert search('keyword=100%25')['total_count'] == 1             # % 는 글자 그대로
    assert search('start_date=2026-09-15&end_date=2026-09-15')['total_count'] == 3
    assert c.get('/api/transactions?start_date=bad').status_code == 400
    assert c.get('/api/transactions?category_id=abc').status_code == 400
    assert search('page=-3')['total_count'] == 3


# ---------------------------------------------------------------- 거래자 / 닉네임

def test_transactor_user_id_is_recorded(make_ledger, client_for):
    _, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='영희')
    add_tx(c, transactor='함께')
    add_tx(c, transactor='')
    rows = {t.transactor: t.transactor_user_id for t in Transaction.query.all()}
    assert rows == {'영희': younghee.id, '함께': None, '철수': chulsoo.id}


def test_nickname_change_keeps_color_and_aggregation(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='철수', amount='5000')

    # '과거 내역도 변경' 없이 닉네임 변경
    res = c.post('/update_nickname', data={'nickname': '철수2', 'ajax': '1'})
    assert res.status_code == 200
    add_tx(c, transactor='철수2', amount='7000')

    data = c.get('/api/home_data?year=2026&month=9').get_json()
    # 같은 사람의 지출이 새 닉네임 하나로 합쳐지고 본인 색상을 유지한다
    # 예전 팔레트 색(#3FADD6)은 화면에서 새 팔레트의 대응 색으로 보인다
    assert [(p['name'], p['amount'], p['color']) for p in data['people']] == [('철수2', 12000, '#2a78d6')]

    listed = c.get('/api/transactions').get_json()['transactions']
    old = next(t for t in listed if t['amount'] == 5000)
    assert old['transactor'] == '철수'            # 표시 이름은 기록 당시 그대로
    assert old['transactor_value'] == '철수2'     # 수정 시트에서는 현재 닉네임 버튼이 선택됨
    assert old['transactor_color'] == '#2a78d6'


def test_nickname_update_past_only_touches_own_rows(make_ledger, client_for):
    ledger, (chulsoo, younghee), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='철수')
    # 예전 방식(사용자 id 없이 이름만)으로 남은 내역
    db.session.add(Transaction(ledger_id=ledger.id, user_id=chulsoo.id, tx_type='지출', transactor='철수',
                               title='old', amount=1, category_id=Category.query.first().id,
                               datetime_val=datetime(2026, 9, 1)))
    db.session.commit()
    add_tx(c, transactor='영희')
    c.post('/update_nickname', data={'nickname': '철수씨', 'update_past': 'on', 'ajax': '1'})
    names = sorted(t.transactor for t in Transaction.query.all())
    assert names == ['영희', '철수씨', '철수씨']
    assert all(t.transactor_user_id == chulsoo.id for t in Transaction.query.filter_by(transactor='철수씨'))


def test_nickname_collisions_are_rejected(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    for bad in ['영희', '함께', '   ']:
        res = c.post('/update_nickname', data={'nickname': bad, 'ajax': '1'})
        assert 'msg=nickname_' in res.get_json()['redirect']
    assert db.session.get(User, chulsoo.id).nickname == '철수'


def test_edit_keeps_link_to_departed_partner(make_ledger, client_for):
    ledger, (chulsoo, younghee), cats = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, transactor='영희')
    tx = Transaction.query.one()
    # 영희가 가계부를 나감
    client_for(younghee).post('/leave_ledger', data={'ajax': '1'})
    res = c.post(f'/transaction/{tx.id}/edit', data={
        'tx_type': '지출', 'amount': '20,000', 'transactor': '영희', 'title': '수정', 'date': '2026-09-15',
        'time': '12:00', 'category_id': str(cats['외식'].id), 'ajax': '1'})
    assert res.status_code == 200
    db.session.expire_all()
    tx = db.session.get(Transaction, tx.id)
    assert (tx.transactor, tx.transactor_user_id, tx.amount) == ('영희', younghee.id, 20000)


# ---------------------------------------------------------------- 초대 / 참여 / 나가기

def test_leave_rotates_invite_and_old_link_stops_working(app, make_ledger, client_for):
    ledger, (chulsoo, younghee), _ = make_ledger()
    old_hash = ledger.invite_hash
    client_for(younghee).post('/leave_ledger', data={'ajax': '1'})
    db.session.expire_all()
    ledger = db.session.get(Ledger, ledger.id)
    assert ledger.invite_hash != old_hash

    # 나간 사람이 예전 링크로 다시 들어오려 하면 실패
    res = client_for(younghee).get(f'/invite/{old_hash}')
    assert '유효하지 않거나' in res.get_data(as_text=True)
    assert db.session.get(User, younghee.id).ledger_id is None
    # 새 링크로는 참여 가능
    client_for(younghee).get(f'/invite/{ledger.invite_hash}')
    db.session.expire_all()
    assert db.session.get(User, younghee.id).ledger_id == ledger.id


def test_full_ledger_cannot_be_joined(make_ledger, client_for):
    ledger, _, _ = make_ledger()
    stranger = User(kakao_id='x', nickname='x')
    db.session.add(stranger)
    db.session.commit()
    c = client_for(stranger)
    res = c.post('/onboarding', data={'action': 'join', 'invite_code': ledger.invite_hash})
    assert json.dumps('유효하지 않거나 이미 2명이 참여 중인 초대 코드입니다.')[1:-1] in res.get_data(as_text=True)
    assert c.get(f'/invite_process?hash={ledger.invite_hash}').status_code == 200
    assert db.session.get(User, stranger.id).ledger_id is None


def test_join_renames_duplicate_nickname(make_ledger, client_for):
    ledger, (chulsoo,), _ = make_ledger(nicknames=('철수',))
    other = User(kakao_id='y', nickname='철수')
    db.session.add(other)
    db.session.commit()
    client_for(other).post('/onboarding', data={'action': 'join', 'invite_code': ledger.invite_hash})
    db.session.expire_all()
    other = db.session.get(User, other.id)
    assert other.ledger_id == ledger.id and other.nickname == '철수 2'


def test_regenerate_invite(make_ledger, client_for):
    ledger, (chulsoo, _), _ = make_ledger()
    old = ledger.invite_hash
    res = client_for(chulsoo).post('/regenerate_invite', data={'ajax': '1'})
    assert 'invite_regenerated' in res.get_json()['redirect']
    db.session.expire_all()
    assert db.session.get(Ledger, ledger.id).invite_hash != old


def test_last_member_leaving_deletes_ledger_data(make_ledger, client_for):
    ledger, (solo,), _ = make_ledger(nicknames=('혼자',))
    c = client_for(solo)
    add_tx(c, transactor='혼자')
    c.post('/leave_ledger', data={'ajax': '1'})
    assert Ledger.query.count() == 0 and Transaction.query.count() == 0 and Category.query.count() == 0
    assert db.session.get(User, solo.id).ledger_id is None


def test_onboarding_create_requires_name(app, client_for):
    u = User(kakao_id='z', nickname='z')
    db.session.add(u)
    db.session.commit()
    c = client_for(u)
    res = c.post('/onboarding', data={'action': 'create', 'ledger_name': '   '})
    assert json.dumps('가계부 이름을 입력해주세요.')[1:-1] in res.get_data(as_text=True)
    res = c.post('/onboarding', data={'action': 'create', 'ledger_name': '새 가계부'})
    assert res.get_json()['redirect'] == '/home'
    assert Category.query.filter_by(name='미분류').count() == 1


# ---------------------------------------------------------------- 가계부 없는 사용자

def test_user_without_ledger_gets_no_500(app, client_for):
    u = User(kakao_id='nolg', nickname='n')
    db.session.add(u)
    db.session.commit()
    c = client_for(u)
    for url in ['/api/home_data?year=2026&month=9', '/api/calendar_data?year=2026&month=9',
                '/api/transactions', '/api/categories']:
        assert c.get(url).status_code == 400, url
    for url in ['/home', '/calendar', '/transactions', '/settings', '/mypage', '/export']:
        res = c.get(url)
        assert res.status_code == 302 and '/onboarding' in res.headers['Location'], url
    for url in ['/update_together_color', '/set_budget', '/import', '/transaction']:
        assert c.post(url, data={'ajax': '1'}).get_json()['redirect'] == '/onboarding', url


# ---------------------------------------------------------------- CSV

def test_csv_roundtrip_skips_duplicates(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, title='점심', amount='9000')
    add_tx(c, title='저녁', amount='15000', transactor='함께')
    exported = c.get('/export').data
    assert c.get('/export').headers['Cache-Control'] == 'no-store'

    res = c.post('/import', data={'csv_file': (io.BytesIO(exported), 'ledger.csv'), 'ajax': '1'},
                 content_type='multipart/form-data')
    redirect = res.get_json()['redirect']
    assert 'imported=0' in redirect and 'skipped_dup=2' in redirect
    assert Transaction.query.count() == 2


def test_csv_import_tolerates_bad_rows(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    csv_text = '\n'.join([
        '#LEDGER_META,새이름,abc',
        '#CATEGORY_ROW,간식,0,5000,3,"red;background:url(x)"',
        '#CATEGORY_ROW,,0,0,0,',
        '#TX_ROW,2026-09-01,10:00,지출,철수,간식,과자,,3000,0,철수,0',
        '#TX_ROW,2026-13-01,10:00,지출,철수,간식,날짜오류,,3000,0,철수,0',
        '#TX_ROW,2026-09-02,10:00,기타,철수,간식,구분오류,,3000,0,철수,0',
        '#TX_ROW,2026-09-03,10:00,지출,철수,간식,금액오류,,abc,0,철수,0',
        '#TX_ROW,2026-09-04,10:00,지출,모르는사람,없는분류,' + 'x' * 300 + ',,4000,1,철수',
        '2026-09-05,11:00,수입,함께,급여,월급,,5000000',
    ])
    res = c.post('/import', data={'csv_file': (io.BytesIO(csv_text.encode('utf-8-sig')), 'a.csv'), 'ajax': '1'},
                 content_type='multipart/form-data')
    redirect = res.get_json()['redirect']
    assert 'imported=3' in redirect and 'skipped_bad=3' in redirect, redirect
    snack = Category.query.filter_by(name='간식').one()
    assert snack.color and snack.color.startswith('#') and len(snack.color) == 7   # 이상한 색상값은 무시
    assert Category.query.filter_by(name='').count() == 0
    stranger = Transaction.query.filter_by(transactor='모르는사람').one()
    assert stranger.transactor_user_id is None and len(stranger.title) == 100
    assert db.session.get(Ledger, chulsoo.ledger_id).name == '새이름'


def test_csv_import_bad_encoding(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    res = c.post('/import', data={'csv_file': (io.BytesIO('일자'.encode('cp949')), 'a.csv'), 'ajax': '1'},
                 content_type='multipart/form-data')
    assert 'import_encoding' in res.get_json()['redirect']


def _ai_prompt_text(html):
    """내 정보·가계부 화면의 AI 분석 프롬프트 미리보기 본문."""
    start = html.index('id="ai-prompt-text"')
    start = html.index('>', start) + 1
    return html[start:html.index('</pre>', start)]


def test_mypage_offers_ai_analysis_prompt_copy(make_ledger, client_for):
    """데이터 백업 카드: CSV 아래에 AI 분석 프롬프트 복사 버튼과 미리보기가 있다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/mypage').get_data(as_text=True)

    # 버튼은 'CSV로 내보내기' 바로 아래, 누르면 복사 함수를 부른다
    export_at = html.index('window.downloadCSV()')
    copy_at = html.index('window.copyAIPrompt()')
    assert export_at < copy_at
    assert 'AI 분석 프롬프트 복사' in html
    # 복사 전에 내용을 확인할 수 있는 접이식 미리보기
    assert '프롬프트 미리보기' in html
    assert '<details' in html[copy_at:] and 'id="ai-prompt-text"' in html
    assert '<pre id="ai-prompt-text"' in html

    # 미리보기 본문은 태그가 깨지지 않은 평문이다
    prompt = _ai_prompt_text(html)
    assert '<' not in prompt and '&lt;' not in prompt
    assert len(prompt) > 800

    # 화면 스크립트: 미리보기 본문을 클립보드에 넣고 안내 토스트를 띄운다 (폴백 포함)
    js = c.get('/static/js/pages/mypage.js').get_data(as_text=True)
    assert 'window.copyAIPrompt' in js
    assert 'navigator.clipboard.writeText' in js
    assert 'document.execCommand(\'copy\')' in js
    assert "document.getElementById('ai-prompt-text')" in js
    assert "window.showToast('AI 분석 프롬프트를 복사했어요. CSV 파일과 함께 붙여넣어 보세요!', 'success')" in js


def test_ai_prompt_documents_real_csv_export_format(make_ledger, client_for):
    """프롬프트의 구조 설명이 export_csv() 가 만드는 실제 열 순서와 같아야 한다
    (내보내기 포맷이 바뀌면 프롬프트도 같이 고치도록 여기서 잡는다)."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c, title='구독', amount='9,900', date='2026-09-15')

    rows = list(csv.reader(io.StringIO(c.get('/export').data.decode('utf-8-sig'))))
    header = {r[0]: r for r in rows if r and r[0] in ('#LEDGER_META', '#CATEGORY_META', '#TX_META')}
    prompt = _ai_prompt_text(c.get('/mypage').get_data(as_text=True))

    assert ', '.join(header['#TX_META'][1:]) in prompt
    assert ', '.join(header['#CATEGORY_META'][1:]) in prompt
    for kind in ('#LEDGER_META', '#CATEGORY_ROW', '#TX_ROW'):
        assert kind in prompt, kind
    # 집계 규칙·분석 항목·출력 형식이 요구사항대로 들어갔는지
    for phrase in ('exclude_budget=1', 'exclude_analysis=1', '월 예산', '저축률', '전월 대비',
                   '자주 쓴 사용처 TOP 10', '고액 지출 TOP 10', '아침 00–11시', '반복·구독성 지출',
                   "'함께'", '변동비 3가지', '천 단위 콤마', '서론 없이'):
        assert phrase in prompt, phrase


# ---------------------------------------------------------------- 정적 자산 (PWA 캐시)

def test_base_template_versions_css_and_js(make_ledger, client_for):
    """설치된 PWA 의 서비스워커 캐시에 옛 CSS·JS 가 남아 있어도 새 파일을 받도록
    base.html 이 /static/css, /static/js, /static/txsuggest.js 에 ?v=내용해시 를 붙인다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/mypage').get_data(as_text=True)

    urls = re.findall(r'(?:src|href)="(/static/[^"]*)"', html)
    versioned = [u for u in urls
                 if u.startswith(('/static/css/', '/static/js/')) or u.startswith('/static/txsuggest.js')]
    # app.css + txsuggest.js + 화면 스크립트 12개
    assert len(versioned) == 14, versioned
    for url in versioned:
        path, _, query = url.partition('?')
        assert path.endswith(('.css', '.js'))
        assert query.startswith('v=') and len(query) > 5, url
    # 한 페이지 안의 모든 자산이 같은 버전을 쓴다 (버전이 섞이면 캐시가 반쯤 옛 것이 된다)
    assert len({url.split('?v=')[1] for url in versioned}) == 1


def test_asset_version_is_short_content_hash(app):
    """버전 값은 파일 내용에서 계산한 짧은 해시다(고정 상수를 손으로 올리지 않아도 된다)."""
    import app as app_module
    assert re.fullmatch(r'[0-9a-f]{10}', app_module.ASSET_VER)
    assert app_module._static_asset_version() == app_module.ASSET_VER
    # OG 이미지 버전도 이미지 파일 내용 해시다 (이미지를 바꾸면 썸네일 주소가 달라진다)
    assert re.fullmatch(r'[0-9a-f]{8}', app_module.OG_IMAGE_VER)
    assert app_module.OG_IMAGE_URL == f'https://gagyebbuu.vercel.app/static/og-image.png?v={app_module.OG_IMAGE_VER}'


def test_og_tags_point_to_absolute_card_image(make_ledger, client_for):
    """링크 미리보기(OG·Twitter)는 운영 도메인의 1200x630 카드 이미지를 절대 주소로 가리킨다."""
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    html = c.get('/home').get_data(as_text=True)
    url = re.search(r'<meta property="og:image" content="([^"]+)">', html).group(1)
    assert url.startswith('https://gagyebbuu.vercel.app/static/og-image.png?v='), url
    assert re.search(r'\?v=[0-9a-f]{8}$', url), url
    assert '<meta property="og:image:width" content="1200">' in html
    assert '<meta property="og:image:height" content="630">' in html
    assert '<meta property="og:image:type" content="image/png">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    assert f'<meta name="twitter:image" content="{url}">' in html
    assert '<meta name="twitter:title"' in html
    # 로그인 화면(base.html 상속)도 같은 태그를 쓴다
    login_html = c.c.get('/login').get_data(as_text=True)
    assert f'<meta property="og:image" content="{url}">' in login_html
    assert '<meta name="twitter:card" content="summary_large_image">' in login_html


def test_og_tags_on_bootstrap_for_logged_out_visitors(app):
    """비로그인 첫 진입(초대 링크 포함)에 그려지는 bootstrap.html 도 같은 OG 이미지를 가리킨다."""
    res = app.test_client().get('/')
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert '<meta property="og:image" content="https://gagyebbuu.vercel.app/static/og-image.png?v=' in html
    assert '<meta property="og:image:width" content="1200">' in html
    assert '<meta property="og:image:height" content="630">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    assert '<meta name="twitter:image" content="https://gagyebbuu.vercel.app/static/og-image.png?v=' in html


def test_og_image_is_1200x630_png(make_ledger, client_for):
    import struct
    _, (chulsoo, _), _ = make_ledger()
    res = client_for(chulsoo).c.get('/static/og-image.png')
    assert res.status_code == 200
    assert res.mimetype == 'image/png'
    data = res.get_data()
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    width, height = struct.unpack('>II', data[16:24])
    assert (width, height) == (1200, 630)


def test_service_worker_serves_css_and_js_network_first(make_ledger, client_for):
    """sw.js: 캐시를 갈아치우고(v14), CSS·JS·txsuggest 는 네트워크 우선으로 서빙한다.
    이미지·아이콘·vendor 라이브러리는 기존처럼 캐시 우선."""
    _, (chulsoo, _), _ = make_ledger()
    sw = client_for(chulsoo).get('/sw.js').get_data(as_text=True)

    assert "CACHE_NAME = 'gagye-bbu-cache-v14'" in sw

    prefix_at = sw.index('const NETWORK_FIRST_PREFIXES')
    prefixes = sw[prefix_at:sw.index('];', prefix_at)]
    assert "'/static/css/'" in prefixes and "'/static/js/'" in prefixes
    assert 'vendor' not in prefixes and 'icon' not in prefixes
    files_at = sw.index('const NETWORK_FIRST_FILES')
    assert "'/static/txsuggest.js'" in sw[files_at:sw.index('];', files_at)]

    # 네트워크 우선 분기: fetch 를 먼저 시도하고, 캐시는 실패했을 때만 본다
    branch_at = sw.index('if (isNetworkFirstAsset(path))')
    branch = sw[branch_at:branch_at + 1200]
    assert 0 <= branch.index('await fetch(request)') < branch.index('cache.match(')
    # ?v= 가 붙은 요청도 오프라인일 때 같은 파일로 찾도록 버전을 뺀 키를 쓴다
    assert 'cacheKey' in branch and 'cache.match(cacheKey)' in branch
    # 미리 받는 목록에는 버전 없는 경로가 들어 있다
    assert "'/static/js/pages/mypage.js'" in sw and '?v=' not in sw[sw.index('const PRECACHE'):sw.index('];', sw.index('const PRECACHE'))]


def test_prompt_copy_fallback_is_pwa_ready(make_ledger, client_for):
    """프롬프트 복사: 버튼이 마운트 전에 눌러도 동작하고, 모바일 PWA 에서 execCommand 폴백이 안정적으로 선택된다."""
    _, (chulsoo, _), _ = make_ledger()
    js = client_for(chulsoo).get('/static/js/pages/mypage.js').get_data(as_text=True)

    # 화면 등록보다 먼저 window.copyAIPrompt 를 준비한다 (onclick 이 먼저 눌러도 무반응이 아니게)
    assert js.index('window.copyAIPrompt') < js.index("registerPage('mypage'")

    for snippet in ["ta.readOnly = true",
                    "ta.style.position = 'fixed'", "ta.style.top = '0'", "ta.style.left = '0'",
                    "ta.style.opacity = '0'", "ta.style.fontSize = '16px'",
                    "ta.focus({ preventScroll: true })", "ta.select()",
                    "ta.setSelectionRange(0, text.length)", "document.execCommand('copy')"]:
        assert snippet in js, snippet
    # 폴백은 클립보드 API 가 거부됐을 때만, 그리고 임시 입력칸은 항상 치운다
    assert js.index('navigator.clipboard.writeText(text)') < js.index("document.createElement('textarea')")
    assert 'ta.remove()' in js


# ---------------------------------------------------------------- 기타

def test_push_failure_does_not_break_saving(monkeypatch, make_ledger, client_for):
    import config
    import blueprints.push as push
    from models import PushSubscription
    _, (chulsoo, younghee), _ = make_ledger()
    db.session.add(PushSubscription(user_id=younghee.id, endpoint='https://push.example/1', p256dh='p', auth='a'))
    db.session.commit()
    monkeypatch.setattr(config, 'VAPID_PRIVATE_KEY', 'dummy')

    def boom(**kw):
        raise RuntimeError('push server down')
    monkeypatch.setattr(push, 'webpush', boom)
    assert add_tx(client_for(chulsoo)).status_code == 200
    assert Transaction.query.count() == 1


def test_push_subscribe_validation(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    assert c.post('/api/push/subscribe', json={'endpoint': 'x' * 600, 'keys': {'p256dh': 'a', 'auth': 'b'}}).status_code == 400
    assert c.post('/api/push/subscribe', data='not json').status_code == 400
    assert c.post('/api/push/subscribe', json={'endpoint': 'https://e', 'keys': {'p256dh': 'a', 'auth': 'b'}}).status_code == 200


def test_pages_render_and_security_headers(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c)
    tx = Transaction.query.one()
    for url in ['/home', '/calendar', '/transactions', '/settings', '/mypage',
                '/mypage?msg=imported&imported=3&skipped_dup=1', f'/transaction/{tx.id}/edit']:
        res = c.get(url)
        assert res.status_code == 200, url
        assert res.headers['X-Content-Type-Options'] == 'nosniff'


def test_edit_page_rejects_external_next_url(make_ledger, client_for):
    _, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    add_tx(c)
    tx = Transaction.query.one()
    html = c.get(f'/transaction/{tx.id}/edit?next=javascript:alert(1)').get_data(as_text=True)
    assert 'href="javascript' not in html and 'value="javascript' not in html
    form = {'tx_type': '지출', 'amount': '1', 'transactor': '철수', 'title': 'a', 'date': '2026-09-15',
            'time': '12:00', 'next': '//evil.example'}
    assert c.post(f'/transaction/{tx.id}/edit', data=form).get_json()['redirect'] == '/transactions'


def test_user_text_is_escaped_in_server_rendered_pages(make_ledger, client_for):
    ledger, (chulsoo, _), _ = make_ledger()
    c = client_for(chulsoo)
    payload = '<img src=x onerror=alert(1)>'
    c.post('/api/category/add', json={'name': payload})
    c.post('/update_ledger_name', data={'name': payload, 'ajax': '1'})
    for url in ['/settings', '/mypage', '/transactions', '/home']:
        assert payload not in c.get(url).get_data(as_text=True), url
