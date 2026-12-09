#!/usr/bin/env python3
"""Elektron kutubxona generatori: katalog.xlsx -> sayt.

Buyruqlar:
  python tools/kutubxona.py tekshir          katalog va saytni solishtiradi, xatolarni ko'rsatadi (hech narsa yozmaydi)
  python tools/kutubxona.py qur              Holat = "Yangi" yoki "Qayta yasash" qatorlarini saytga qo'shadi,
                                              keyin bosh sahifa (index.html) va o'quvchi ro'yxatini (oqish/) yangilaydi
  python tools/kutubxona.py qur --sinov      xuddi shu, lekin faylga yozmaydi (nima bo'lishini ko'rsatadi)
  python tools/kutubxona.py yuklash          o'quvchilar uchun PDF yuklab olish sahifasini (yuklash/) qayta yasaydi
  python tools/kutubxona.py katalog-tikla    saytdagi mavjud sahifalardan katalogni qayta tuzadi (bir martalik)

Asosiy qoida (loyiha qarori, 2026-12-07): mualliflik huquqi ostidagi kitobning PDF yoki audio FAYLI saytga
qo'yilmaydi. PDF faqat "Huquq" = "Jamoat mulki" va muallif (hamda tarjimon, agar bo'lsa) vafot etganiga
70 yildan oshgan bo'lsa ko'chiriladi (O'RQ-42, 35-modda). Audio faqat YouTube havolasi (embed) bo'ladi.
"""
import argparse, datetime, glob, html, io, json, os, re, shutil, sys, unicodedata, urllib.parse, urllib.request

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
KATALOG = os.path.join(HERE, 'katalog.xlsx')
SHEET = 'Kitoblar'
SAYT = 'https://abbosxon7978.github.io/kutubxona/'
CHUNK_MB, CHUNK_PAGES = 5, 40      # 5 MB dan katta PDF telefon uchun 40 betlik bo'laklarga bo'linadi
GITHUB_MAX_MB = 95                 # GitHub bitta faylni 100 MB gacha qabul qiladi

COLS = ['ID', 'Nomi', 'Muallif', 'Tarjimon', 'Muallif vafot yili', 'Tarjimon vafot yili', 'Huquq',
        'PDF manba', 'Audio (YouTube)', 'Audio qismlar soni', 'Audio manba nomi', 'Izoh', 'Holat',
        'Sahifa turi', 'PDF qismlar', 'Kitob sahifasi (QR)']
WIDTH = [7, 34, 26, 20, 10, 10, 15, 48, 48, 10, 18, 50, 13, 13, 9, 44]
HUQUQ = ['Jamoat mulki', 'Himoyada', 'Tekshirilsin']
HOLAT = ['Yangi', 'Saytda', 'Qayta yasash', "To'xtatilgan"]

FOOT = "<footer>TCh-2 Qo'qon lokomotiv deposi · Elektron kutubxona</footer></div></body></html>"
HEAD = ('<!doctype html><html lang="uz"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<title>{t} — Elektron kutubxona</title><link rel="stylesheet" href="../../style.css?v=3"></head><body><div class="wrap">\n'
        '<header><a href="../../">📚 Elektron kutubxona</a></header><div class="book"><div class="cov"><img src="../../muqova/{id}.jpg" alt="{t} muqovasi"></div>'
        '<div><h1>{t}</h1><p class="au">{a}</p><span class="id">{id}</span></div></div>\n')
QAYERDA = ("<h2>📚 Qayerda</h2><p class=\"note\">Bu kitobning nusxasi depo kutubxonasida bor. Mualliflik huquqi ostida bo'lgani uchun "
           "matni saytga joylanmagan — kutubxonachidan so'rang yoki rasmiy ilovalardan o'qing: "
           "<a href=\"https://mutolaa.com/\">Mutolaa</a>, <a href=\"https://books.yandex.ru/\">Yandex Books</a>.</p>\n")
E = html.escape


# ---------------------------------------------------------------- katalog
def s(v):
    return '' if v is None else str(v).strip()


def yil(v):
    m = re.search(r'\d{3,4}', s(v))
    return int(m.group()) if m else None


