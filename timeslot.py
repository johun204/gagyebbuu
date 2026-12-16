"""하루를 아침·점심·저녁·밤 네 구간으로 나눈다.

등록 화면은 정확한 시각(HH:MM) 대신 이 네 버튼 중 하나를 필수로 고르게 하고,
저장은 지금처럼 시각(Transaction.datetime_val)으로 한다. 버튼을 고르면 그 구간의
대표 시각이 들어가고, 예전에 등록된 내역은 저장된 시각을 바꾸지 않은 채 그 시각이
속한 구간을 선택된 것으로 보여준다.

구간 경계는 분석 탭의 시간대 집계(analytics.time_of_day)와 같아야 한다. 같은 내역이
등록 화면과 분석 화면에서 다른 시간대로 보이면 안 되므로 경계는 여기 한 곳에서만 정한다.
(밤은 자정을 넘어 다음 날 05시까지다.)
"""

SLOTS = (
    {'key': 'morning', 'label': '아침', 'start': 5, 'end': 11, 'time': '09:00', 'range': '05–11시'},
    {'key': 'afternoon', 'label': '점심', 'start': 11, 'end': 17, 'time': '12:00', 'range': '11–17시'},
    {'key': 'evening', 'label': '저녁', 'start': 17, 'end': 22, 'time': '18:00', 'range': '17–22시'},
    {'key': 'night', 'label': '밤', 'start': 22, 'end': 5, 'time': '22:00', 'range': '22–05시'},
)

LABELS = tuple(s['label'] for s in SLOTS)
# 버튼 라벨 -> 저장할 대표 시각 ('HH:MM')
CANONICAL_TIME = {s['label']: s['time'] for s in SLOTS}

_BY_LABEL = {s['label']: s for s in SLOTS}
_BY_KEY = {s['key']: s for s in SLOTS}
# start < end 인 구간은 그 사이, 자정을 넘는 구간(밤)은 뒤집어서 본다
_SPANS = tuple((s, s['start'], s['end']) for s in SLOTS)


def slot_for_hour(hour):
    """그 시(hour)가 속한 구간 dict. 0~23 밖의 값은 24로 나눈 나머지로 본다."""
    h = int(hour) % 24
    for slot, start, end in _SPANS:
        if (start <= h < end) if start < end else (h >= start or h < end):
            return slot
    return _BY_LABEL['밤']  # 위 조건이 0~23을 모두 덮으므로 닿지 않는다


def slot_key(hour):
    """그 시가 속한 구간의 key (분석 탭의 time_of_day 구간 키)."""
    return slot_for_hour(hour)['key']


def label_of(dt):
    """시각(datetime)이 속한 구간 라벨. 값이 없으면 빈 문자열."""
    return slot_for_hour(dt.hour)['label'] if dt is not None else ''


def normalize(value):
    """화면에서 온 구간 값(라벨 '아침' 또는 key 'morning') -> 라벨. 모르는 값이면 None."""
    v = (value or '').strip()
    if v in _BY_LABEL:
        return v
    slot = _BY_KEY.get(v.lower())
    return slot['label'] if slot else None


def canonical_time(label):
    """구간 라벨 -> 그 구간의 대표 시각 'HH:MM'. 모르는 값이면 None."""
    return CANONICAL_TIME.get(normalize(label) or '')


def in_slot(dt, label):
    """dt 의 시각이 그 구간 안인가. 저장돼 있던 시각을 그대로 쓸지 판단할 때 쓴다."""
    return dt is not None and bool(normalize(label)) and label_of(dt) == normalize(label)
