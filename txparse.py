"""기기 알림(문자/카드앱/은행앱/알림톡 등) 문구에서 입출금 내역을 뽑아낸다.

안드로이드 앱 1.3 부터는 같은 규칙을 옮긴 TxParser.kt 로 기기에서 해석하고 거래인 알림만 보낸다.
여기는 알림 원문을 보내는 그 전 버전 앱을 위해 남아 있다. 규칙을 고칠 때는 두 곳을 함께 고치고,
`python tests/app_parser_cases.py` 로 앱 테스트용 기대값(txparse_cases.json)을 다시 만든다.
특정 앱 전용 규칙 없이 흔한 형태만으로 판단한다.
  - '항목 : 값' 형태(알림톡): 승인금액/가맹점명/거래일시/거래구분 등
  - 한 줄/여러 줄 카드·은행 문자: 금액+'원', '₩12,000', '입금 50,000', 'MM/DD HH:MM', 마스킹된 이름 등
  - 문장형 앱 알림: '스타벅스에서 12,000원 결제', '홍길동님이 5만원을 보냈어요' 등
금액을 원화로 알 수 없는 해외 결제는 amount=0 으로 돌려주고(사용자가 금액 입력), 제목에 통화를 남긴다.
"""
import re
import unicodedata
from datetime import datetime, timedelta

MAX_RAW_LEN = 1000
MAX_TITLE_LEN = 100

_NUM = r'\d{1,3}(?:,\d{3})+|\d+'
_KRW = re.compile(rf'(?:₩|KRW|원화)\s*({_NUM})|({_NUM})\s*원(?!화)')
_FOREIGN = re.compile(r'(USD|JPY|EUR|CNY|GBP|HKD|SGD|AUD|CAD|THB|VND|PHP|TWD|CHF|US\$|\$|€|£|¥)\s*(\d[\d,]*(?:\.\d+)?)'
                      r'|(\d[\d,]*(?:\.\d+)?)\s*(USD|JPY|EUR|CNY|GBP|HKD|SGD|AUD|CAD|THB|VND|PHP|TWD|CHF|달러|엔|유로|위안)')
# 원 표기가 없는 은행 문자: '입금 50,000', '출금\n50,000', '금액:50,000'
_BARE_AFTER_KEYWORD = re.compile(rf'(?:입금|출금|이체|결제|승인|지급|인출|송금|금액)\s*:?\s*(?<![\d-])({_NUM})(?![\d,]*\s*원)(?![-/:.*\d])')

# 금액 바로 앞/뒤에 이런 말이 있으면 거래 금액이 아니다
_EXCLUDE_BEFORE = re.compile(r'(누적|잔액|잔여|잔고|한도|가능|포인트|적립|합계|총액|수수료|예정|청구|최대|최소|할인|이용가능|사용가능)[^\n\d]{0,4}$')
_EXCLUDE_AFTER = re.compile(r'^\s*(적립|할인|포인트|이상|이하|한도|수수료)')
# 수수료를 금액에서 빼다 보면 '출금 1,000원 수수료 500원' 처럼 진짜 금액까지 사라진다.
# 그럴 때만 수수료 규칙을 풀고 다시 고른다.
_EXCLUDE_AFTER_RELAXED = re.compile(r'^\s*(적립|할인|포인트|이상|이하|한도)')

