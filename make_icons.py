"""앱 아이콘 생성기 — 브랜드 아이콘 하나(assets/icon_pig_a.png)에서 모든 크기를 만든다.

아이콘: 로열 블루(#2563EB) 바탕 + 맞붙은 두 마리 흰 돼지저금통 + ₩ 동전.

  웹(static/)                  icon-512 · icon-192 · icon-180(iOS touch) · icon-32(파비콘) · badge-96(알림 배지)
  안드로이드(res/mipmap-*)     ic_launcher(레거시) · ic_launcher_round(원형) · ic_launcher_fg(적응형 전경)

    python make_icons.py

아이콘을 다시 만들 때는 assets/icon_pig_a.png 만 바꿔서 이 스크립트를 실행하면 된다.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'assets' / 'icon_pig_a.png'
BRAND = (37, 99, 235)          # #2563EB — CSS --brand 와 같은 값
RES = ROOT / 'android' / 'app' / 'src' / 'main' / 'res'
# 안드로이드 밀도별 레거시 아이콘 / 적응형 전경(108dp) 크기
DENSITIES = {'mdpi': 48, 'hdpi': 72, 'xhdpi': 96, 'xxhdpi': 144, 'xxxhdpi': 192}
FOREGROUND = {'mdpi': 108, 'hdpi': 162, 'xhdpi': 216, 'xxhdpi': 324, 'xxxhdpi': 432}


def _master():
    """원본을 RGB 배열로 읽어 배경색을 브랜드 색으로 맞추고, 모서리(검정) 마스크를 만든다."""
    a = np.asarray(Image.open(SRC).convert('RGB')).astype(np.int16)
    # 배경 로열 블루 표본 (가장자리 안쪽 네 곳)
    h, w, _ = a.shape
    samples = [a[10:40, w // 2 - 20:w // 2 + 20], a[h - 40:h - 10, w // 2 - 20:w // 2 + 20],
               a[h // 2 - 20:h // 2 + 20, 10:40], a[h // 2 - 20:h // 2 + 20, w - 40:w - 10]]
    bg = np.median(np.concatenate([s.reshape(-1, 3) for s in samples]), axis=0)
    # 배경과 거의 같은 색(안티에일리어싱 포함)은 정확히 브랜드 색으로
    near_bg = np.abs(a - bg).max(axis=2) < 26
    out = a.copy()
    out[near_bg] = BRAND
    # 모서리 바깥(검정)은 아이콘 영역이 아니다 → 알파 0
    lum = out.max(axis=2)
    alpha = np.clip((lum - 30) / 30.0, 0, 1)
    # 경계의 검은 기운이 남지 않게 아이콘 영역 밖은 브랜드 색으로 채운다
    out = np.where(alpha[:, :, None] < 0.5, np.array(BRAND, dtype=np.int16), out)
    return Image.fromarray(out.astype(np.uint8)), Image.fromarray((alpha * 255).astype(np.uint8))


def _rgba(img, alpha_img=None, size=None):
    rgba = img.convert('RGBA')
    if size:
        rgba = rgba.resize((size, size), Image.LANCZOS)
        alpha_img = alpha_img.resize((size, size), Image.LANCZOS)
    rgba.putalpha(alpha_img)
    return rgba


def _rounded(img, alpha, size):
    """모서리가 둥근(투명) 아이콘 — 파비콘처럼 배경 위에 얹히는 곳에 쓴다."""
    return _rgba(img, alpha).resize((size, size), Image.LANCZOS)


def _rounded_rect_mask(size, radius_ratio=0.22):
    """모서리가 둥근 사각형 마스크 (앱 아이콘 모양)."""
    from PIL import ImageDraw
    ss = 4
    big = Image.new('L', (size * ss, size * ss), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size * ss - 1, size * ss - 1),
                                          radius=int(size * ss * radius_ratio), fill=255)
    return big.resize((size, size), Image.LANCZOS)


def _circle(size):
    """원형 마스크 (4배 슈퍼샘플링으로 가장자리를 부드럽게)."""
    ss = 4
    big = Image.new('L', (size * ss, size * ss), 0)
    from PIL import ImageDraw
    ImageDraw.Draw(big).ellipse((0, 0, size * ss - 1, size * ss - 1), fill=255)
    return big.resize((size, size), Image.LANCZOS)


def build():
    full, alpha = _master()

    # ---- 웹 아이콘 ----
    web = ROOT / 'static'
    full.resize((512, 512), Image.LANCZOS).save(web / 'icon-512.png', optimize=True)
    full.resize((192, 192), Image.LANCZOS).save(web / 'icon-192.png', optimize=True)
    full.resize((180, 180), Image.LANCZOS).save(web / 'icon-180.png', optimize=True)
    # 파비콘(32px): 동전·반짝임까지 다 넣으면 뭉개져서, 두 마리 돼지로 프레임을 채운다
    w, h = full.size
    box = (int(w * 0.06), int(h * 0.38), int(w * 0.94), int(h * 0.86))
    fav = full.crop(box).resize((32, 32), Image.LANCZOS).convert('RGBA')
    fav_alpha = alpha.crop(box).resize((32, 32), Image.LANCZOS)
    fav.putalpha(Image.composite(fav_alpha, Image.new('L', (32, 32), 0), _rounded_rect_mask(32)))
    fav.save(web / 'icon-32.png', optimize=True)

    # 흰 그림(돼지·동전)만 남긴 알파 — 배지와 적응형 아이콘 전경에 함께 쓴다
    arr = np.asarray(full).astype(np.int16)
    white_alpha = np.clip((arr.min(axis=2) - 150) / 80.0, 0, 1)

    # 알림 배지: 안드로이드 상태 표시줄용 흰색 단색 실루엣(배경 투명).
    # 24dp 로 작게 그려지므로 두 마리를 다 넣으면 뭉개져서, 돼지 한 마리만 크게 쓴다.
    badge = Image.new('RGBA', full.size, (255, 255, 255, 0))
    badge.putalpha(Image.fromarray((white_alpha * 255).astype(np.uint8)))
    w, h = badge.size
    crop = badge.crop((int(w * 0.13), int(h * 0.40), int(w * 0.50), int(h * 0.84)))
    side = max(crop.size)
    square = Image.new('RGBA', (side, side), (255, 255, 255, 0))
    square.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2), crop)
    square.resize((96, 96), Image.LANCZOS).save(web / 'badge-96.png', optimize=True)

    # ---- 안드로이드 아이콘 ----
    for density, size in DENSITIES.items():
        folder = RES / f'mipmap-{density}'
        folder.mkdir(parents=True, exist_ok=True)
        full.resize((size, size), Image.LANCZOS).save(folder / 'ic_launcher.png', optimize=True)
        round_icon = _rgba(full, _circle(size), size)
        round_icon.save(folder / 'ic_launcher_round.png', optimize=True)

    # 적응형 아이콘 전경: 배경(로열 블루)은 XML 의 배경색이 칠하므로 흰 그림만 얹는다.
    #  (아이콘 둥근 모서리의 잔여 알파가 섞이지 않게 '흰색 그림'만 알파로 쓴다)
    art_layer = Image.new('RGBA', full.size, (255, 255, 255, 0))
    art_layer.putalpha(Image.fromarray((white_alpha * 255).astype(np.uint8)))
    for density, size in FOREGROUND.items():
        folder = RES / f'mipmap-{density}'
        folder.mkdir(parents=True, exist_ok=True)
        # 안전 영역(108dp 중 66dp) 안에 들어오게 92% 크기로 가운데
        art = art_layer.resize((int(size * 0.92), int(size * 0.92)), Image.LANCZOS)
        canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        canvas.paste(art, ((size - art.width) // 2, (size - art.height) // 2), art)
        canvas.save(folder / 'ic_launcher_fg.png', optimize=True)

    print('icons written: static/*.png, res/mipmap-*/ic_launcher*.png')


if __name__ == '__main__':
    build()