def load(path):
    wb = openpyxl.load_workbook(path)
    if SHEET not in wb.sheetnames:
        sys.exit(f'"{SHEET}" varag\'i topilmadi: {path}')
    ws = wb[SHEET]
    hdr = [s(c.value) for c in ws[1]]
    miss = [c for c in COLS if c not in hdr]
    if miss:
        sys.exit('Katalogda ustun yetishmaydi: ' + ', '.join(miss))
    rows = []
    for r in range(2, ws.max_row + 1):
        d = {c: ws.cell(r, hdr.index(c) + 1).value for c in COLS}
        if s(d['ID']):
            d['_row'] = r
            rows.append(d)
    return wb, ws, hdr, rows


def setcell(ws, hdr, row, col, val):
    ws.cell(row, hdr.index(col) + 1).value = val


def ochiqmi(d, bugun=None):
    """(ruxsat, sabab). Jamoat mulki: vafotdan keyin 70 yil o'tgan (yil + 70 < joriy yil)."""
    y = (bugun or datetime.date.today()).year
    if s(d['Huquq']) != 'Jamoat mulki':
        return False, f"Huquq = \"{s(d['Huquq']) or 'bo‘sh'}\""
    my = yil(d['Muallif vafot yili'])
    if my is None:
        return False, "muallif vafot yili yozilmagan"
    if my + 70 >= y:
        return False, f"muallif {my} yilda vafot etgan, {my + 71}-yilgacha himoyada"
    if s(d['Tarjimon']):
        ty = yil(d['Tarjimon vafot yili'])
        if ty is None:
            return False, "tarjimon bor, lekin uning vafot yili yozilmagan"
        if ty + 70 >= y:
            return False, f"tarjimon {ty} yilda vafot etgan, tarjima {ty + 71}-yilgacha himoyada"
    return True, ''


# ---------------------------------------------------------------- audio
YT_ID = re.compile(r'(?:v=|youtu\.be/|/embed/|/shorts/|/live/)([A-Za-z0-9_-]{11})')
YT_LIST = re.compile(r'list=([A-Za-z0-9_-]{10,})')


def audio_parse(v):
    """'Audio (YouTube)' katakchasi -> {'list': id} yoki {'ids': [..]}; xato bo'lsa ValueError."""
    items = [x.strip() for x in re.split(r'[\n;]+', s(v)) if x.strip()]
    if not items:
        return None
    ids, lists = [], []
    for it in items:
        if not re.search(r'(youtube\.com|youtu\.be)/', it):
            raise ValueError(f"faqat YouTube havolasi qabul qilinadi: {it[:60]}")
        lm, im = YT_LIST.search(it), YT_ID.search(it)
        if lm and ('playlist' in it or not im):
            lists.append(lm.group(1))
        elif im:
            ids.append(im.group(1))
        else:
            raise ValueError(f"YouTube havolasini tanib bo'lmadi: {it[:60]}")
    if lists and (ids or len(lists) > 1):
        raise ValueError("bir katakda bitta pleylist YOKI bir nechta video bo'lishi kerak")
    return {'list': lists[0]} if lists else {'ids': ids}


def audio_html(a, n, manba):
    if 'list' in a:
        L = a['list']
        src = f'https://www.youtube-nocookie.com/embed/videoseries?list={L}&enablejsapi=1'
        tr = f'<div class="tl">Qismlar ({n} ta)</div><div class="tracks" data-list="{L}" data-n="{n}"></div><script src="../../audio.js?v=4"></script>' if n else ''
    elif len(a['ids']) == 1:
        src, tr = f'https://www.youtube-nocookie.com/embed/{a["ids"][0]}', ''
    else:
        ids = ','.join(a['ids'])
        src = f'https://www.youtube-nocookie.com/embed/{a["ids"][0]}?playlist={ids}&enablejsapi=1'
        tr = f'<div class="tl">Qismlar ({len(a["ids"])} ta)</div><div class="tracks" data-ids="{ids}" data-n="{len(a["ids"])}"></div><script src="../../audio.js?v=4"></script>'
    m = f' ({E(manba)})' if manba else ''
    return ('<h2>🎧 Tinglash</h2><div class="player"><iframe id="pl" src="' + src + '" title="Audio" '
            'allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe></div>' + tr +
            f"<p class=\"note\">Audio YouTube'dagi ochiq manbadan olingan{m}. Yozuv YouTube'da qoladi, sayt faqat ko'rsatadi.</p>\n")


def audio_fayllar(id_):
    """Saytdagi o'z audio fayllari: audio/Kxxx/01.mp3 ... (faqat jamoat mulki kitoblari uchun, Telegram bot qo'shadi)."""
    return sorted(f for f in glob.glob(os.path.join(REPO, 'audio', id_, '*'))
                  if f.lower().endswith(('.mp3', '.m4a', '.ogg', '.oga', '.opus', '.aac', '.wav')))