_TX_WORDS = re.compile(r'승인|결제|출금|입금|사용|이체|송금|보냈|받았|들어왔|환불|취소|납부|지급|인출|캐시백|급여|이자|구매|충전')
_INCOME_WORDS = re.compile(r'입금(?!자|처|예정)|받았|받은|들어왔|들어옴|환불|캐시백|급여|이자|수령|입금됨|충전')
_EXPENSE_WORDS = re.compile(r'승인|결제|출금|사용|보냈|보낸|송금|납부|자동이체|이체|지급|인출|구매')
_CARD_HINT = re.compile(r'카드|체크')
_CLOCK = re.compile(r'(?<!\d)\d{1,2}:\d{2}(?!\d)')
_REFUND = re.compile(r'취소|환불')
# '취소 불가', '취소 수수료 안내' 처럼 거래가 아니라 안내인 문구. 본문에 이것이 있으면 환불로 보지 않는다.
_CANCEL_NOTICE = re.compile(r'취소\s*(?:불가|수수료|요청|접수|안내)|수수료\s*(?:안내|부과)')
_REJECT = re.compile(r'\(광고\)|\[광고\]|^광고|승인\s*거절|거절|예정|명세서|인증\s*번호|OTP|결제일\s*안내|미납|연체|이벤트|혜택\s*안내|실패')

# '항목 : 값' 줄
_KV_LINE = re.compile(r'^\s*[\[(<]?\s*([가-힣A-Za-z][가-힣A-Za-z ]{0,11}?)\s*[\])>]?\s*[:=]\s*(.+?)\s*$')
_KV_AMOUNT = ('금액', '결제액', '출금액', '입금액', '이용액', '승인액', '거래액', '송금액', '이체액',
             '취소금액', '환불금액', '환불예정금액')
_KV_AMOUNT_NOT = ('누적', '잔액', '한도', '가능', '예정', '포인트', '합계', '총', '수수료', '청구')
_KV_MERCHANT = ('가맹점', '사용처', '이용처', '상호', '결제처', '거래처', '상점', '받는분', '받는사람', '보낸분',
                '보낸사람', '입금자', '출금처', '송금인', '수취인', '적요', '내용', '이용내역', '사용내역', '판매자', '업체')
_KV_DATETIME = ('일시', '일자', '시간', '날짜', '시각')
_KV_TYPE = ('거래구분', '구분', '거래종류', '거래유형', '유형', '종류')

# 날짜/시간
_DT_PATTERNS = [
    re.compile(r'(?P<y>20\d{2})\s*[./-]\s*(?P<mo>\d{1,2})\s*[./-]\s*(?P<d>\d{1,2})\.?(?:\s*\([^)]*\))?[\s,]*(?P<h>\d{1,2}):(?P<mi>\d{2})'),
    re.compile(r'(?<![\d.,])(?P<mo>\d{1,2})[./-](?P<d>\d{1,2})(?:\s*\([^)]*\))?[\s,]*(?P<h>\d{1,2}):(?P<mi>\d{2})'),
    re.compile(r'(?:(?P<y>20\d{2})년\s*)?(?P<mo>\d{1,2})월\s*(?P<d>\d{1,2})일(?:\s*\([^)]*\))?\s*(?:(?P<ap>오전|오후)\s*)?(?P<h>\d{1,2})(?:시|:)\s*(?:(?P<mi>\d{1,2})분?)?'),
    re.compile(r'(?P<y>20\d{2})\s*[./-]\s*(?P<mo>\d{1,2})\s*[./-]\s*(?P<d>\d{1,2})'),
    re.compile(r'(?:(?P<y>20\d{2})년\s*)?(?P<mo>\d{1,2})월\s*(?P<d>\d{1,2})일'),
    re.compile(r'(?<![\d.,/])(?P<mo>\d{1,2})/(?P<d>\d{1,2})(?![\d/])'),
    re.compile(r'(?<![\d:])(?:(?P<ap>오전|오후)\s*)?(?P<h>\d{1,2}):(?P<mi>\d{2})(?::\d{2})?(?![\d:])'),
]

