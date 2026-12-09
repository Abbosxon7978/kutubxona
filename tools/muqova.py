#!/usr/bin/env python3
"""Kitob muqovasi generatori (to'q ko'k fon, oltin ramka, UTY logosi, QR).

Faqat nom va muallif kerak:
    python tools/muqova.py "Kitob nomi" "Muallif" --id K092

Natija (tools/chiqish/muqova/ ichida):
    K092.svg  - vektor asl nusxa
    K092.png  - chop etish uchun 2560x3840
    K092.jpg  - sayt uchun 600x900 (--saytga bo'lsa muqova/K092.jpg ga ham yoziladi)

Dizayn 2026-12-03 da tasdiqlangan muqovalar bilan bir xil (asl generator: yangi-muqova/manba/svg_gen.py).
Matn shriftsiz egri chiziqlarga aylanadi, shuning uchun SVG har qanday kompyuterda bir xil ko'rinadi.
Rasmga aylantirish uchun Playwright (Chromium) kerak: pip install playwright && playwright install chromium
"""
import argparse, base64, io, os, re, sys

import qrcode
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ASSETS = os.path.join(HERE, 'assets')
BASE = 'https://abbosxon7978.github.io/kutubxona/k/{}/'
W, H = 1600, 2400

_F = {}
ORG1 = "O'ZBEKISTON TEMIR YO'LLARI"
ORG2 = "QO'QON LOKOMOTIV DEPOSI"


def font(k):
    names = dict(cinzel='Cinzel-Bold.ttf', corm='CormorantGaramond-SemiBold.ttf', mont='Montserrat-SemiBold.ttf',
                 deco='CinzelDecorative-Bold.ttf', cinm='Cinzel-Medium.ttf')
    if k not in _F:
        _F[k] = TTFont(os.path.join(ASSETS, 'fonts', names[k]))
    return _F[k]


def yangi(s):
    """Amaldagi lotin -> 2027 yangi alifbo (Ö Ğ Ş Ç, tutuq ʼ)."""
    s = re.sub(r"[ʻ‘’`ʼ']", "'", s)
    for a, b in [("O'", 'Ö'), ("o'", 'ö'), ("G'", 'Ğ'), ("g'", 'ğ'), ('SH', 'Ş'), ('Sh', 'Ş'), ('sh', 'ş'),
                 ('CH', 'Ç'), ('Ch', 'Ç'), ('ch', 'ç')]:
        s = s.replace(a, b)
    return s.replace("'", 'ʼ')


def up(s):
    return yangi(s).upper()


def text_path(fk, s, size, track=0):
    """Matn -> SVG path; (d, kenglik). 'mix' = so'z boshi Cinzel Decorative, qolgani Cinzel."""
    x = 0; ds = []; prev = ' '
    for ch in s:
        k = fk if fk != 'mix' else ('deco' if prev == ' ' else 'cinzel')
        prev = ch
        f = font(k); gs = f.getGlyphSet(); cmap = f.getBestCmap(); sc = size / f['head'].unitsPerEm
        g = cmap.get(ord(ch)) or cmap.get(ord("'"))
        pen = SVGPathPen(gs)
        gs[g].draw(TransformPen(pen, (sc, 0, 0, -sc, x, 0)))
        ds.append(pen.getCommands())
        x += gs[g].width * sc + track
    return ' '.join(ds), x - track


def centered(fk, s, size, y, track=0, cx=W / 2):
    d, w = text_path(fk, s, size, track)
    return f'<path transform="translate({cx - w / 2:.1f},{y:.1f})" d="{d}"/>'


def fit_line(fk, s, size, track, maxw):
    """Uzun muallif nomini sig'diradi."""
    while size > 30 and text_path(fk, s, size, track)[1] > maxw:
        size -= 2
    return size


def wrap_title(s, maxw=1200, maxh=400, lh=1.12):
    words = s.split()
    for size in range(150, 56, -4):
        lines, cur = [], ''
        for w in words:
            t = (cur + ' ' + w).strip()
            if text_path('mix', t, size, 5)[1] <= maxw:
                cur = t
            else:
                if cur: lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) <= 3 and all(text_path('mix', l, size, 5)[1] <= maxw for l in lines) \
                and size * lh * len(lines) <= maxh:
            return size, lines
    return size, lines


def qr_svg(url, x, y, size):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
    q.add_data(url); q.make(fit=True)
    m = q.get_matrix(); n = len(m); s = size / n
    d = ''.join(f'M{x + c * s:.2f} {y + r * s:.2f}h{s:.2f}v{s:.2f}h-{s:.2f}z'
                for r in range(n) for c in range(n) if m[r][c])
    return f'<path fill="#0b0b0b" shape-rendering="crispEdges" d="{d}"/>'


def rail(y, w=1180):
    x0 = (W - w) / 2
    ties = ''.join(f'<rect x="{x0 + x}" y="{y + 4}" width="5" height="22"/>' for x in range(6, w - 6, 18))
    return f'<g fill="url(#gl)"><rect x="{x0}" y="{y + 4}" width="{w}" height="3"/><rect x="{x0}" y="{y + 23}" width="{w}" height="3"/>{ties}</g>'


