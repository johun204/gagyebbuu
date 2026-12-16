import hashlib
import os
import time
from pathlib import Path

# Vercel 등 서버리스 환경에서 한국 시간대(KST)로 시스템 시간 강제 설정
os.environ['TZ'] = 'Asia/Seoul'
if hasattr(time, 'tzset'):
    time.tzset()

import jwt
from flask import Flask, request, jsonify, render_template
from sqlalchemy.pool import NullPool

import config
import timeslot
from models import db, User, Ledger
from helpers import wants_json, norm_color

_DB_URI = config.get_database_uri()
_IS_SQLITE = _DB_URI.startswith('sqlite')
# Vercel/AWS Lambda 같은 서버리스는 함수 인스턴스마다 프로세스가 뜨고 사라진다
_IS_SERVERLESS = bool(os.environ.get('VERCEL') or os.environ.get('AWS_LAMBDA_FUNCTION_NAME') or os.environ.get('AWS_REGION'))

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

app.config['SQLALCHEMY_DATABASE_URI'] = _DB_URI
# 서버리스 함수가 재사용될 때 Neon 쪽에서 이미 끊긴 커넥션을 그대로 쓰다가
# "SSL connection has been closed unexpectedly" 로 죽는 문제 방지 (사용 전 핑 체크 후 재연결).
# 함수 인스턴스가 늘 커넥션을 잡고 있으면 Neon 한도를 금방 소진하므로 서버리스에서는 NullPool(요청당 1개),
# 아니라면 오래된 커넥션을 돌려쓰지 않도록 pool_recycle 을 둔다.
_engine_options = {'pool_pre_ping': True}
if not _IS_SQLITE:
    if _IS_SERVERLESS:
        _engine_options.update({'poolclass': NullPool, 'connect_args': {'connect_timeout': 5}})
    else:
        _engine_options.update({'pool_recycle': 300, 'pool_size': 5, 'max_overflow': 5})
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = _engine_options
# CSV 불러오기 등 업로드 최대 크기 (서버리스 메모리 보호)
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024
db.init_app(app)
# 템플릿에서 저장된 색을 현재 팔레트 색으로 바꿔 쓰기: {{ user.color | palette }}
app.jinja_env.filters['palette'] = norm_color


def _static_asset_version():
    """static/ 의 CSS·JS 내용으로 짧은 버전 문자열을 만든다.

    설치된 PWA 는 서비스워커(gagye-bbu-cache)가 /static/ 을 캐시에서 먼저 돌려준다.
    그래서 배포 직후에는 HTML 만 새 버전이고 CSS/JS 는 옛 캐시가 실행돼 화면이 깨졌다
    (프롬프트 미리보기 스타일이 빠지고 옛 mypage.js 가 돌던 문제).
    base.html 이 이 값을 붙여 /static/css/app.css?v=... 처럼 **새 주소**로 불러오면,
    캐시에 옛 주소의 파일만 있으므로 브라우저가 새 파일을 받아 온다.
    파일이 하나라도 바뀌면 값이 달라지고, 서버리스 콜드스타트마다 다시 계산한다.
    """
    root = Path(app.static_folder)
    targets = [root / 'css' / 'app.css', root / 'txsuggest.js']
    targets += sorted((root / 'js').rglob('*.js'))
    digest = hashlib.sha256()
    for path in targets:
        try:
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
        except OSError:
            continue
    return digest.hexdigest()[:10]


# 템플릿에서는 {{ asset_v }} 로 쓴다 (static/js/router.js 등이 캐시에 남아도 버전이 어긋나지 않게)
ASSET_VER = _static_asset_version()

# 링크 미리보기(OG·Twitter) 카드 이미지 — 1200x630 PNG.
# 주소는 항상 운영 도메인으로 고정한다. 미리보기 봇이 배포 미리보기 주소나 localhost 로
# 열린 페이지에서도 이미지를 받아 갈 수 있어야 하고, 이미지를 바꾸면 ?v= 해시가 달라져
# 카카오톡·X 등에 남은 옛 썸네일 캐시를 피할 수 있다.
OG_IMAGE_PATH = Path(app.static_folder) / 'og-image.png'
try:
    OG_IMAGE_VER = hashlib.sha256(OG_IMAGE_PATH.read_bytes()).hexdigest()[:8]
except OSError:
    OG_IMAGE_VER = '1'
OG_IMAGE_URL = f'https://gagyebbuu.vercel.app/static/og-image.png?v={OG_IMAGE_VER}'