# 가맹점(상대방) 후보에서 지울 것들. 지운 자리에서 조각을 나눈다.
_NOISE_PATTERNS = [
    re.compile(r'\[[^\]]*\]'),                            # [Web발신], [KB]
    re.compile(rf'(?:누적|잔액|잔여|잔고|한도|가능|포인트|적립|합계|총액|수수료)\s*:?\s*(?:₩|KRW)?\s*[-+]?(?:{_NUM})\s*원?'),  # 잔액-5,202,047 (마이너스통장)
    _FOREIGN,
    re.compile(rf'(?:₩|KRW|원화)\s*(?:{_NUM})|(?:{_NUM})\s*원'),
    re.compile(r'(?:20\d{2}\s*[./-]\s*)?\d{1,2}\s*[./-]\s*\d{1,2}(?:\s*\d{1,2}:\d{2}(?::\d{2})?)?'),
    re.compile(r'(?:20\d{2}년\s*)?\d{1,2}월\s*\d{1,2}일|(?:오전|오후)?\s*\d{1,2}시(?:\s*\d{1,2}분)?|\d{1,2}:\d{2}(?::\d{2})?'),
    re.compile(r'\S*\*\S*'),                              # 홍*동, 123-***-456, 1*2*
    re.compile(r'[→←▶▷►]|->|<-|\|'),
    re.compile(r'(?<![\w])[\d-]{4,}(?![\w])'),            # 계좌/카드 번호
    re.compile(r'https?://\S+'),                           # 결제 안내에 붙는 링크
    re.compile(r'\S+\.(?:me|ly|kr|com|net)/\S*'),          # http 없이 오는 짧은 링크(naver.me/PayC)
    re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+'),               # 이메일
    re.compile(r'\d+\s*~\s*\d+\s*일'),                     # '3~7일 소요'
    re.compile(r'영업일'),                                  # '영업일 기준 3일'
]
_NOISE_WORDS = {
    '승인', '결제', '일시불', '입금', '출금', '이체', '사용', '취소', '승인취소', '결제취소', '환불', '지급', '거절',
    '누적', '잔액', '원', '을', '를', '이', '가', '은', '는', '에서', '으로', '로', '님', '금액', '알림', '내역', '안내',
    'Web발신', 'web발신', '해외', '국내', '건', '완료', '결제완료', '승인완료', '출금완료', '입금완료', '송금완료',
    '이용', '거래', '총', '내', '통장', '계좌', '입출금', '입출금통장', '고객님', '회원님', '본인', '가족', '개인', '법인',
    '신용', '체크', '할부', '무이자', '승인안내', '결제안내', '이용안내', '거래안내', '입출금알림', '결제알림', '승인알림',
    '자동이체', '송금', '받기', '보내기', '충전', '출금예정', '타행', '당행', '이체입금', '이체출금', '전자금융', '인터넷', '모바일',
    '적립', '보낸', '받은', '돈', '돈이', '돈을', '들어온', '결제한', '사용한', '이용한', '보낸돈', '받은돈',
    'ATM', 'CD', '해외승인', '해외결제', '체크승인', '신용승인', '정상', '처리', '접수', '사용금액', '결제금액', '승인금액',
    # 안내 상투어 (제목이 아니라 설명이므로 가맹점명으로 쓰지 않는다)
    '소요', '이내', '예정', '불가', '전체취소', '부분취소', '자세히', '보기', '링크', '수수료', '부과',
}
# 카드사/은행/간편결제 이름 (정확히 이 낱말일 때만 지운다)
_BRAND_WORDS = {
    '신한', 'KB', '국민', 'KB국민', '우리', '하나', '농협', 'NH', 'NH농협', 'IBK', '기업', 'SC', 'SC제일', '씨티', '새마을',
    '새마을금고', 'MG', '우체국', '신협', '수협', '산업', 'KDB', '광주', '전북', '경남', '부산', '대구', '제주', 'BNK', 'DGB',
    '삼성', '현대', '롯데', 'BC', '비씨', '토스', 'toss', 'Toss', '카카오페이', '네이버페이', 'Npay', 'N페이', '페이코', 'PAYCO',
    '삼성페이', '토스페이', '애플페이', '제로페이', '페이북', 'SOL', 'KB Pay', 'KBPay', '스마일페이', 'SSGPAY', 'SSG페이',
    '카카오뱅크', '토스뱅크', '케이뱅크', '하나머니', '카카오페이머니', '네이버페이머니', '페이머니', '머니',
}
_VERB_TAIL = re.compile(r'(습니다|니다|어요|아요|해요|돼요|세요|었음|됨)[.!~?]*$')
_KIND_WORD = re.compile(r'^\S{1,6}(?:입금|출금)$')  # 은행 문자의 거래 종류: FBS출금, 전자금융입금, ATM출금
_HALBU = re.compile(r'^(?:할부)?\d*개월$|^할부\S*$')
_COUNTERPARTY = re.compile(r'^(.+?)님(?:이|께서|으로부터|에게서)$')   # 보낸 사람: 홍길동님이
_RECIPIENT = re.compile(r'^(.+?)님(?:에게|께)$')                     # 받는 사람: 홍길동님에게
_SALUTATION = re.compile(r'^.+님[,!.]*$|^.+고객님')                   # 홍길동님, (인사말)
_CORP = re.compile(r'\(주\)|㈜|주식회사|\(유\)|유한회사')
# 조사만 붙은 낱말은 떼고 본다 ('환불은' -> '환불', '주문취소가' -> '주문취소')
_PARTICLE_TAIL = re.compile(r'(은|는|이|가|을|를|도|만|과|와)$')
# 가맹점 이름으로 보기 어려운 형태
_MERCHANT_BAD = re.compile(r'://|@|www\.')
_MERCHANT_BAD_TAIL = re.compile(r'(?:일|소요|이내|예정|안내|불가|취소|환불|접수)$')
# '취소 수수료 2,000원' 처럼 취소에 붙는 수수료 금액
_CANCEL_FEE = re.compile(rf'수수료\s*:?\s*(?:₩|KRW)?\s*({_NUM})\s*원?')