def audio_fayl_html(id_, files, sarlavha=True):
    h = '<h2>🎧 Tinglash</h2>' if sarlavha else '<div class="tl">Audio fayllar</div>'
    for i, f in enumerate(files, 1):
        rel = os.path.relpath(f, REPO).replace(os.sep, '/')
        h += (f'<div class="tl">{i}-qism</div><audio controls preload="none" style="width:100%;margin:0 0 10px" '
              f'src="../../{E(rel)}"></audio>')
    return h + '<p class="note">Yozuv jamoat mulkidagi asar asosida.</p>\n'


# ---------------------------------------------------------------- PDF
def pdf_sources(v):
    return [x.strip().strip('"') for x in re.split(r'[\n;]+', s(v)) if x.strip()]


def fetch_pdf(src, dst, baza, d=None):
    """Manba: fayl yo'li (to'liq yoki --baza ga nisbatan), http(s) havola yoki wikisource:Sahifa_nomi."""
    if src.lower().startswith('wikisource:'):
        import wikisource_pdf
        wikisource_pdf.build(src.split(':', 1)[1].strip(), s(d['Nomi']), s(d['Muallif']), dst)
    elif re.match(r'https?://', src):
        req = urllib.request.Request(src, headers={'User-Agent': 'kutubxona-generator/1.0'})
        with urllib.request.urlopen(req, timeout=600) as r, open(dst, 'wb') as f:
            shutil.copyfileobj(r, f)
    else:
        p = src if os.path.isabs(src) else os.path.join(baza or '', src)
        if not os.path.isfile(p):
            raise FileNotFoundError(f'PDF topilmadi: {p}')
        shutil.copyfile(p, dst)
    if open(dst, 'rb').read(5) != b'%PDF-':
        os.remove(dst)
        raise ValueError(f'yuklangan fayl PDF emas: {src[:80]}')


def split_pdf(path, outdir):
    from pypdf import PdfReader, PdfWriter
    r = PdfReader(path); n = len(r.pages)
    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir)
    sizes = []
    for c, a in enumerate(range(0, n, CHUNK_PAGES), 1):
        w = PdfWriter()
        for i in range(a, min(n, a + CHUNK_PAGES)):
            w.add_page(r.pages[i])
        w.write(os.path.join(outdir, f'c{c:02d}.pdf'))
        sizes.append(min(n, a + CHUNK_PAGES) - a)
    return sizes


def mb(p):
    return os.path.getsize(p) / 1048576


# ---------------------------------------------------------------- sahifa
def page_html(d, parts, audio, ruxsat_sabab, afayllar=()):
    id_, t, a = s(d['ID']), s(d['Nomi']), s(d['Muallif'])
    au = a + (f' · tarjima: {s(d["Tarjimon"])}' if s(d['Tarjimon']) else '')
    h = HEAD.format(id=id_, t=E(t), a=E(au))
    if s(d['Izoh']):
        h += f'<p class="note">{E(s(d["Izoh"]))}</p>\n'
    if parts:
        h += "<h2>📖 O'qish</h2>"
        for i, size in enumerate(parts, 1):
            k = f'{i}-kitob' if len(parts) > 1 else ''
            nm = f'{t} ({i}-kitob)' if len(parts) > 1 else t
            h += (f'<a class="btn" href="../../oqish/?k={id_}&q={i}">📄 {k + "ni" if k else "Kitobni"} o\'qish</a>\n'
                  f'<a class="btn alt" href="../../pdf/{id_}-{i}.pdf" download="{E(nm)}.pdf">⬇️ {k + " " if k else ""}PDFni yuklab olish <span>{f"{size:.1f} MB" if size >= 1 else f"{max(1, round(size * 1024))} KB"}</span></a>')
        h += '\n<p class="note">Matn jamoat mulki (muallif vafot etganiga 70 yildan oshgan).</p>\n'
    if audio:
        h += audio_html(audio, yil(d['Audio qismlar soni']), s(d['Audio manba nomi']))
        if not parts:
            h += "<p class=\"note\">Kitob matni mualliflik huquqi ostida, shuning uchun PDF berilmagan.</p>\n" if ruxsat_sabab else ''
    if afayllar:
        h += audio_fayl_html(s(d['ID']), afayllar, sarlavha=not audio)
    if not parts and not audio and not afayllar:
        h += QAYERDA
    return h + FOOT