# 스키마는 모델/마이그레이션으로 관리한다. 예전에는 import 시점에 db.create_all() 을 불러서
# 운영 DB에 테이블 확인 질의가 콜드스타트마다 나가고 DB가 잠깐 흔들리면 모든 요청이 죽었다.
# 이제는 로컬 sqlite 개발에서만 만든다 (운영 스키마는 migrate.py / Alembic).
if _IS_SQLITE and not _IS_SERVERLESS:
    with app.app_context():
        db.create_all()

from blueprints.auth import auth_bp
from blueprints.home import home_bp
from blueprints.calendar_routes import calendar_bp
from blueprints.transactions import transactions_bp
from blueprints.settings import settings_bp
from blueprints.push import push_bp
from blueprints.notifications import notifications_bp, badge_counts

app.register_blueprint(auth_bp)
app.register_blueprint(home_bp)
app.register_blueprint(calendar_bp)
app.register_blueprint(transactions_bp)
app.register_blueprint(settings_bp)
app.register_blueprint(push_bp)
app.register_blueprint(notifications_bp)

@app.route('/sw.js')
def serve_sw():
    return app.send_static_file('sw.js')


# 안드로이드 앱(TWA)이 이 사이트의 주인임을 크롬에 증명하는 파일. 확인되면 앱이 주소창 없이 열리고
# 웹 푸시 알림이 앱 이름/아이콘으로 표시된다. 지문은 앱 릴리스 서명 키(gagyebbuu-release.jks)의 SHA-256.
ANDROID_PACKAGE = 'com.johun.gagyebbuu'
ANDROID_CERT_SHA256 = '8F:E9:90:CF:F2:4F:E2:73:3A:88:5D:76:D7:A6:EF:2D:D0:29:60:07:9F:B8:A1:E0:51:35:7B:CB:19:0A:B5:BA'


@app.route('/.well-known/assetlinks.json')
def asset_links():
    return jsonify([{
        'relation': ['delegate_permission/common.handle_all_urls'],
        'target': {'namespace': 'android_app', 'package_name': ANDROID_PACKAGE,
                   'sha256_cert_fingerprints': [ANDROID_CERT_SHA256]},
    }])


@app.context_processor
def inject_user():
    user_id = getattr(request, 'user_id', None)
    has_ledger = False
    badge = None
    if user_id:
        try:
            user = db.session.get(User, user_id)
            if user and user.ledger_id:
                has_ledger = True
                unread, detected = badge_counts(user.id)
                badge = {'unread': unread, 'detected': detected}
        except Exception:
            pass
    # 내역 등록 시트의 시간대 버튼(아침·점심·저녁): 라벨과 대표 시각은 timeslot.py 한 곳에서 온다
    return dict(current_user_id=user_id, has_ledger=has_ledger, notif_badge=badge, asset_v=ASSET_VER,
                og_image_url=OG_IMAGE_URL, tx_slots=timeslot.SLOTS)


@app.after_request
def set_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()')
    # HSTS 는 https 에서만 의미가 있다 (로컬 http 개발에서 붙으면 브라우저가 기억해 버린다)
    if request.is_secure:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
    return response


@app.before_request
def require_login():
    public_endpoints = ['auth.login', 'auth.kakao_callback', 'static', 'serve_sw', 'auth.logout', 'asset_links']
    if request.endpoint in public_endpoints:
        return

    auth_header = request.headers.get('Authorization')
    if auth_header and auth_header.startswith('Bearer '):
        token = auth_header.split(' ')[1]
        try:
            payload = jwt.decode(token, app.secret_key, algorithms=['HS256'])
            request.user_id = payload['user_id']
            return
        except Exception:
            pass

    if wants_json():
        return jsonify({'error': 'Unauthorized'}), 401

    og_title = '가계쀼 - 공유 가계부'
    og_desc = '부부가 함께 쓰는 귀여운 가계부, 수입과 지출을 쉽고 투명하게 관리해보세요.'

    if request.path.startswith('/invite/'):
        hash_val = request.path.split('/')[-1]
        ledger = Ledger.query.filter_by(invite_hash=hash_val).first()
        if ledger:
            og_title = f"[{ledger.name}] 가계부에 초대되었습니다."
            og_desc = "링크를 눌러 공유 가계부에 참여해보세요!"

    return render_template('bootstrap.html', og_title=og_title, og_desc=og_desc)


@app.errorhandler(413)
def payload_too_large(e):
    return jsonify({'success': False, 'error': '파일이 너무 큽니다. (최대 5MB)'}), 413


@app.errorhandler(500)
def internal_server_error(e):
    if wants_json():
        return jsonify({'error': '서버 지연이 발생했습니다. 다시 시도해주세요.'}), 500
    return "<h2 style='text-align:center; margin-top:50px;'>서버 접속이 원활하지 않습니다.<br>새로고침을 눌러주세요.</h2>", 500


if __name__ == '__main__':
    app.run(host='0.0.0.0', debug=False)