CORNER = ('<g fill="none" stroke="url(#gd)" stroke-width="5" transform="{t}">'
          '<path d="M40 187 V40 H187"/><path d="M40 127 H127 V40"/><path d="M67 127 V67 H127"/>'
          '<path d="M67 100 H100 V67" stroke-width="4"/><path d="M40 187 h-16 M187 40 v-16" stroke-width="3"/></g>')


def _data(path, mime):
    return f'data:{mime};base64,' + base64.b64encode(open(path, 'rb').read()).decode()


def svg(id_, nomi, muallif, qr=True):
    fon = _data(os.path.join(ASSETS, 'fon.jpg'), 'image/jpeg')
    logo = _data(os.path.join(ASSETS, 'logo.png'), 'image/png')
    corners = ''.join(CORNER.format(t=t) for t in (
        'translate(60,60)', f'translate({W - 60},60) scale(-1,1)',
        f'translate(60,{H - 60}) scale(1,-1)', f'translate({W - 60},{H - 60}) scale(-1,-1)'))
    org = (centered('mont', '“' + up(ORG1) + '” AJ', 46, 590, 4) +
           centered('mont', up(ORG2), 46, 668, 4))
    size, lines = wrap_title(up(nomi), maxh=270)
    au = fit_line('cinm', up(muallif), 58, 5, 1240)
    gap = 48; lh = size * 1.18
    block = au + gap + lh * len(lines)
    top = 772 + (380 - block) / 2
    author = centered('cinm', up(muallif), au, top + au * 0.8, 5)
    title = ''.join(centered('mix', l, size, top + au + gap + size * 0.86 + i * lh, 5) for i, l in enumerate(lines))
    qs = 290; pd = 34; qx = W - 205 - pd - qs; qy = H - 205 - pd - qs
    qrblock = (f'<rect x="{qx - pd}" y="{qy - pd}" width="{qs + 2 * pd}" height="{qs + 2 * pd}" rx="18" fill="#fff" stroke="#d8b46a" stroke-width="5"/>\n'
               + qr_svg(BASE.format(id_), qx, qy, qs)) if qr else ''
    esc = lambda s: s.replace('&', '&amp;').replace('<', '&lt;')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<title>{id_} — {esc(nomi)}</title>