def _normalize(title, text):
    full = '\n'.join(s for s in ((title or '').strip(), (text or '').strip()) if s)
    full = unicodedata.normalize('NFKC', full).replace('\r', '')
    full = re.sub(r'[​-‏‪-‮⁠⁦-⁩﻿]', '', full)
    full = re.sub(r'^[ \t]*[■□▶▷●○◆◇※•·\-*>]+[ \t]*', '', full, flags=re.M)  # 글머리표
    full = re.sub(r'[ \t ]+', ' ', full)
    full = re.sub(r'\n\s*\n+', '\n', full)
    return full.strip()[:MAX_RAW_LEN]


def _to_int(s):
    return int(s.replace(',', ''))


def _krw_in(s):
    m = _KRW.search(s)
    if m:
        return _to_int(m.group(1) or m.group(2))
    m = re.fullmatch(rf'\s*({_NUM})\s*', s)
    return _to_int(m.group(1)) if m else None


def _parse_kv(full):
    kv = {'amount': None, 'merchant': None, 'datetime': None, 'type': None}
    for line in full.split('\n'):
        m = _KV_LINE.match(line)
        if not m:
            continue
        key, value = m.group(1).replace(' ', ''), m.group(2).strip()
        if kv['amount'] is None and any(k in key for k in _KV_AMOUNT) and not any(k in key for k in _KV_AMOUNT_NOT):
            kv['amount'] = _krw_in(value)
        elif kv['merchant'] is None and any(k in key for k in _KV_MERCHANT):
            kv['merchant'] = value
        elif kv['datetime'] is None and any(k in key for k in _KV_DATETIME):
            kv['datetime'] = value
        elif kv['type'] is None and key in _KV_TYPE:
            kv['type'] = value
    return kv