# ---------------------------------------------------------------- umumiy qismlar
def norm(x):
    x = html.unescape(x).lower()
    x = re.sub(r"[ʻʼ‘’`'\"]", '', x)
    x = re.sub(r'[()«»“”]', '', x)
    return re.sub(r'\s+', ' ', x).strip()


def page_info(id_):
    p = os.path.join(REPO, 'k', id_, 'index.html')
    if not os.path.isfile(p):
        return None
    t = open(p, encoding='utf-8').read()
    return dict(nomi=html.unescape(re.search(r'<h1>(.*?)</h1>', t).group(1)),
                muallif=html.unescape(re.search(r'<p class="au">(.*?)</p>', t).group(1)),
                audio='youtube' in t or '<audio' in t, pdf='oqish/?k=' in t, html=t)


def build_index(rows):
    tiles = []
    for d in rows:
        id_ = s(d['ID'])
        pi = page_info(id_)
        if not pi:
            continue
        a = s(d['Muallif'])
        tiles.append((norm(s(d['Nomi']) + ' ' + a),
                      f'<a class="tile" href="k/{id_}/" data-s="{E(norm(s(d["Nomi"]) + " " + a))}"><img src="muqova/{id_}.jpg" alt="" loading="lazy">'
                      f'<b>{E(s(d["Nomi"]))}</b><small>{E(a)}{" · 🎧" if pi["audio"] else ""}</small></a>'))
    tiles.sort()
    p = os.path.join(REPO, 'index.html')
    t = open(p, encoding='utf-8').read()
    t = re.sub(r'<p class="au">\d+ ta kitob\.', f'<p class="au">{len(tiles)} ta kitob.', t, count=1)
    t = re.sub(r'(<div class="grid" id="g">).*?(</div><script>)', lambda m: m.group(1) + ''.join(x[1] for x in tiles) + m.group(2), t, count=1, flags=re.S)
    return t, len(tiles)


def build_oqish(rows):
    from pypdf import PdfReader
    books, ch = {}, {}
    for d in rows:
        id_ = s(d['ID'])
        n = len(glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9].pdf')))
        if n and page_info(id_) and page_info(id_)['pdf']:
            books[id_] = {'n': s(d['Nomi']), 'a': s(d['Muallif']), 'p': n}
            for q in range(1, n + 1):
                cd = os.path.join(REPO, 'pdf', f'{id_}-{q}')
                if os.path.isdir(cd):
                    ch[f'{id_}-{q}'] = [len(PdfReader(f).pages) for f in sorted(glob.glob(os.path.join(cd, 'c*.pdf')))]
    p = os.path.join(REPO, 'oqish', 'index.html')
    t = open(p, encoding='utf-8').read()
    t = re.sub(r'const BOOKS=\{.*?\};', lambda m: 'const BOOKS=' + json.dumps(books, ensure_ascii=False) + ';', t, count=1)
    t = re.sub(r',CH=\{.*?\},parts', lambda m: ',CH=' + json.dumps(ch, ensure_ascii=False) + ',parts', t, count=1)
    return t, books, ch


# ---------------------------------------------------------------- o'quvchilar uchun yuklab olish sahifasi
ESKI_OXIRGI = 38   # K001–K038 PDF lari haqida qaror hali yo'q (2026-12-08) — ro'yxatga kiritilmaydi
YUKLASH_CSS = ('<style>.dl{display:flex;gap:12px;align-items:center;background:var(--card);border:1px solid var(--line);'
               'border-radius:12px;padding:10px;margin:0 0 10px}.dl img{width:48px;aspect-ratio:2/3;object-fit:cover;border-radius:6px;flex:none}'
               '.dl .t{flex:1;min-width:0}.dl b{display:block;line-height:1.25}.dl small{color:var(--mute)}'
               '.dl .btn{width:auto;margin:0;padding:10px 14px;flex:none;font-size:.92rem;white-space:nowrap}'
               '.dl .btn span{margin-left:6px}@media (max-width:420px){.dl .btn{padding:10px}.dl .btn .w{display:none}}</style>')


def hajm(p):
    m = mb(p)
    return f'{m:.1f} MB' if m >= 1 else f'{max(1, round(m * 1024))} KB'


