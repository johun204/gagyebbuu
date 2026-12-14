"""한국 시간(KST) 기준 시각 도우미.

이 앱은 DB에 시간대 없는(naive) KST 시각을 저장한다. 예전에는 app.py 가 import 시점에
`os.environ['TZ']='Asia/Seoul'` 를 걸어 두는 부작용에만 기대고 있어서, 그 초기화를 거치지 않는
스크립트·테스트는 UTC 로 돌았다. 여기서 한곳에 모아 두고 앱 코드는 이 함수만 쓴다.
(장기적으로는 DB에 UTC 를 저장하고 화면에서 바꾸는 것이 맞다 — 마이그레이션 1회가 필요하다.)
"""
from datetime import datetime
from zoneinfo import ZoneInfo

KST = ZoneInfo('Asia/Seoul')


def kst_now():
    """지금 시각을 저장 방식(naive KST)으로 돌려준다."""
    return datetime.now(KST).replace(tzinfo=None)


def to_kst(dt):
    """시간대가 있는 시각을 naive KST 로. 이미 naive 면 그대로 둔다."""
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(KST).replace(tzinfo=None)


def from_timestamp(ts):
    """유닉스 타임스탬프(초)를 naive KST 로."""
    return datetime.fromtimestamp(ts, KST).replace(tzinfo=None)


def from_timestamp_ms(ms):
    """유닉스 타임스탬프(밀리초, 안드로이드 앱이 보내는 값)를 naive KST 로."""
    return from_timestamp(ms / 1000)


def month_range(year, month):
    """그 달의 [시작, 다음 달 시작) 범위."""
    start = datetime(year, month, 1)
    end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
    return start, end