def _amount_candidates(full, exclude_after=_EXCLUDE_AFTER):
    """(위치, 금액, 점수) 목록. 거래 단어(승인/결제/입금 등)와 붙어 있을수록 점수가 높다."""
    out = []
    for m in _KRW.finditer(full):
        out.append((m.start(), m.end(), _to_int(m.group(1) or m.group(2))))
    for m in _BARE_AFTER_KEYWORD.finditer(full):
        out.append((m.start(1), m.end(1), _to_int(m.group(1))))
    scored = []
    for start, end, n in out:
        line_start = full.rfind('\n', 0, start) + 1
        before = full[max(line_start, start - 12):start]
        after = full[end:end + 8]
        if n <= 0 or _EXCLUDE_BEFORE.search(before) or exclude_after.search(after):
            continue
        near = full[max(0, start - 8):end + 8]
        scored.append((start, n, 1 if _TX_WORDS.search(near) else 0))
    return scored


def _pick_amount(full):
    for exclude_after in (_EXCLUDE_AFTER, _EXCLUDE_AFTER_RELAXED):
        cands = _amount_candidates(full, exclude_after)
        if cands:
            best = max(cands, key=lambda c: (c[2], -c[0]))
            return best[1], best[0]
    return None, None


def _cancel_fee(full):
    """취소에 붙는 수수료 금액. '취소 수수료 2,000원', '결제취소 수수료 1,000원' 이면 그 수수료가 이번 거래 금액이다."""
    if not (_REFUND.search(full) and _CANCEL_NOTICE.search(full)):
        return None
    m = _CANCEL_FEE.search(full)
    return _to_int(m.group(1)) if m else None


def _refund_hit(full):
    """본문이 환불/취소된 거래인지. '취소 불가', '취소 수수료 안내' 같은 안내 문구는 환불이 아니다."""
    return bool(_REFUND.search(full)) and not _CANCEL_NOTICE.search(full)


def _pick_foreign(full):
    m = _FOREIGN.search(full)
    if not m:
        return None
    cur, num = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
    return f'{cur} {num}'


def _tx_type(full, kv_type, amount_pos):
    if kv_type:
        if _REFUND.search(kv_type):
            return '수입', True
        if _INCOME_WORDS.search(kv_type):
            return '수입', False
        if _EXPENSE_WORDS.search(kv_type):
            return '지출', False
    if _refund_hit(full):
        return '수입', True
    # 송금 문장: '홍길동님이 ... 보냈어요' = 받음, '홍길동님에게 ... 보냈어요' = 보냄
    if re.search(r'님(?:이|께서)\s.*(?:보냈|보내셨|송금했|입금했)', full):
        return '수입', False
    if re.search(r'님(?:에게|께)\s.*(?:보냈|송금|이체)', full):
        return '지출', False
    # 금액과 가장 가까운 입금/출금 단어로 판단 (동점이면 지출)
    pos = amount_pos if amount_pos is not None else 0
    dist = lambda rx: min((abs(m.start() - pos) for m in rx.finditer(full)), default=10 ** 6)
    return ('수입' if dist(_INCOME_WORDS) < dist(_EXPENSE_WORDS) else '지출'), False


def _valid_dt(y, mo, d, h, mi):
    try:
        return datetime(y, mo, d, h, mi)
    except ValueError:
        return None


def _pick_datetime(s, posted_at):
    for i, rx in enumerate(_DT_PATTERNS):
        for m in rx.finditer(s):
            g = m.groupdict()
            has_date = g.get('mo') is not None
            has_time = g.get('h') is not None
            y = int(g['y']) if g.get('y') else posted_at.year
            mo = int(g['mo']) if has_date else posted_at.month
            d = int(g['d']) if has_date else posted_at.day
            h = int(g['h']) if has_time else posted_at.hour
            mi = int(g['mi']) if has_time and g.get('mi') else (0 if has_time else posted_at.minute)
            if g.get('ap') == '오후' and h < 12:
                h += 12
            elif g.get('ap') == '오전' and h == 12:
                h = 0
            dt = _valid_dt(y, mo, d, h, mi)
            if not dt:
                continue
            if not g.get('y') and has_date and dt > posted_at + timedelta(days=1):
                dt = dt.replace(year=dt.year - 1)  # 1월 초에 받은 12월 31일 문자
            if not has_date and dt > posted_at + timedelta(minutes=5):
                dt -= timedelta(days=1)  # 자정 직후에 받은 전날 밤 결제
            return dt
    return posted_at