<defs>
<linearGradient id="gt" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f7e3a1"/><stop offset=".45" stop-color="#e0b65c"/><stop offset=".7" stop-color="#b88a35"/><stop offset="1" stop-color="#f0d48a"/></linearGradient>
<linearGradient id="gd" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f3d98c"/><stop offset=".5" stop-color="#c79a45"/><stop offset="1" stop-color="#f0d48a"/></linearGradient>
<linearGradient id="gl" x1="0" x2="1"><stop offset="0" stop-color="#b8893a"/><stop offset=".5" stop-color="#f3d98c"/><stop offset="1" stop-color="#b8893a"/></linearGradient>
<filter id="sh" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="3" stdDeviation="3" flood-color="#000" flood-opacity=".45"/></filter>
</defs>
<rect width="{W}" height="{H}" fill="#0a1630"/>
<image x="0" y="0" width="{W}" height="{H}" preserveAspectRatio="xMidYMin slice" xlink:href="{fon}"/>
<rect x="62.5" y="62.5" width="{W - 125}" height="{H - 125}" fill="none" stroke="#d8b46a" stroke-width="5"/>
<rect x="85" y="85" width="{W - 170}" height="{H - 170}" fill="none" stroke="#d8b46a" stroke-opacity=".85" stroke-width="2"/>
{corners}
<image x="{W / 2 - 135}" y="140" width="270" height="351" xlink:href="{logo}"/>
<g fill="#f6e2a6" stroke="#1a1206" stroke-opacity=".35" stroke-width="1" paint-order="stroke" filter="url(#sh)">{org}</g>
{rail(712)}
<g fill="#efe0bd">{author}</g>
<g fill="url(#gt)" filter="url(#sh)">{title}</g>
{qrblock}
</svg>'''


def qr_png(id_, path):
    """Stiker uchun oddiy QR (qr/Kxxx.png bilan bir xil o'lcham: 390x390)."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
    q.add_data(BASE.format(id_)); q.make(fit=True)
    q.make_image(fill_color='black', back_color='white').save(path)


MAXSUS = os.path.join(HERE, 'muqova-maxsus')   # admin yuborgan muqova rasmlari (asl nusxa, Telegram bot)


def maxsus_manba(id_):
    p = os.path.join(MAXSUS, f'{id_}.jpg')
    return p if os.path.isfile(p) else None


def maxsus_qrsiz(id_):
    return os.path.isfile(os.path.join(MAXSUS, f'{id_}.qrsiz'))


def maxsus(id_, src, qr=True, out_dir=None):
    """Tayyor rasmdan muqova: 2:3 ga markazdan kesiladi, QR o'ng pastki burchakka (svg() bilan bir xil joy) qo'yiladi.
    Natija: muqova/<ID>.jpg (sayt, 600x900) va chiqish/muqova/<ID>.png (chop uchun, 1600x2400)."""
    from PIL import Image, ImageDraw, ImageOps
    im = ImageOps.exif_transpose(Image.open(src)).convert('RGB')
    w, h = im.size
    if w / h > W / H:
        nw = round(h * W / H); im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = round(w * H / W); im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    im = im.resize((W, H), Image.LANCZOS)
    if qr:
        qs = 290; pd = 34; qx = W - 205 - pd - qs; qy = H - 205 - pd - qs
        dr = ImageDraw.Draw(im)
        dr.rounded_rectangle((qx - pd, qy - pd, qx + qs + pd, qy + qs + pd), radius=18, fill='white', outline='#d8b46a', width=5)
        q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
        q.add_data(BASE.format(id_)); q.make(fit=True)
        m = q.get_matrix(); n = len(m); c = qs / n
        for r in range(n):
            for k in range(n):
                if m[r][k]:
                    dr.rectangle((round(qx + k * c), round(qy + r * c), round(qx + (k + 1) * c) - 1, round(qy + (r + 1) * c) - 1), fill='#0b0b0b')
    out_dir = out_dir or os.path.join(HERE, 'chiqish', 'muqova')
    os.makedirs(out_dir, exist_ok=True)
    png = os.path.join(out_dir, f'{id_}.png')
    im.save(png)
    jp = os.path.join(REPO, 'muqova', f'{id_}.jpg')
    im.resize((600, 900), Image.LANCZOS).save(jp, quality=88, optimize=True, progressive=True)
    return png, jp


A4_MM = (210, 297)


def chop_pdf(png):
    """Chop etish uchun PNG muqovadan bir betlik A4 PDF yasaydi, yo'lini qaytaradi.
    Muqova (2:3) A4 balandligiga to'liq sig'adi (198 x 297 mm), yon tomonlarida ~6 mm oq hoshiya qoladi, cho'zilmaydi."""
    from PIL import Image
    pdf = os.path.splitext(png)[0] + '.pdf'
    im = Image.open(png).convert('RGB')
    dpi = im.height / (A4_MM[1] / 25.4)
    bet = Image.new('RGB', (round(A4_MM[0] / 25.4 * dpi), im.height), 'white')
    bet.paste(im, ((bet.width - im.width) // 2, 0))
    bet.save(pdf, 'PDF', resolution=dpi)
    return pdf


def render(items, out_dir, sayt=False):
    """items: [(id, svg_text)] -> png (2560x3840) va jpg (600x900)."""
    from playwright.sync_api import sync_playwright
    from PIL import Image
    os.makedirs(out_dir, exist_ok=True)
    res = []
    with sync_playwright() as p:
        exe = os.environ.get('CHROMIUM_PATH') or ('/opt/pw-browsers/chromium' if os.path.isfile('/opt/pw-browsers/chromium') else None)
        b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        pg = b.new_page(viewport={'width': W, 'height': H}, device_scale_factor=1.6)
        for id_, s in items:
            sp = os.path.join(out_dir, f'{id_}.svg')
            open(sp, 'w', encoding='utf-8').write(s)
            pg.goto('file://' + os.path.abspath(sp).replace('\\', '/'))
            png = os.path.join(out_dir, f'{id_}.png')
            pg.screenshot(path=png)
            im = Image.open(png).convert('RGB').resize((600, 900), Image.LANCZOS)
            jp = os.path.join(out_dir, f'{id_}.jpg')
            im.save(jp, quality=88, optimize=True, progressive=True)
            if sayt:
                im.save(os.path.join(REPO, 'muqova', f'{id_}.jpg'), quality=88, optimize=True, progressive=True)
            res.append((id_, png, jp))
        b.close()
    return res


def main():
    ap = argparse.ArgumentParser(description='Nom va muallifdan muqova yasaydi')
    ap.add_argument('nomi'); ap.add_argument('muallif')
    ap.add_argument('--id', required=True, help='Kitob ID, masalan K092 (QR shu sahifaga olib boradi)')
    ap.add_argument('--qrsiz', action='store_true', help="QR kodsiz variant")
    ap.add_argument('--saytga', action='store_true', help="muqova/<ID>.jpg ga ham yozadi")
    ap.add_argument('--chiqish', default=os.path.join(HERE, 'chiqish', 'muqova'))
    a = ap.parse_args()
    if not re.fullmatch(r'K\d{3}', a.id):
        sys.exit('ID K + 3 raqam bo\'lishi kerak, masalan K092')
    for id_, png, jp in render([(a.id, svg(a.id, a.nomi, a.muallif, qr=not a.qrsiz))], a.chiqish, a.saytga):
        print('Tayyor:', png, jp)


if __name__ == '__main__':
    main()