def yuklash_list(rows):
    """Yuklab olish sahifasiga kiradigan kitoblar: jamoat mulki (ochiqmi), K039 va undan keyingi, PDF fayli saytda bor."""
    out = []
    for d in rows:
        id_ = s(d['ID'])
        if not re.fullmatch(r'K\d{3}', id_) or int(id_[1:]) <= ESKI_OXIRGI or s(d['Holat']) != 'Saytda':
            continue
        if not ochiqmi(d)[0]:
            continue
        pi = page_info(id_)
        files = sorted(glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9].pdf')))
        if not pi or not pi['pdf'] or not files:
            continue
        out.append((d, files))
    out.sort(key=lambda x: norm(s(x[0]['Nomi'])))
    return out


def build_yuklash(rows):
    items = yuklash_list(rows)
    h = ('<!doctype html><html lang="uz"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
         '<title>PDF yuklab olish — Elektron kutubxona</title><link rel="stylesheet" href="../style.css?v=3">' + YUKLASH_CSS +
         '</head><body><div class="wrap">\n<header><a href="../">📚 Elektron kutubxona</a></header>\n'
         "<h1>⬇️ O'quvchilar uchun: PDF yuklab olish</h1>\n"
         f'<p class="au">{len(items)} ta kitob. Bu yerda faqat jamoat mulkidagi asarlar — ularni bemalol yuklab olib, '
         "telefonda yoki kompyuterda o'qishingiz mumkin.</p>\n"
         '<input id="q" type="search" placeholder="Kitob yoki muallif nomini yozing…" aria-label="Qidirish">\n<div id="g">\n')
    for d, files in items:
        id_, t = s(d['ID']), s(d['Nomi'])
        au = s(d['Muallif']) + (f' · tarjima: {s(d["Tarjimon"])}' if s(d['Tarjimon']) else '')
        for i, f in enumerate(files, 1):
            nm = f'{t} ({i}-kitob)' if len(files) > 1 else t
            h += (f'<div class="dl" data-s="{E(norm(nm + " " + au))}"><a href="../k/{id_}/"><img src="../muqova/{id_}.jpg" alt="" loading="lazy"></a>'
                  f'<div class="t"><b>{E(nm)}</b><small>{E(au)}</small></div>'
                  f'<a class="btn" href="../pdf/{id_}-{i}.pdf" download="{E(nm)}.pdf">⬇️<span class="w">Yuklab olish</span><span>{hajm(f)}</span></a></div>\n')
    h += ('</div>\n<p class="note">Ro\'yxatdagi asarlarning muallifi (tarjima bo\'lsa, tarjimoni ham) vafot etganiga 70 yildan oshgan, '
          "shuning uchun ular jamoat mulki (O'RQ-42, 35-modda). Mualliflik huquqi ostidagi kitoblar bu ro'yxatga kiritilmaydi — "
          "ularni depo kutubxonasidan so'rang yoki bosh sahifadagi kitob sahifasida audio variantini tinglang.</p>\n"
          '<script>const q=document.getElementById("q");q.oninput=()=>{const v=q.value.toLowerCase().trim();'
          'document.querySelectorAll(".dl").forEach(t=>t.style.display=t.dataset.s.includes(v)?"":"none")}</script>\n' + FOOT)
    return h, items


# ---------------------------------------------------------------- buyruqlar
def cmd_tekshir(a):
    wb, ws, hdr, rows = load(a.katalog)
    xato, ogoh = [], []
    ids = [s(d['ID']) for d in rows]
    for i in sorted(set(x for x in ids if ids.count(x) > 1)):
        xato.append(f'{i}: ID takrorlangan')
    for d in rows:
        id_ = s(d['ID'])
        if not re.fullmatch(r'K\d{3}', id_):
            xato.append(f'{id_}: ID formati K + 3 raqam bo\'lishi kerak')
        if not s(d['Nomi']) or not s(d['Muallif']):
            xato.append(f'{id_}: Nomi yoki Muallif bo\'sh')
        if s(d['Huquq']) not in HUQUQ:
            xato.append(f'{id_}: Huquq ustuni {HUQUQ} dan biri bo\'lishi kerak')
        pi = page_info(id_)
        holat = s(d['Holat'])
        if holat != 'Saytda':   # eski qo'lda yasalgan sahifalarda murakkab audio bo'lishi mumkin
            try:
                audio_parse(d['Audio (YouTube)'])
            except ValueError as e:
                xato.append(f'{id_}: Audio — {e}')
        if holat == 'Saytda' and not pi:
            xato.append(f'{id_}: Holat "Saytda", lekin k/{id_}/ sahifasi yo\'q')
        if pi and not os.path.isfile(os.path.join(REPO, 'muqova', f'{id_}.jpg')):
            xato.append(f'{id_}: muqova/{id_}.jpg yo\'q')
        if pi and norm(pi['nomi']) != norm(s(d['Nomi'])):
            ogoh.append(f'{id_}: katalogdagi nom "{s(d["Nomi"])}" saytdagidan farq qiladi: "{pi["nomi"]}"')
        has_pdf = bool(glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9].pdf')))
        ok, sabab = ochiqmi(d)
        if has_pdf and not ok:
            xato.append(f'{id_} {s(d["Nomi"])}: saytda PDF bor, lekin ochiq emas ({sabab})')
        if holat in ('Yangi', 'Qayta yasash'):
            ogoh.append(f'{id_}: "qur" buyrug\'ini kutmoqda ({holat})')
    for p in sorted(glob.glob(os.path.join(REPO, 'k', 'K*'))):
        if os.path.basename(p) not in ids:
            xato.append(f'{os.path.basename(p)}: saytda bor, katalogda yo\'q')
    print(f'Katalog: {len(rows)} qator. Xato: {len(xato)}, ogohlantirish: {len(ogoh)}')
    for x in xato: print('  XATO  ', x)
    for x in ogoh: print('  DIQQAT', x)
    return 1 if xato else 0