def _clean_merchant(s):
    s = _CORP.sub(' ', s or '')
    s = re.sub(r'\s+', ' ', s).strip(' ,.:;|/-')
    if re.fullmatch(r'\([^()]*\)', s):  # '(스타비해외)' 처럼 통째로 괄호에 싸인 경우
        s = s[1:-1].strip()
    return s[:MAX_TITLE_LEN]


def _clean_token(tok):
    tok = tok.strip(' ,.:;|/·-~!?"\'')
    if tok.count('(') != tok.count(')'):  # '카드입금(' 처럼 짝이 안 맞는 괄호
        tok = tok.strip('()')
    if not tok or re.fullmatch(r'[\d,.%]+', tok) or _KIND_WORD.match(tok):
        return ''
    if len(tok) > 2 and _PARTICLE_TAIL.search(tok):  # '환불은' -> '환불', '주문취소가' -> '주문취소'
        bare = _PARTICLE_TAIL.sub('', tok)
        if bare in _NOISE_WORDS or bare in _BRAND_WORDS or _MERCHANT_BAD_TAIL.search(bare):
            return ''
    if tok in _NOISE_WORDS or tok in _BRAND_WORDS or _VERB_TAIL.search(tok) or _HALBU.match(tok):
        return ''
    for rx in (_COUNTERPARTY, _RECIPIENT):
        m = rx.match(tok)
        if m:
            return m.group(1)
    if _SALUTATION.match(tok):
        return ''
    if len(tok) > 3:
        tok = re.sub(r'(에서|으로|에게|에서의)$', '', tok)
    tok = re.sub(r'(원|님)$', '', tok) if re.search(r'\d(원)$', tok) else tok
    return '' if tok in _NOISE_WORDS or tok in _BRAND_WORDS else tok


# 카드사/은행 낱말(신한카드1234승인, 토스뱅크 등)은 지우되 '카드대금', '통신요금' 같은 거래 내용은 남긴다
_ISSUER_TOKEN = re.compile(r'\S*(?:카드|은행|뱅크|뱅킹|BANK|Bank|bank|체크)\S*')
_KEEP_ISSUER = re.compile(r'대금|요금|수수료|보험|연회비|이자')


def _paren(m):
    # (1*2*), (일시불), (목) 같은 부가 정보는 지우고, '씨유(CU)' 처럼 상호의 일부인 괄호는 남긴다
    inner = m.group(1).strip()
    if not inner or re.search(r'[\d*]', inner) or re.fullmatch(r'[월화수목금토일]', inner) or _CORP.fullmatch(m.group(0)):
        return '\n'
    return m.group(0) if any(_clean_token(t) for t in inner.split()) else '\n'


def _fragments(s):
    s = re.sub(r'\(([^()\n]*)\)', _paren, s)
    for p in _NOISE_PATTERNS:
        s = p.sub('\n', s)
    s = _ISSUER_TOKEN.sub(lambda m: m.group(0) if _KEEP_ISSUER.search(m.group(0)) else '\n', s)
    frags = []
    for line in s.split('\n'):
        raw = line.split()
        words = [w for w in (_clean_token(t) for t in raw) if w]
        if words:
            frags.append((raw, words))
    return frags


def _valid_merchant(s):
    """가맹점(내용) 칸에 넣어도 되는 이름인지. 안내 문구·링크·주소가 섞였으면 False."""
    s = (s or '').strip()
    if not s or len(s) > 40 or s.count(' ') > 3:
        return False
    return not (_MERCHANT_BAD.search(s) or _MERCHANT_BAD_TAIL.search(s))


