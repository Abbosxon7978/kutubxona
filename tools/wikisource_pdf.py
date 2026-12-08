#!/usr/bin/env python3
"""Wikisource matnidan A5 kitob PDF (to'q ko'k titul beti + EB Garamond matn).

    python tools/wikisource_pdf.py "Uloqda" "Uloqda" "Abdulla Qodiriy" chiqish.pdf [--yil 1915]

1-argument: Wikisource sahifa nomi (wikisource.org/wiki/<shu>). To'plam uchun: "Vanka + G'am + Eger".
Matn ws-export.wmcloud.org orqali EPUB ko'rinishida olinadi (Wikimedia API ba'zi tarmoqlardan bloklanadi,
ws-export esa ishlaydi). Faqat jamoat mulkidagi asarlar uchun ishlating.
Kerak: pip install beautifulsoup4 playwright
"""
import argparse, html, io, os, re, sys, urllib.parse, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, 'assets', 'fonts')


def epub(page):
    url = 'https://ws-export.wmcloud.org/?format=epub&lang=mul&page=' + urllib.parse.quote(page.replace(' ', '_'))
    req = urllib.request.Request(url, headers={'User-Agent': 'kutubxona-generator/1.0'})
    with urllib.request.urlopen(req, timeout=600) as r:
        data = r.read()
    if data[:2] != b'PK':
        raise ValueError(f'Wikisource sahifasi topilmadi yoki eksport xato: {page}')
    return zipfile.ZipFile(io.BytesIO(data))


def body_html(z):
    from bs4 import BeautifulSoup
    opf = z.read('OPS/content.opf').decode('utf-8')
    order = re.findall(r'<itemref idref="([^"]+)"', opf)
    hrefs = dict(re.findall(r'<item id="([^"]+)" href="([^"]+)"', opf))
    out = []
    for idref in order:
        h = hrefs.get(idref, '')
        if not re.match(r'c\d+_', os.path.basename(h)):
            continue                          # titul, about va h.k. tashlab ketiladi
        soup = BeautifulSoup(z.read('OPS/' + h).decode('utf-8'), 'html.parser')
        b = soup.body
        for t in b.find_all(['style', 'script', 'table', 'img', 'figure', 'sup']):
            t.decompose()
        for t in b.select('.wst-header-mainblock, .wst-header-notes, .ws-noexport, .mw-editsection, .reference, .references'):
            t.decompose()
        for a in b.find_all('a'):
            a.unwrap()
        for t in b.find_all(True):
            t.attrs = {k: v for k, v in t.attrs.items() if k in ('class',) and any(c.startswith('header') or c in ('center', 'poem') for c in v)}
        out.append(b.decode_contents())
    txt = '\n'.join(out)
    if len(re.sub('<[^>]+>', '', txt).strip()) < 500:
        raise ValueError('matn juda qisqa — sahifa nomini tekshiring (ehtimol bu mundarija sahifasi)')
    return txt


CSS = '''@font-face{font-family:G;src:url("FONTS/EBGaramond-Regular.ttf")}
@font-face{font-family:G;font-style:italic;src:url("FONTS/EBGaramond-Italic.ttf")}
@font-face{font-family:G;font-weight:600 700;src:url("FONTS/EBGaramond-SemiBold.ttf")}
@font-face{font-family:C;src:url("FONTS/Cinzel-Medium.ttf")}
@font-face{font-family:CB;src:url("FONTS/Cinzel-Bold.ttf")}
@page{size:A5;margin:16mm 15mm 18mm}
@page:first{margin:0}
body{margin:0;font:11.2pt/1.45 G,serif;color:#1d1d1d;text-align:justify;hyphens:auto}
.tit{height:210mm;width:148mm;background:#0a1630;color:#e8d49a;display:flex;flex-direction:column;justify-content:center;align-items:center;
 text-align:center;page-break-after:always;position:relative;box-sizing:border-box;padding:0 14mm}
.tit:before{content:"";position:absolute;inset:7mm;border:1.2pt solid #c9a35a}
.tit:after{content:"";position:absolute;inset:8.6mm;border:.4pt solid #c9a35a}
.org{font:7.5pt C,serif;letter-spacing:.18em;margin-bottom:9mm}
.nom{font:21pt CB,serif;color:#f0d48a;line-height:1.2;margin:0 0 6mm}
.mu{font:11pt C,serif;letter-spacing:.04em}
.yil{font:8.5pt C,serif;margin-top:8mm;opacity:.8}
p{margin:0 0 .25em;text-indent:1.2em}
h1,h2,h3,h4,.header1,.header2,.header3{font-family:G;font-weight:600;text-align:center;text-indent:0;margin:1.2em 0 .6em;page-break-after:avoid}
h2,.header2{font-size:14pt}h3,.header3{font-size:12.5pt}
.poem p,.center{text-align:left;text-indent:0}
'''


def build(page, nomi, muallif, out, yil=''):
    from playwright.sync_api import sync_playwright
    pages = [x.strip() for x in page.split(' + ') if x.strip()]
    if len(pages) == 1:
        body = body_html(epub(pages[0]))
    else:   # to'plam: bir nechta asar ketma-ket, har biri o'z sarlavhasi bilan
        body = ''.join(f'<h2 style="page-break-before:always">{html.escape(pg_.replace("_", " "))}</h2>' + body_html(epub(pg_)) for pg_ in pages)
    css = CSS.replace('FONTS', 'file://' + FONTS.replace('\\', '/'))
    e = html.escape
    doc = (f'<!doctype html><html lang="uz"><head><meta charset="utf-8"><style>{css}</style></head><body>'
           f'<div class="tit"><div class="org">QO\'QON LOKOMOTIV DEPOSI · ELEKTRON KUTUBXONA</div>'
           f'<div class="nom">{e(nomi)}</div><div class="mu">{e(muallif)}</div>'
           + (f'<div class="yil">{e(str(yil))}</div>' if yil else '') + f'</div>{body}</body></html>')
    tmp = out + '.html'
    open(tmp, 'w', encoding='utf-8').write(doc)
    with sync_playwright() as p:
        exe = os.environ.get('CHROMIUM_PATH') or ('/opt/pw-browsers/chromium' if os.path.isfile('/opt/pw-browsers/chromium') else None)
        b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        pg = b.new_page()
        pg.goto('file://' + os.path.abspath(tmp).replace('\\', '/'))
        pg.wait_for_load_state('networkidle')
        pg.pdf(path=out, prefer_css_page_size=True, print_background=True)
        b.close()
    os.remove(tmp)
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('sahifa'); ap.add_argument('nomi'); ap.add_argument('muallif'); ap.add_argument('chiqish')
    ap.add_argument('--yil', default='')
    a = ap.parse_args()
    print('Tayyor:', build(a.sahifa, a.nomi, a.muallif, a.chiqish, a.yil))