def cmd_qur(a):
    sys.path.insert(0, HERE)
    import muqova
    wb, ws, hdr, rows = load(a.katalog)
    todo = [d for d in rows if s(d['Holat']) in ('Yangi', 'Qayta yasash') and (not a.id or s(d['ID']) in a.id)]
    covers, log = [], []
    for d in todo:
        id_, nomi = s(d['ID']), s(d['Nomi'])
        if not re.fullmatch(r'K\d{3}', id_) or not nomi or not s(d['Muallif']):
            log.append(f'{id_}: O\'TKAZIB YUBORILDI — ID/Nomi/Muallif to\'liq emas'); continue
        ok, sabab = ochiqmi(d)
        try:
            audio = audio_parse(d['Audio (YouTube)'])
        except ValueError as e:
            log.append(f'{id_}: O\'TKAZIB YUBORILDI — {e}'); continue
        srcs = pdf_sources(d['PDF manba'])
        if not srcs and getattr(a, 'mavjud_pdf', False):
            srcs = ['sayt:' + os.path.relpath(f, REPO).replace(os.sep, '/')
                    for f in sorted(glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9].pdf')))]
        parts = []
        if srcs and not ok and s(d['Huquq']) == 'Jamoat mulki':
            log.append(f'{id_}: O\'TKAZIB YUBORILDI — "Jamoat mulki" deb belgilangan, lekin {sabab}. Katalogni to\'g\'rilang.'); continue
        if srcs and not ok:
            log.append(f'{id_}: PDF saytga QO\'YILMADI ({sabab}). Sahifa {"audio" if audio else "katalog"} turida bo\'ladi.')
        if srcs and ok:
            try:
                for i, src in enumerate(srcs, 1):
                    dst = os.path.join(REPO, 'pdf', f'{id_}-{i}.pdf')
                    if a.sinov:
                        parts.append(0.0); continue
                    if os.path.isfile(dst) and (getattr(a, 'mavjud_pdf', False) or src.lower().startswith('sayt:')):
                        cd = os.path.join(REPO, 'pdf', f'{id_}-{i}')
                        if mb(dst) > CHUNK_MB and not os.path.isdir(cd):
                            split_pdf(dst, cd)
                        elif mb(dst) <= CHUNK_MB and os.path.isdir(cd):
                            shutil.rmtree(cd)
                        parts.append(mb(dst)); continue
                    if src.lower().startswith('sayt:'):
                        raise FileNotFoundError(f'{dst} yo\'q (manba "{src}")')
                    tmp = dst + '.tmp'
                    fetch_pdf(src, tmp, a.baza, d)
                    if mb(tmp) > GITHUB_MAX_MB:
                        os.remove(tmp)
                        raise ValueError(f'{i}-PDF {mb(tmp):.0f} MB — GitHub uchun juda katta (>{GITHUB_MAX_MB} MB). Siqib qayta bering.')
                    os.replace(tmp, dst)
                    if mb(dst) > CHUNK_MB:
                        split_pdf(dst, os.path.join(REPO, 'pdf', f'{id_}-{i}'))
                    parts.append(mb(dst))
            except Exception as e:
                log.append(f'{id_}: XATO — PDF: {e}'); continue
        afayllar = audio_fayllar(id_) if ok else []
        if audio_fayllar(id_) and not ok:
            log.append(f'{id_}: audio/{id_}/ dagi fayllar sahifaga QO\'YILMADI ({sabab}).')
        turi = 'To\'liq' if parts else ('Audio' if audio or afayllar else 'Katalog')
        if not a.sinov:
            os.makedirs(os.path.join(REPO, 'k', id_), exist_ok=True)
            open(os.path.join(REPO, 'k', id_, 'index.html'), 'w', encoding='utf-8').write(page_html(d, parts, audio, sabab, afayllar))
            if not os.path.isfile(os.path.join(REPO, 'qr', f'{id_}.png')):
                muqova.qr_png(id_, os.path.join(REPO, 'qr', f'{id_}.png'))
            mx = muqova.maxsus_manba(id_)
            if mx:
                muqova.maxsus(id_, mx, qr=not muqova.maxsus_qrsiz(id_))
            elif not (getattr(a, 'muqova_saqla', False) and os.path.isfile(os.path.join(REPO, 'muqova', f'{id_}.jpg'))):
                covers.append((id_, muqova.svg(id_, nomi, s(d['Muallif']))))
            setcell(ws, hdr, d['_row'], 'Holat', 'Saytda')
            d['Holat'] = 'Saytda'   # yuklash/ ro'yxati shu dict'dan o'qiydi
            setcell(ws, hdr, d['_row'], 'Sahifa turi', turi)
            setcell(ws, hdr, d['_row'], 'PDF qismlar', len(parts) or None)
            setcell(ws, hdr, d['_row'], 'Kitob sahifasi (QR)', SAYT + f'k/{id_}/')
        log.append(f'{id_} {nomi}: {turi}' + (f', PDF {len(parts)} ta' if parts else '') + (', audio' if audio else '')
                   + (f', audio fayl {len(afayllar)} ta' if afayllar else ''))
    if covers:
        muqova.render(covers, os.path.join(HERE, 'chiqish', 'muqova'), sayt=True)
    # bosh sahifa va o'quvchi har safar katalogdan qayta yig'iladi
    _, _, _, rows = (wb, ws, hdr, rows)
    idx, n = build_index(rows)
    oq, books, ch = build_oqish(rows)
    if not a.sinov:
        open(os.path.join(REPO, 'index.html'), 'w', encoding='utf-8').write(idx)
        open(os.path.join(REPO, 'oqish', 'index.html'), 'w', encoding='utf-8').write(oq)
        yk, _ = build_yuklash(rows)
        os.makedirs(os.path.join(REPO, 'yuklash'), exist_ok=True)
        open(os.path.join(REPO, 'yuklash', 'index.html'), 'w', encoding='utf-8').write(yk)
        wb.save(a.katalog)
    print(('SINOV (hech narsa yozilmadi). ' if a.sinov else '') + f'Ishlangan: {len(todo)} ta kitob.')
    for x in log: print('  ', x)
    print(f'Bosh sahifa: {n} ta kitob. O\'quvchida PDF li kitoblar: {len(books)}, bo\'laklangan PDF: {len(ch)}.')
    if covers:
        print('Chop etish uchun muqovalar: tools/chiqish/muqova/<ID>.png')
    a.natija = log


def cmd_yuklash(a):
    _, _, _, rows = load(a.katalog)
    yk, items = build_yuklash(rows)
    if not a.sinov:
        os.makedirs(os.path.join(REPO, 'yuklash'), exist_ok=True)
        open(os.path.join(REPO, 'yuklash', 'index.html'), 'w', encoding='utf-8').write(yk)
    print(('SINOV. ' if a.sinov else '') + f"Yuklab olish sahifasi (yuklash/): {len(items)} ta kitob")
    for d, files in items:
        print(f"  {s(d['ID'])}  {s(d['Nomi'])} — {s(d['Muallif'])}  " + ', '.join(hajm(f) for f in files))


def cmd_tikla(a):
    """Saytdagi sahifalardan katalog tuzadi. Mavjud katalogdagi qo'lda yozilgan ustunlar saqlanadi."""
    old = {}
    if os.path.isfile(a.katalog):
        _, _, _, rows = load(a.katalog)
        old = {s(d['ID']): d for d in rows}
    if os.path.isfile(a.katalog):          # boshqa varaqlar (Xulosa, Ochiq kitoblar) saqlanadi
        wb = openpyxl.load_workbook(a.katalog); pos = wb.sheetnames.index(SHEET)
        del wb[SHEET]; ws = wb.create_sheet(SHEET, pos)
    else:
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = SHEET
    ws.append(COLS)
    for p in sorted(glob.glob(os.path.join(REPO, 'k', 'K*', 'index.html'))):
        id_ = os.path.basename(os.path.dirname(p)); pi = page_info(id_); t = pi['html']
        o = old.get(id_, {})
        yt = []
        for m in re.finditer(r'data-list="([^"]+)"', t): yt.append('https://www.youtube.com/playlist?list=' + m.group(1))
        for m in re.finditer(r'data-ids="([^"]+)"', t): yt += ['https://www.youtube.com/watch?v=' + x for x in m.group(1).split(',')]
        if not yt:
            for m in re.finditer(r'youtube-nocookie\.com/embed/([A-Za-z0-9_-]{11})', t):
                u = 'https://www.youtube.com/watch?v=' + m.group(1)
                if u not in yt: yt.append(u)
            for m in re.finditer(r'embed/videoseries\?list=([A-Za-z0-9_-]+)', t):
                yt.append('https://www.youtube.com/playlist?list=' + m.group(1))
        nparts = len(glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9].pdf')))
        n_tr = re.findall(r'data-n="(\d+)"', t)
        note = re.findall(r'<p class="note">(.*?)</p>', t)
        turi = "To'liq" if pi['pdf'] else ('Audio' if pi['audio'] else 'Katalog')
        g = lambda k, dflt=None: o.get(k) if s(o.get(k)) else dflt
        ws.append([id_, pi['nomi'], pi['muallif'], g('Tarjimon'), g('Muallif vafot yili'), g('Tarjimon vafot yili'),
                   g('Huquq', 'Tekshirilsin'), g('PDF manba'), g('Audio (YouTube)', '\n'.join(yt) or None),
                   g('Audio qismlar soni', int(n_tr[0]) if len(n_tr) == 1 else None), g('Audio manba nomi'),
                   g('Izoh', html.unescape(re.sub('<[^>]+>', '', note[0])) if note and turi == 'Katalog' and 'nusxasi depo' not in note[0] else None),
                   'Saytda', turi, nparts or None, SAYT + f'k/{id_}/'])
    style(wb); wb.save(a.katalog)
    print(f'Katalog tuzildi: {ws.max_row - 1} ta kitob -> {a.katalog}')


def style(wb):
    ws = wb[SHEET]
    head = PatternFill('solid', fgColor='0A1630')
    for i, c in enumerate(ws[1]):
        c.font = Font(bold=True, color='F6E2A6'); c.fill = head
        c.alignment = Alignment(wrap_text=True, vertical='center')
        ws.column_dimensions[c.column_letter].width = WIDTH[i]
    ws.freeze_panes = 'C2'; ws.auto_filter.ref = ws.dimensions
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical='top')
    for col, vals in (('G', HUQUQ), ('M', HOLAT)):
        dv = DataValidation(type='list', formula1='"' + ','.join(vals) + '"', allow_blank=True)
        ws.add_data_validation(dv); dv.add(f'{col}2:{col}2000')