def _title_or_blank(s):
    """가맹점 후보를 다듬고, 이름으로 쓸 수 없으면 빈 문자열(화면은 '내용 없음'으로 보여준다)."""
    s = _clean_merchant(s)
    return s if _valid_merchant(s) else ''


def _pick_title(full, tx_type):
    # 1) 'A → B' 송금/이체: 들어온 돈이면 A(보낸 사람), 나간 돈이면 B(받는 쪽)
    for line in full.split('\n'):
        parts = re.split(r'→|->|▶|▷|►', line)
        if len(parts) == 2:
            side = parts[0] if tx_type == '수입' else parts[1]
            frags = _fragments(side)
            if frags:
                return _title_or_blank(' '.join(frags[-1][1]))
    # 2) 송금 문장의 상대방: '홍길동님이 보냈어요', '홍길동님에게 보냈어요'
    for tok in full.split():
        m = _COUNTERPARTY.match(tok.strip(' ,.')) or _RECIPIENT.match(tok.strip(' ,.'))
        if m and '*' not in m.group(1):
            return _title_or_blank(m.group(1))
    frags = _fragments(full)
    if not frags:
        return ''
    # 3) '스타벅스 강남점에서 12,000원 결제' 처럼 '~에서' 가 붙은 말
    for raw, _ in frags:
        for i, t in enumerate(raw):
            t = t.strip(' ,.')
            if len(t) > 2 and t.endswith('에서'):
                words = [w for w in (_clean_token(x) for x in raw[:i]) if w] + [t[:-2]]
                return _title_or_blank(' '.join(words))
    # 4) 카드/은행 문자는 대개 가맹점(상대방)이 맨 뒤에 온다
    return _title_or_blank(' '.join(frags[-1][1]))


def parse_notification(title, text, posted_at=None):
    """알림 제목/본문에서 {'tx_type','amount','title','datetime'} 을 뽑는다. 거래 알림이 아니면 None.
    원화 금액을 알 수 없는 해외 결제는 amount=0 (사용자가 금액을 입력)."""
    posted_at = posted_at or datetime.now()
    full = _normalize(title, text)
    # 거래 단어가 없어도 '₩4,800 | 이디야커피' 처럼 원화 기호가 붙은 금액이거나,
    # 'KB국민체크 9090 / 11/13 13:22 / 38,000원' 처럼 카드 이름과 시각이 함께 있으면 결제 알림으로 본다
    if not full or _REJECT.search(full) or not (_TX_WORDS.search(full) or re.search(r'₩\s*\d', full)
                                                or (_CARD_HINT.search(full) and _CLOCK.search(full))):
        return None

    kv = _parse_kv(full)
    amount, pos = (kv['amount'], None) if kv['amount'] else _pick_amount(full)
    foreign = None
    fee = _cancel_fee(full)  # 취소 수수료는 그 수수료가 이번 거래의 금액이다
    if fee is not None:
        amount, pos = fee, None
    elif amount is None:
        foreign = _pick_foreign(full)
        if not foreign:
            return None
        amount = 0

    tx_type, refund = _tx_type(full, kv['type'], pos)
    if fee is not None:
        tx_type, refund = '지출', False
    merchant = _clean_merchant(kv['merchant']) if kv['merchant'] else _pick_title(full, tx_type)
    if not _valid_merchant(merchant):
        merchant = ''
    if foreign:
        merchant = f'{merchant} ({foreign})'.strip() if merchant else f'해외결제 ({foreign})'
    if refund and merchant and not _REFUND.search(merchant):  # 이미 '취소'가 들어 있으면 두 번 붙이지 않는다
        merchant = f'{merchant} (취소)'
    dt = _pick_datetime(kv['datetime'], posted_at) if kv['datetime'] else None
    if dt is None or dt == posted_at:
        dt = _pick_datetime(full, posted_at)
    return {
        'tx_type': tx_type,
        'amount': amount,
        'title': merchant[:MAX_TITLE_LEN],
        'datetime': dt,
    }