def main():
    ap = argparse.ArgumentParser(description='Elektron kutubxona: katalog.xlsx -> sayt')
    ap.add_argument('buyruq', choices=['tekshir', 'qur', 'yuklash', 'katalog-tikla'])
    ap.add_argument('--katalog', default=KATALOG)
    ap.add_argument('--baza', default=os.environ.get('KUTUBXONA_BAZA', ''),
                    help="PDF manbasidagi nisbiy yo'llar shu papkaga nisbatan (masalan OneDrive'dagi Elektron kutubxona)")
    ap.add_argument('--id', nargs='*', help='faqat shu ID lar')
    ap.add_argument('--sinov', action='store_true', help='hech narsa yozmasdan ko\'rsatadi')
    ap.add_argument('--mavjud-pdf', dest='mavjud_pdf', action='store_true', help='saytdagi pdf/ fayllari qayta yuklanmaydi')
    ap.add_argument('--muqova-saqla', dest='muqova_saqla', action='store_true', help='mavjud muqova qayta yasalmaydi')
    a = ap.parse_args()
    sys.exit({'tekshir': cmd_tekshir, 'qur': cmd_qur, 'yuklash': cmd_yuklash, 'katalog-tikla': cmd_tikla}[a.buyruq](a) or 0)


if __name__ == '__main__':
    main()
