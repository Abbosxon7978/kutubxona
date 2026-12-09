#!/usr/bin/env python3
"""Elektron kutubxona admin boti: Telegram xabarini bajaradi (GitHub Actions ichida ishlaydi).

Oqim: Telegram -> Cloudflare Worker (webhook, adminni tekshiradi) -> GitHub repository_dispatch
      -> .github/workflows/bot.yml -> shu skript -> katalog.xlsx + sayt fayllari -> git push -> GitHub Pages.

Mahalliy sinov:  BOT_TOKEN=... ADMIN_IDS=123 python tools/bot/ishlov.py --update xabar.json --push-siz
"""
import argparse, glob, hashlib, html, io, json, os, re, shutil, subprocess, sys, tempfile, time, traceback
from contextlib import redirect_stdout
from types import SimpleNamespace

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import kutubxona as G   # noqa: E402
import muqova as M      # noqa: E402

TG_MAX_MB = 20            # Bot API getFile chegarasi; kattaroq fayl MTProto (Telethon) orqali olinadi
MTPROTO_MAX_MB = 2000     # Telegram'da bitta fayl (oddiy hisob) 2 GB gacha
GH_FAYL_MB = 95           # GitHub bitta faylni 100 MB gacha qabul qiladi; katta audio bo'laklarga bo'linadi
AUDIO_EXT = ('.mp3', '.m4a', '.ogg', '.oga', '.opus', '.aac', '.wav')
IMG_EXT = ('.jpg', '.jpeg', '.png', '.webp')
E = html.escape
s = G.s


class Xato(Exception):
    """Adminga ko'rsatiladigan tushunarli xato."""


class Kutish(Xato):
    """Oldingi qism hali saytga tushmagan: push_bilan biroz kutib, eng yangi main ustida qayta urinadi."""


KUTISH_MAX = 8 * 60      # soniya: oldingi qismlar (parallel ishlayotgan boshqa xabarlar) kelishini kutish
KUTISH_QADAM = 20
PDF_MAX_QISM = 9         # pdf/Kxxx-1.pdf ... Kxxx-9.pdf
QISM_RE = re.compile(r'(?<![A-Za-z0-9_])[Kk][ -]?\d{1,3}\s+(\d{1,2})(?!\d)')


def qism_raqami(text):
    """Izohdagi «K040 3» -> 3; raqam yo'q bo'lsa None."""
    m = QISM_RE.search(URL.sub(' ', text or ''))
    if not m:
        return None
    q = int(m.group(1))
    if q < 1:
        raise Xato('Qism raqami 1 dan boshlanadi.')
    return q


# ================================================================ Telegram
class TG:
    def __init__(self, token, sinov=False):
        self.token, self.sinov, self.yuborildi = token, sinov, []
        self.api = f'https://api.telegram.org/bot{token}/'

    def _post(self, method, data, files=None):
        if self.sinov:
            self.yuborildi.append((method, data, sorted(files or {})))
            return {'ok': True, 'result': {}}
        r = requests.post(self.api + method, data=data, files=files, timeout=120)
        j = r.json()
        if not j.get('ok'):
            print(f'Telegram {method}: {j.get("description")}', file=sys.stderr)
        return j

    def xabar(self, chat, text, reply=None):
        for i in range(0, len(text), 3900):       # Telegram: 4096 belgi
            self._post('sendMessage', {'chat_id': chat, 'text': text[i:i + 3900], 'parse_mode': 'HTML',
                                       'disable_web_page_preview': 'true',
                                       **({'reply_parameters': json.dumps({'message_id': reply, 'allow_sending_without_reply': True})}
                                          if reply and i == 0 else {})})

    def rasm(self, chat, path, caption=''):
        with open(path, 'rb') as f:
            return self._post('sendPhoto', {'chat_id': chat, 'caption': caption[:1000], 'parse_mode': 'HTML'}, {'photo': f})

    def hujjat(self, chat, path, caption='', nom=None):
        with open(path, 'rb') as f:
            return self._post('sendDocument', {'chat_id': chat, 'caption': caption[:1000], 'parse_mode': 'HTML'},
                              {'document': (nom or os.path.basename(path), f)})

    def yukla(self, file_id, dst, hajm=None, chat=None, mid=None):
        if self.sinov and os.path.isfile(file_id):     # sinovda file_id = mahalliy fayl yo'li
            shutil.copyfile(file_id, dst); return dst
        if hajm and hajm > TG_MAX_MB * 1048576:
            return self.yukla_mtproto(chat, mid, dst)
        j = requests.get(self.api + 'getFile', params={'file_id': file_id}, timeout=60).json()
        if not j.get('ok'):
            raise Xato(f'Faylni Telegram\'dan olib bo\'lmadi: {j.get("description")}')
        if 'too big' in str(j.get('description', '')):
            return self.yukla_mtproto(chat, mid, dst)
        url = f'https://api.telegram.org/file/bot{self.token}/{j["result"]["file_path"]}'
        with requests.get(url, stream=True, timeout=600) as r, open(dst, 'wb') as f:
            r.raise_for_status()
            for ch in r.iter_content(1 << 20):
                f.write(ch)
        return dst


    def yukla_mtproto(self, chat, mid, dst):
        """20 MB dan katta fayl: bot tokeni bilan MTProto (Telethon) orqali, 2 GB gacha. TG_API_ID/TG_API_HASH kerak."""
        api_id, api_hash = os.environ.get('TG_API_ID'), os.environ.get('TG_API_HASH')
        if not (api_id and api_hash):
            raise Xato('Fayl 20 MB dan katta. Katta fayllar uchun GitHub secrets\'ga TG_API_ID va TG_API_HASH '
                       '(my.telegram.org dan) qo\'shilishi kerak.')
        import asyncio
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        async def ol():
            async with TelegramClient(StringSession(), int(api_id), api_hash) as c:
                await c.start(bot_token=self.token)
                m = await c.get_messages(chat, ids=mid)
                if not m or not m.media:
                    raise Xato('Faylni Telegram\'dan olib bo\'lmadi (xabar topilmadi).')
                await c.download_media(m, file=dst)
        asyncio.run(ol())
        return dst


# ================================================================ katalog yordamchilari
def katalog():
    return G.load(G.KATALOG)


def kitob(rows, id_):
    for d in rows:
        if s(d['ID']) == id_:
            return d
    raise Xato(f'{id_} katalogda yo\'q. Qidirish: /top so\'z')


def sahifa(id_):
    return f'{G.SAYT}k/{id_}/'


def pdf_fayllar(id_):
    return sorted(glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9].pdf')))


def qayta_yasash(id_, muqova_saqla=True, yt_ozgardi=False):
    """Bitta kitob sahifasini katalogdan qayta yasaydi (mavjud PDF qayta yuklanmaydi), bosh sahifa, oqish, yuklash yangilanadi."""
    wb, ws, hdr, rows = katalog()
    d = kitob(rows, id_)
    pi = G.page_info(id_)
    if pi and not yt_ozgardi and not s(d['Audio manba nomi']):   # qo'lda yozilgan "(Mutolaa)" kabi izoh yo'qolmasin
        m = re.search(r"ochiq manbadan olingan \(([^)]{1,120})\)", pi['html'])
        if m:
            G.setcell(ws, hdr, d['_row'], 'Audio manba nomi', html.unescape(m.group(1)))
    G.setcell(ws, hdr, d['_row'], 'Holat', 'Qayta yasash')
    wb.save(G.KATALOG)
    return qur([id_], muqova_saqla=muqova_saqla)


def qur(ids, muqova_saqla=True):
    a = SimpleNamespace(katalog=G.KATALOG, baza='', id=ids, sinov=False, mavjud_pdf=True, muqova_saqla=muqova_saqla)
    buf = io.StringIO()
    with redirect_stdout(buf):
        G.cmd_qur(a)
    print(buf.getvalue())
    log = getattr(a, 'natija', [])
    xato = [x for x in log if "O'TKAZIB" in x or 'XATO' in x]
    if xato:
        raise Xato('Generator: ' + '; '.join(xato))
    return log


_chromium = False


def chromium():
    """Avtomatik muqova (SVG -> PNG) uchun Chromium. Actions'da kerak bo'lganda o'rnatiladi."""
    global _chromium
    if _chromium or os.path.isfile('/opt/pw-browsers/chromium') or os.environ.get('CHROMIUM_PATH'):
        return
    subprocess.run([sys.executable, '-m', 'playwright', 'install', '--with-deps', 'chromium'], check=True)
    _chromium = True


def chiqish_png(id_):
    return os.path.join(TOOLS, 'chiqish', 'muqova', f'{id_}.png')


def chop_hujjatlari(id_):
    """Chop etish uchun muqova: rasm (PNG) va PDF."""
    png = chiqish_png(id_)
    if not os.path.isfile(png):
        return []
    return [(png, 'Muqova, chop etish uchun (rasm)', f'{id_}-muqova.png'),
            (M.chop_pdf(png), 'Muqova, chop etish uchun (A4 PDF)', f'{id_}-muqova.pdf')]


def pdf_birinchi_bet(pdf, dst):
    """PDF ning 1-betini muqova uchun rasmga aylantiradi (balandligi ~2400 px)."""
    import pymupdf
    try:
        doc = pymupdf.open(pdf)
    except Exception as e:
        raise Xato(f'PDF ochilmadi: {e}')
    if not doc.page_count:
        raise Xato('PDF bo\'sh.')
    bet = doc[0]
    zoom = max(1.0, 2400 / max(bet.rect.height, 1))
    bet.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(dst)
    doc.close()
    return dst


# ================================================================ xabarni tahlil qilish
URL = re.compile(r'https?://\S+')


def topid(*matnlar):
    for t in matnlar:
        t = URL.sub(' ', t or '')
        m = re.search(r'(?<![A-Za-z0-9_])[Kk][ -]?(\d{1,3})(?![A-Za-z0-9_])', t)
        if m:
            return f'K{int(m.group(1)):03d}'
    return None


def buyruq(text):
    m = re.match(r'/([A-Za-z_]+)(?:@\w+)?\s*(.*)', text or '', re.S)
    return (m.group(1).lower(), m.group(2).strip()) if m else (None, (text or '').strip())


def fayl_turi(msg):
    """(tur, file_id, nom, hajm) yoki None. tur: rasm | pdf | audio."""
    if msg.get('photo'):
        p = msg['photo'][-1]
        return 'rasm', p['file_id'], 'rasm.jpg', p.get('file_size')
    for k in ('audio', 'voice'):
        if msg.get(k):
            a = msg[k]
            nom = a.get('file_name') or ('ovoz.ogg' if k == 'voice' else 'audio.mp3')
            return 'audio', a['file_id'], nom, a.get('file_size')
    doc = msg.get('document')
    if doc:
        nom = doc.get('file_name') or 'fayl'
        mime = (doc.get('mime_type') or '').lower()
        low = nom.lower()
        if mime == 'application/pdf' or low.endswith('.pdf'):
            return 'pdf', doc['file_id'], nom, doc.get('file_size')
        if mime.startswith('image/') or low.endswith(IMG_EXT):
            return 'rasm', doc['file_id'], nom, doc.get('file_size')
        if mime.startswith('audio/') or low.endswith(AUDIO_EXT):
            return 'audio', doc['file_id'], nom, doc.get('file_size')
        raise Xato(f'"{nom}" turini tanimadim. Qabul qilinadi: rasm (muqova), PDF, audio (mp3/m4a/ogg).')
    return None


# ================================================================ amallar
# Har bir amal: tayyorla(msg) -> (bajar() funksiyasi, commit matni) ; bajar() repo'ni o'zgartiradi va natija qaytaradi.
# Natija: dict(matn=..., rasmlar=[(path, caption)], hujjatlar=[(path, caption, nom)])

def amal_karta(id_, tg, chat):
    _, _, _, rows = katalog()
    d = kitob(rows, id_)
    try:
        yt = G.audio_parse(d['Audio (YouTube)'])
    except ValueError:
        yt = 'bor'
    yt_t = ('pleylist' if isinstance(yt, dict) and 'list' in yt else
            f'{len(yt["ids"])} ta video' if isinstance(yt, dict) else ('bor' if yt else 'yo\'q'))
    pdfs, af = pdf_fayllar(id_), G.audio_fayllar(id_)
    cap = (f'<b>{id_}</b> · {E(s(d["Nomi"]))}\n{E(s(d["Muallif"]))}'
           + (f' · tarjima: {E(s(d["Tarjimon"]))}' if s(d['Tarjimon']) else '') +
           '\n' +
           f'\nPDF: {len(pdfs)} ta · YouTube: {yt_t} · audio fayl: {len(af)} ta'
           f'\nMuqova: {"admin yuborgan rasm" if M.maxsus_manba(id_) else "avtomatik"}'
           f'\n{sahifa(id_)}\n\n<i>Shu xabarga javob qilib rasm, PDF, audio yoki YouTube havolasini yuboring.</i>')
    jp = os.path.join(REPO, 'muqova', f'{id_}.jpg')
    if os.path.isfile(jp):
        tg.rasm(chat, jp, cap)
    else:
        tg.xabar(chat, cap)


def amal_top(q, tg, chat):
    if not q:
        raise Xato('Nimani qidiray? Masalan: /top Qodiriy')
    _, _, _, rows = katalog()
    n = G.norm(q)
    top = [d for d in rows if n in G.norm(s(d['Nomi']) + ' ' + s(d['Muallif']) + ' ' + s(d['ID']))]
    if not top:
        return tg.xabar(chat, f'"{E(q)}" bo\'yicha kitob topilmadi.')
    t = '\n'.join(f'<code>{s(d["ID"])}</code> {E(s(d["Nomi"]))} — {E(s(d["Muallif"]))}' for d in top[:30])
    tg.xabar(chat, t + (f'\n… yana {len(top) - 30} ta' if len(top) > 30 else '') + '\n\nBatafsil: /kitob K0xx')


def muqova_ornat(id_, fayl, qrsiz):
    """Admin yuborgan rasmni (yoki PDF 1-betidan olingan rasmni) kitob muqovasi qiladi."""
    if not os.path.isdir(os.path.join(REPO, 'k', id_)):
        raise Xato(f'{id_} sahifasi saytda hali yo\'q.')
    os.makedirs(M.MAXSUS, exist_ok=True)
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(fayl)).convert('RGB')
    im.thumbnail((2400, 3600))
    im.save(os.path.join(M.MAXSUS, f'{id_}.jpg'), quality=92)
    q = os.path.join(M.MAXSUS, f'{id_}.qrsiz')
    if qrsiz:
        open(q, 'w').write('QR kodsiz\n')
    elif os.path.isfile(q):
        os.remove(q)
    _, jp = M.maxsus(id_, os.path.join(M.MAXSUS, f'{id_}.jpg'), qr=not qrsiz)
    return jp


def tayyor_muqova_rasm(id_, fayl, qrsiz):
    def bajar():
        _, _, _, rows = katalog(); kitob(rows, id_)
        jp = muqova_ornat(id_, fayl, qrsiz)
        return dict(muqova_id=id_,
                    matn=f'✅ {id_} muqovasi almashtirildi{" (QR kodsiz)" if qrsiz else ""}.\n{sahifa(id_)}\n'
                         'Sayt 1–2 daqiqada yangilanadi (telefonda eski rasm keshda qolsa, sahifani yangilang).',
                    rasmlar=[(jp, f'{id_} · sayt muqovasi')],
                    hujjatlar=chop_hujjatlari(id_))
    return bajar, f'{id_}: muqova almashtirildi (Telegram bot)'


def tayyor_muqova_avto(id_):
    def bajar():
        _, _, _, rows = katalog(); d = kitob(rows, id_)
        for f in (os.path.join(M.MAXSUS, f'{id_}.jpg'), os.path.join(M.MAXSUS, f'{id_}.qrsiz')):
            if os.path.isfile(f):
                os.remove(f)
        chromium()
        M.render([(id_, M.svg(id_, s(d['Nomi']), s(d['Muallif'])))], os.path.join(TOOLS, 'chiqish', 'muqova'), sayt=True)
        return dict(matn=f'✅ {id_} uchun avtomatik muqova (nom + muallif + QR) yasaldi.\n{sahifa(id_)}',
                    rasmlar=[(os.path.join(REPO, 'muqova', f'{id_}.jpg'), id_)],
                    hujjatlar=chop_hujjatlari(id_))
    return bajar, f'{id_}: avtomatik muqova (Telegram bot)'


def tayyor_nom(id_, ustun, qiymat):
    if not qiymat:
        raise Xato(f'Yangi qiymatni yozing: /{"nom" if ustun == "Nomi" else "muallif"} {id_} ...')
    if len(qiymat) > 200:
        raise Xato('Juda uzun.')

    def bajar():
        wb, ws, hdr, rows = katalog(); d = kitob(rows, id_)
        eski = s(d[ustun])
        G.setcell(ws, hdr, d['_row'], ustun, qiymat); d[ustun] = qiymat
        wb.save(G.KATALOG)
        p = os.path.join(REPO, 'k', id_, 'index.html')
        if os.path.isfile(p):   # eski sahifani to'liq qayta yozmasdan faqat nom/muallif joylari
            t = open(p, encoding='utf-8').read()
            nomi, au = s(d['Nomi']), s(d['Muallif']) + (f' · tarjima: {s(d["Tarjimon"])}' if s(d['Tarjimon']) else '')
            t = re.sub(r'<title>.*? — Elektron kutubxona</title>', lambda m: f'<title>{E(nomi)} — Elektron kutubxona</title>', t, count=1)
            t = re.sub(r'<h1>.*?</h1>', lambda m: f'<h1>{E(nomi)}</h1>', t, count=1)
            t = re.sub(r'<p class="au">.*?</p>', lambda m: f'<p class="au">{E(au)}</p>', t, count=1)
            t = re.sub(r'alt="[^"]*muqovasi"', lambda m: f'alt="{E(nomi)} muqovasi"', t, count=1)
            open(p, 'w', encoding='utf-8').write(t)
        rasmlar, huj = [], []
        if not M.maxsus_manba(id_):
            chromium()
            M.render([(id_, M.svg(id_, s(d['Nomi']), s(d['Muallif'])))], os.path.join(TOOLS, 'chiqish', 'muqova'), sayt=True)
            rasmlar = [(os.path.join(REPO, 'muqova', f'{id_}.jpg'), id_)]
            huj = chop_hujjatlari(id_)
        qur(['-'])   # bosh sahifa, oqish, yuklash
        return dict(matn=f'✅ {id_}: {ustun.lower()} «{E(eski)}» → «{E(qiymat)}».'
                         + ('' if rasmlar else '\nMuqova admin yuborgan rasm, unga yozuv qo\'shilmadi.') + f'\n{sahifa(id_)}',
                    rasmlar=rasmlar, hujjatlar=huj)
    return bajar, f'{id_}: {ustun.lower()} o\'zgartirildi (Telegram bot)'


def _pdf_tekshir(path):
    if open(path, 'rb').read(5) != b'%PDF-':
        raise Xato('Bu fayl PDF emas.')
    if G.mb(path) > G.GITHUB_MAX_MB:
        raise Xato(f'PDF {G.mb(path):.0f} MB — saytga sig\'maydi (>{G.GITHUB_MAX_MB} MB).')


def tayyor_pdf(id_, fayl, qism, manba_nomi):
    """qism: aniq raqam (o'sha qism almashtiriladi yoki keyingisi qo'shiladi) yoki None (oxiriga qo'shiladi)."""
    _pdf_tekshir(fayl)

    def bajar():
        wb, ws, hdr, rows = katalog(); d = kitob(rows, id_)
        mavjud = pdf_fayllar(id_)
        q = qism or len(mavjud) + 1
        if q > PDF_MAX_QISM:
            raise Xato(f'PDF qismlari {PDF_MAX_QISM} tagacha bo\'ladi.')
        if q > len(mavjud) + 1:
            raise Kutish(f'{id_} da hozir {len(mavjud)} ta PDF bor, {q}-qismdan oldingilari hali kelmagan. '
                         f'Ularni yuboring yoki raqamsiz yuboring (keyingisi {len(mavjud) + 1}-qism bo\'ladi).')
        almash = q <= len(mavjud)
        dst = os.path.join(REPO, 'pdf', f'{id_}-{q}.pdf')
        shutil.copyfile(fayl, dst)
        manba = G.pdf_sources(d['PDF manba'])[:len(mavjud)]   # asl manba yozuvlari (wikisource:, havola) saqlanadi
        while len(manba) < len(mavjud):
            manba.append(f'sayt:pdf/{id_}-{len(manba) + 1}.pdf')
        while len(manba) < q:
            manba.append(f'sayt:pdf/{id_}-{len(manba) + 1}.pdf')
        manba[q - 1] = f'sayt:pdf/{id_}-{q}.pdf'
        G.setcell(ws, hdr, d['_row'], 'PDF manba', '\n'.join(manba))
        wb.save(G.KATALOG)
        log = qayta_yasash(id_)
        ish = 'almashtirildi' if almash else 'saytga qo\'yildi'
        return dict(matn=f'✅ {id_}: PDF {q}-kitob {ish} ({G.hajm(dst)}, manba: {E(manba_nomi)}).'
                         + (' Telefon uchun 40 betlik bo\'laklarga bo\'lindi.' if G.mb(dst) > G.CHUNK_MB else '')
                         + f'\n{sahifa(id_)}\n<i>{E("; ".join(log))}</i>')
    return bajar, f'{id_}: PDF {qism or "keyingi"}-qism (Telegram bot)'


AUDIO_TARTIB = 'tartib.json'   # audio/Kxxx/tartib.json: {fayl nomi: Telegram message_id} — yuborilgan tartibni saqlash uchun


def _tartib_oqi(papka):
    p = os.path.join(papka, AUDIO_TARTIB)
    try:
        return {k: v for k, v in json.load(open(p, encoding='utf-8')).items() if isinstance(v, int)}
    except (OSError, ValueError, AttributeError):
        return {}


def _tartib_yoz(papka, t):
    p = os.path.join(papka, AUDIO_TARTIB)
    if t:
        json.dump(dict(sorted(t.items())), open(p, 'w', encoding='utf-8'), indent=0)
    elif os.path.isfile(p):
        os.remove(p)


def tayyor_audio_fayl(id_, fayl, nom, qism=None, mid=None):
    """qism: aniq raqam (o'sha qism almashtiriladi yoki keyingisi qo'shiladi).
    qism yo'q bo'lsa, fayl Telegram xabar raqami (mid) bo'yicha joyiga qo'yiladi: bir nechta audio ketma-ket
    yuborilib, parallel ishlovda qaysi biri oldin tugasa ham, tartib yuborilgan tartibda qoladi."""
    ext = os.path.splitext(nom.lower())[1]
    if ext not in AUDIO_EXT:
        ext = '.ogg' if nom.lower().startswith('ovoz') else '.mp3'

    def bajar():
        _, _, _, rows = katalog(); kitob(rows, id_)
        papka = os.path.join(REPO, 'audio', id_)
        os.makedirs(papka, exist_ok=True)
        nomlar = [os.path.basename(f) for f in G.audio_fayllar(id_)]
        t = _tartib_oqi(papka)
        if qism and qism > len(nomlar) + 1:
            raise Kutish(f'{id_} da hozir {len(nomlar)} ta audio qism bor, {qism}-qismdan oldingilari hali kelmagan. '
                         f'Ularni yuboring yoki raqamsiz yuboring (oxiriga qo\'shiladi).')
        bolak = audio_bolakla(fayl, ext)
        if qism and qism <= len(nomlar):            # mavjud qismni almashtirish
            if len(bolak) > 1:
                raise Xato(f'Bu audio {len(bolak)} bo\'lakka bo\'linadi (95 MB dan katta), uni {qism}-qism o\'rniga qo\'yib bo\'lmaydi. '
                           'Kichikroq fayl yuboring yoki raqamsiz yuborib oxiriga qo\'shing.')
            eski = nomlar[qism - 1]
            os.remove(os.path.join(papka, eski))
            yangi = f'{qism:02d}{ext}'
            shutil.copyfile(bolak[0], os.path.join(papka, yangi))
            v = t.pop(eski, None)
            if v is not None:
                t[yangi] = v
            n, ish = qism, 'almashtirildi'
        else:
            joy = len(nomlar)                           # 0 dan boshlangan indeks
            if not qism and mid:
                for k, nm in enumerate(nomlar):
                    if t.get(nm, -1) > mid:                 # keyinroq yuborilgan fayl oldinroq kelib qolgan
                        joy = k; break
            siljish = len(bolak)
            for k in range(len(nomlar) - 1, joy - 1, -1):  # keyingilarini surib joy ochish
                eski = nomlar[k]; yangi = f'{k + 1 + siljish:02d}{os.path.splitext(eski)[1]}'
                os.replace(os.path.join(papka, eski), os.path.join(papka, yangi))
                v = t.pop(eski, None)
                if v is not None:
                    t[yangi] = v
            for k, b in enumerate(bolak):
                yangi = f'{joy + 1 + k:02d}{ext}'
                shutil.copyfile(b, os.path.join(papka, yangi))
                if mid and not qism:
                    t[yangi] = mid
            n, ish = joy + 1, 'qo\'shildi'
        _tartib_yoz(papka, t)
        log = qayta_yasash(id_)
        q = f'{n}-qism' if len(bolak) == 1 else f'{n}–{n + len(bolak) - 1}-qismlar ({len(bolak)} bo\'lakka bo\'lindi, GitHub 100 MB chegarasi)'
        return dict(matn=f'✅ {id_}: audio {q} {ish} ({G.hajm(fayl)}).\n{sahifa(id_)}\n<i>{E("; ".join(log))}</i>')
    return bajar, f'{id_}: audio fayl (Telegram bot)'


def audio_bolakla(fayl, ext):
    """95 MB dan katta audioni ffmpeg bilan (qayta kodlamasdan) teng vaqtli bo'laklarga bo'ladi."""
    if G.mb(fayl) <= GH_FAYL_MB:
        return [fayl]
    if not shutil.which('ffmpeg'):
        subprocess.run(['sudo', 'apt-get', 'install', '-y', '-qq', 'ffmpeg'], check=True)
    dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', fayl],
                               capture_output=True, text=True, check=True).stdout.strip())
    soni = int(G.mb(fayl) // (GH_FAYL_MB * 0.85)) + 1
    out = fayl + '_bolak'
    os.makedirs(out, exist_ok=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-i', fayl, '-map', '0:a', '-c', 'copy', '-f', 'segment',
                    '-segment_time', str(int(dur / soni) + 1), os.path.join(out, f'%03d{ext}')], check=True)
    fl = sorted(glob.glob(os.path.join(out, f'*{ext}')))
    if not fl or any(G.mb(f) > GH_FAYL_MB for f in fl):
        raise Xato('Audioni bo\'laklarga bo\'lib bo\'lmadi. Uni kichikroq qismlarga bo\'lib yuboring.')
    return fl


def tayyor_youtube(id_, text):
    links = [u.rstrip(').,;') for u in URL.findall(text) if re.search(r'(youtube\.com|youtu\.be)/', u)]
    try:
        a = G.audio_parse('\n'.join(links))
    except ValueError as e:
        raise Xato(str(e))
    qolgan = URL.sub(' ', text)
    qolgan = re.sub(r'(?<![A-Za-z0-9_])[Kk][ -]?\d{1,3}(?![A-Za-z0-9_])', ' ', qolgan)
    sonm = re.search(r'(?<!\d)(\d{1,3})(?!\d)', qolgan)
    son = int(sonm.group(1)) if sonm and 'list' in a else None

    def bajar():
        wb, ws, hdr, rows = katalog(); d = kitob(rows, id_)
        G.setcell(ws, hdr, d['_row'], 'Audio (YouTube)', '\n'.join(links))
        G.setcell(ws, hdr, d['_row'], 'Audio qismlar soni', son)
        G.setcell(ws, hdr, d['_row'], 'Audio manba nomi', None)
        wb.save(G.KATALOG)
        log = qayta_yasash(id_, yt_ozgardi=True)
        t = 'pleylist' + (f', {son} qism' if son else ' (qismlar sonini ham yozsangiz, raqamli tugmalar chiqadi)') if 'list' in a \
            else f'{len(a["ids"])} ta video'
        return dict(matn=f'✅ {id_}: YouTube audio yangilandi ({t}).\n{sahifa(id_)}\n<i>{E("; ".join(log))}</i>')
    return bajar, f'{id_}: YouTube audio (Telegram bot)'


def yukla_url(url, dst, max_mb=None):
    max_mb = max_mb or G.GITHUB_MAX_MB
    with requests.get(url, stream=True, timeout=600, headers={'User-Agent': 'kutubxona-bot/1.0'}) as r:
        r.raise_for_status()
        n = 0
        with open(dst, 'wb') as f:
            for ch in r.iter_content(1 << 20):
                n += len(ch)
                if n > max_mb * 1048576:
                    raise Xato(f'Havoladagi fayl {max_mb} MB dan katta.')
                f.write(ch)
    return dst


def tayyor_tozala(id_, nima):
    nima = nima.lower()
    if nima not in ('pdf', 'audio', 'youtube', 'muqova'):
        raise Xato(f'Nimani olib tashlay? /tozala {id_} pdf | audio | youtube | muqova')
    if nima == 'muqova':
        return tayyor_muqova_avto(id_)

    def bajar():
        wb, ws, hdr, rows = katalog(); d = kitob(rows, id_)
        if nima == 'pdf':
            for f in pdf_fayllar(id_):
                os.remove(f)
            for dd in glob.glob(os.path.join(REPO, 'pdf', f'{id_}-[0-9]')):
                shutil.rmtree(dd)
            G.setcell(ws, hdr, d['_row'], 'PDF manba', None)
        elif nima == 'audio':
            shutil.rmtree(os.path.join(REPO, 'audio', id_), ignore_errors=True)
        else:
            G.setcell(ws, hdr, d['_row'], 'Audio (YouTube)', None)
            G.setcell(ws, hdr, d['_row'], 'Audio qismlar soni', None)
        wb.save(G.KATALOG)
        log = qayta_yasash(id_)
        return dict(matn=f'✅ {id_}: {nima} olib tashlandi.\n{sahifa(id_)}\n<i>{E("; ".join(log))}</i>')
    return bajar, f'{id_}: {nima} olib tashlandi (Telegram bot)'


def tayyor_yangi(arg, muqova=None, qrsiz=False):
    q = [x.strip() for x in arg.split('|')]
    if len(q) < 2 or not q[0] or not q[1]:
        raise Xato('Format: /yangi Nomi | Muallif | tarjimon\n'
                   'Kamida nomi va muallif. Masalan: /yangi O\'tgan kunlar | Abdulla Qodiriy')
    nomi, muallif = q[0], q[1]
    tarj = q[2] if len(q) > 2 and q[2] else None

    def bajar():
        wb, ws, hdr, rows = katalog()
        for d in rows:
            if G.norm(s(d['Nomi'])) == G.norm(nomi) and G.norm(s(d['Muallif'])) == G.norm(muallif):
                raise Xato(f'Bu kitob allaqachon bor: {s(d["ID"])}. /kitob {s(d["ID"])}')
        n = max(int(s(d['ID'])[1:]) for d in rows if re.fullmatch(r'K\d{3}', s(d['ID']))) + 1
        id_ = f'K{n:03d}'
        d = {c: None for c in G.COLS}
        d.update({'ID': id_, 'Nomi': nomi, 'Muallif': muallif, 'Tarjimon': tarj, 'Holat': 'Yangi'})
        r = ws.max_row + 1
        for c in G.COLS:
            G.setcell(ws, hdr, r, c, d[c])
        wb.save(G.KATALOG)
        chromium()
        log = qur([id_], muqova_saqla=False)
        qr_huj = (os.path.join(REPO, 'qr', f'{id_}.png'), 'QR (stiker uchun)', f'{id_}-QR.png')
        if muqova:
            jp = muqova_ornat(id_, muqova, qrsiz)
            mq = 'Muqova: siz yuborgan fayl' + (' (QR kodsiz)' if qrsiz else ' (QR qo\'yildi)')
        else:
            jp = os.path.join(REPO, 'muqova', f'{id_}.jpg')
            mq = 'Muqova: avtomatik (nom + muallif + QR)'
        return dict(id=id_, avto_muqova=not muqova,
                    matn=f'✅ Yangi kitob: <b>{id_}</b> «{E(nomi)}» — {E(muallif)}\n{mq}'
                         + f'\n{sahifa(id_)}\n\nEndi shu ID bilan PDF yoki havolalarni yuboring (izohga «{id_}» yozing).',
                    rasmlar=[(jp, f'{id_} · muqova')],
                    hujjatlar=[qr_huj] + chop_hujjatlari(id_))
    return bajar, f'Yangi kitob: {nomi} (Telegram bot)'


YORDAM = """<b>Elektron kutubxona · admin bot</b>

<b>Kitobni topish</b>
/top Qodiriy — nom yoki muallif bo'yicha qidirish
/kitob K040 — kitob kartasi (muqova, fayllar)

<b>Muqova</b>
• Rasm yuboring, izohga <code>K040</code> yozing (yoki kitob kartasiga javob qiling). PDF muqova: izohga <code>K040 muqova</code> (1-beti olinadi). QR o'ng pastki burchakka o'zi qo'yiladi. QR kerak bo'lmasa: <code>K040 qrsiz</code>
• Sifatli bo'lishi uchun rasmni «Fayl» sifatida yuboring.
/muqova K040 — avtomatik muqovaga qaytarish
/nom K040 Yangi nom · /muallif K040 Yangi muallif

<b>Kitob fayllari</b>
• PDF yuboring, izohga <code>K040</code> — keyingi kitob bo'lib qo'shiladi. Aniq raqam: <code>K040 2</code> (bor bo'lsa almashtiradi)
• Audio (mp3/m4a/ogg) yuboring, izohga <code>K040</code> — keyingi qism bo'lib qo'shiladi. Aniq raqam: <code>K040 3</code> (bor bo'lsa almashtiradi)
• Bir nechta faylni ketma-ket yuborsangiz, ular yuborilgan tartibda joylanadi
• Havola: <code>K040 https://youtu.be/…</code> (bir nechta video yoki pleylist; pleylistdan keyin qismlar soni: <code>K040 https://youtube.com/playlist?list=… 12</code>)
• PDF havolasi: <code>K040 https://…/kitob.pdf</code>
/tozala K040 pdf | audio | youtube | muqova

<b>Yangi kitob</b>
/yangi Nomi | Muallif  (tarjima bo'lsa: <code>/yangi Nomi | Muallif | Tarjimon</code>)
• Muqovani ham birga: rasm yoki PDF yuboring, izohiga <code>/yangi Nomi | Muallif</code> yozing. Muqova bo'lmasa, avtomatik yasaladi.
• Har safar chop etish uchun muqova rasm (PNG) va A4 PDF ko'rinishida chatga keladi.

<b>Qoidalar</b>
• Fayl hajmi 2 GB gacha. 95 MB dan katta audio saytga bo'laklab qo'yiladi; 95 MB dan katta PDF qabul qilinmaydi (GitHub chegarasi).
• Har o'zgarishdan keyin sayt 1–2 daqiqada yangilanadi."""


def tahlil(msg, tg, tmp):
    """Xabarni amalga aylantiradi. Qaytaradi: None (javob berildi) yoki (bajar, commit_matn)."""
    chat = msg['chat']['id']
    text = msg.get('text') or msg.get('caption') or ''
    rep = msg.get('reply_to_message') or {}
    rep_text = rep.get('text') or rep.get('caption') or ''
    cmd, arg = buyruq(text)
    id_ = topid(arg if cmd else text) or topid(rep_text)

    if cmd in ('start', 'yordam', 'help'):
        return tg.xabar(chat, YORDAM)
    if cmd == 'top':
        return amal_top(arg, tg, chat)
    if cmd == 'yangi':
        f = fayl_turi(msg)
        if not f:
            return tayyor_yangi(arg)
        tur, fid, nom, hajm = f
        if tur not in ('rasm', 'pdf'):
            raise Xato('/yangi ga muqova sifatida faqat rasm yoki PDF biriktiriladi.')
        dst = os.path.join(tmp, re.sub(r'[^\w.\-]+', '_', nom)[-80:] or 'fayl')
        tg.yukla(fid, dst, hajm, chat, msg.get('message_id'))
        if tur == 'pdf':
            dst = pdf_birinchi_bet(dst, os.path.join(tmp, 'muqova.png'))
        arg = re.sub(r'\s*\bqr\s*siz\b', '', arg, flags=re.I)
        return tayyor_yangi(arg, muqova=dst, qrsiz=bool(re.search(r'qr\s*siz|qrsiz|без\s*qr', text, re.I)))
    if cmd in ('kitob', 'muqova', 'nom', 'muallif', 'tozala') and not id_:
        raise Xato(f'Kitob ID sini yozing, masalan: /{cmd} K040')
    if cmd == 'kitob':
        return amal_karta(id_, tg, chat)
    if cmd == 'muqova' and not fayl_turi(msg):
        return tayyor_muqova_avto(id_)
    if cmd in ('nom', 'muallif'):
        qiymat = re.sub(r'^\s*[Kk][ -]?\d{1,3}\s*', '', arg).strip()
        return tayyor_nom(id_, 'Nomi' if cmd == 'nom' else 'Muallif', qiymat)
    if cmd == 'tozala':
        nima = re.sub(r'^\s*[Kk][ -]?\d{1,3}\s*', '', arg).strip().split()
        return tayyor_tozala(id_, nima[0] if nima else '')
    if cmd:
        raise Xato(f'/{cmd} buyrug\'ini bilmayman. /yordam')

    f = fayl_turi(msg)
    if f:
        tur, fid, nom, hajm = f
        if not id_:
            raise Xato('Qaysi kitob uchun? Fayl izohiga kitob ID sini yozing (masalan K040) yoki kitob kartasiga javob qiling.')
        dst = os.path.join(tmp, re.sub(r'[^\w.\-]+', '_', nom)[-80:] or 'fayl')
        tg.yukla(fid, dst, hajm, chat, msg.get('message_id'))
        if tur == 'rasm':
            return tayyor_muqova_rasm(id_, dst, qrsiz=bool(re.search(r'qr\s*siz|qrsiz|без\s*qr', text, re.I)))
        if tur == 'pdf':
            if re.search(r'muqova', text, re.I):   # «K040 muqova» — PDF ning 1-beti muqova bo'ladi
                return tayyor_muqova_rasm(id_, pdf_birinchi_bet(dst, os.path.join(tmp, 'muqova.png')), qrsiz=bool(re.search(r'qr\s*siz|qrsiz|без\s*qr', text, re.I)))
            return tayyor_pdf(id_, dst, qism_raqami(text), nom)
        return tayyor_audio_fayl(id_, dst, nom, qism_raqami(text), msg.get('message_id'))

    urls = URL.findall(text)
    if urls:
        if not id_:
            raise Xato('Havola qaysi kitob uchun? Oldiga ID yozing: K040 https://...')
        if any(re.search(r'(youtube\.com|youtu\.be)/', u) for u in urls):
            return tayyor_youtube(id_, text)
        u = urls[0].rstrip(').,;')
        aext = os.path.splitext(re.sub(r'[?#].*', '', u).lower())[1]
        if aext in AUDIO_EXT:                       # to'g'ridan-to'g'ri audio havola (mp3/m4a/...)
            dst = yukla_url(u, os.path.join(tmp, 'havola' + aext), max_mb=MTPROTO_MAX_MB)
            return tayyor_audio_fayl(id_, dst, os.path.basename(dst), qism_raqami(text), msg.get('message_id'))
        dst = yukla_url(u, os.path.join(tmp, 'havola.pdf'))
        return tayyor_pdf(id_, dst, qism_raqami(text), u)
    if id_:
        return amal_karta(id_, tg, chat)
    return tg.xabar(chat, 'Tushunmadim. Buyruqlar ro\'yxati: /yordam')


# ================================================================ paket (mini app: bir yo'la bir nechta amal)
PAKET_MAX = 20


def tayyor_paket(msg, tg, tmp):
    """msg['paket'] — amallar ro'yxati: {'text': ...} yoki {'caption': ..., 'document'|'audio': ..., 'message_id': ...}.
    Matndagi YANGI so'zi paketdagi /yangi yaratgan kitob ID siga almashtiriladi. Hammasi bitta commit bo'ladi."""
    paket = [x for x in (msg.get('paket') or []) if isinstance(x, dict)][:PAKET_MAX]
    if not paket:
        raise Xato('Paket bo\'sh.')
    asos = {k: msg[k] for k in ('chat', 'from', 'date') if k in msg}

    def bajar():
        natija, yangi, yangi_nat = [], None, None
        for i, it in enumerate(paket):
            m = dict(asos, message_id=it.get('message_id') or msg.get('message_id'))
            for k in ('text', 'caption', 'document', 'audio', 'voice', 'photo'):
                if k in it:
                    m[k] = it[k]
            for k in ('text', 'caption'):
                if k in m and 'YANGI' in m[k]:
                    if not yangi:
                        natija.append(dict(matn=f'⚠️ {i + 1}-amal o\'tkazib yuborildi: yangi kitob yaratilmadi.'))
                        m = None; break
                    m[k] = m[k].replace('YANGI', yangi)
            if m is None:
                continue
            sub = os.path.join(tmp, f'p{i:02d}')
            os.makedirs(sub, exist_ok=True)
            try:
                r = tahlil(m, tg, sub)
                if not r:
                    continue
                nat = r[0]()
                if nat.get('id'):
                    yangi, yangi_nat = nat['id'], nat
                if yangi_nat and yangi_nat.get('avto_muqova') and nat.get('muqova_id') == yangi:
                    yangi_nat['rasmlar'] = []
                    yangi_nat['hujjatlar'] = yangi_nat['hujjatlar'][:1]   # faqat QR qoladi
                    yangi_nat['matn'] = yangi_nat['matn'].replace('Muqova: avtomatik (nom + muallif + QR)', 'Muqova: siz yuborgan fayl')
                natija.append(nat)
            except Xato as e:
                natija.append(dict(matn=f'⚠️ {i + 1}-amal: {e}'))
        return dict(matn='\n\n'.join(n['matn'] for n in natija) or 'Hech narsa o\'zgarmadi.',
                    rasmlar=[x for n in natija for x in n.get('rasmlar', [])],
                    hujjatlar=[x for n in natija for x in n.get('hujjatlar', [])])
    return bajar, f'Mini app: {len(paket)} ta amal (Telegram bot)'


# ================================================================ mini app ma'lumoti
KITOBLAR_JSON = os.path.join(REPO, 'admin', 'kitoblar.json')


def kitoblar_json():
    """Mini app (admin/) uchun kitoblar ro'yxati. Har o'zgarishdan keyin yangilanadi."""
    _, _, _, rows = katalog()
    out = []
    for d in rows:
        id_ = s(d['ID'])
        if not re.fullmatch(r'K\d{3}', id_):
            continue
        try:
            yt = G.audio_parse(d['Audio (YouTube)'])
        except ValueError:
            yt = None
        jp = os.path.join(REPO, 'muqova', f'{id_}.jpg')
        v = hashlib.md5(open(jp, 'rb').read()).hexdigest()[:8] if os.path.isfile(jp) else ''
        out.append({
            'id': id_, 'nomi': s(d['Nomi']), 'muallif': s(d['Muallif']), 'tarjimon': s(d['Tarjimon']),
            'pdf': len(pdf_fayllar(id_)), 'audio': len(G.audio_fayllar(id_)),
            'yt': s(d['Audio (YouTube)']), 'yt_tur': ('list' if yt and 'list' in yt else len(yt['ids']) if yt else 0),
            'qism': int(re.search(r'\d+', s(d['Audio qismlar soni'])).group()) if re.search(r'\d+', s(d['Audio qismlar soni'])) else None,
            'maxsus': bool(M.maxsus_manba(id_)), 'qrsiz': bool(M.maxsus_qrsiz(id_)) if M.maxsus_manba(id_) else False,
            'sahifa': os.path.isfile(os.path.join(REPO, 'k', id_, 'index.html')), 'v': v,
        })
    os.makedirs(os.path.dirname(KITOBLAR_JSON), exist_ok=True)
    with open(KITOBLAR_JSON, 'w', encoding='utf-8') as f:
        json.dump({'kitoblar': out}, f, ensure_ascii=False, separators=(',', ':'))
    return len(out)


# ================================================================ git
def git(*a, check=True):
    r = subprocess.run(['git', '-C', REPO, *a], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f'git {" ".join(a)}: {r.stderr.strip()[-400:]}')
    return r


def push_bilan(bajar, commit, push=True):
    """Boshqa bot xabari bir vaqtda push qilgan bo'lsa, eng yangi main ustida amalni qaytadan bajaradi.
    Kutish xatosida (oldingi qism hali kelmagan) KUTISH_MAX gacha kutib, qayta urinadi."""
    kutildi = 0
    for urinish in range(5):
        while True:
            if push:
                git('fetch', '--depth=1', 'origin', 'main')
                git('reset', '--hard', 'origin/main')
                git('clean', '-fdq', '--', '.', ':!tools/chiqish')
            try:
                nat = bajar()
                break
            except Kutish as e:
                if not push or kutildi >= KUTISH_MAX:
                    raise Xato(str(e))
                print(f'kutilmoqda ({kutildi} s): {e}', file=sys.stderr)
                time.sleep(KUTISH_QADAM); kutildi += KUTISH_QADAM
        kitoblar_json()
        if not git('status', '--porcelain').stdout.strip():
            return nat
        git('add', '-A')
        git('-c', 'user.name=Kutubxona bot', '-c', 'user.email=41898333+github-actions[bot]@users.noreply.github.com',
            'commit', '-qm', commit)
        if not push:
            return nat
        if git('push', 'origin', 'HEAD:main', check=False).returncode == 0:
            pages_build()
            return nat
        print(f'push rad etildi, qayta urinish {urinish + 2}', file=sys.stderr)
    raise Xato('Saytga yozib bo\'lmadi (5 urinish). Birozdan keyin qayta yuboring.')


def pages_build():
    tok, repo = os.environ.get('GITHUB_TOKEN'), os.environ.get('GITHUB_REPOSITORY')
    if tok and repo:
        try:
            requests.post(f'https://api.github.com/repos/{repo}/pages/builds', timeout=30,
                          headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github+json'})
        except requests.RequestException:
            pass


# ================================================================ asosiy
def ishla(update, tg, push=True):
    msg = update.get('message') or update.get('edited_message')
    if not msg:
        return
    chat, uid = msg['chat']['id'], (msg.get('from') or {}).get('id')
    admins = {x.strip() for x in os.environ.get('ADMIN_IDS', '').split(',') if x.strip()}
    if str(uid) not in admins:
        print(f'admin emas: {uid}', file=sys.stderr)
        return
    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = tayyor_paket(msg, tg, tmp) if msg.get('paket') else tahlil(msg, tg, tmp)
            if not r:
                return
            bajar, commit = r
            nat = push_bilan(bajar, commit, push)
            tg.xabar(chat, nat['matn'], reply=msg.get('message_id'))
            for p, c in nat.get('rasmlar', []):
                if os.path.isfile(p):
                    tg.rasm(chat, p, c)
            for p, c, n in nat.get('hujjatlar', []):
                if os.path.isfile(p):
                    tg.hujjat(chat, p, c, n)
        except Xato as e:
            tg.xabar(chat, '⚠️ ' + str(e), reply=msg.get('message_id'))
        except Exception as e:
            traceback.print_exc()
            tg.xabar(chat, f'❌ Kutilmagan xato: {E(type(e).__name__)}: {E(str(e)[:300])}\n'
                           'Hech narsa o\'zgartirilmadi. GitHub → Actions bo\'limida batafsil log bor.', reply=msg.get('message_id'))
            raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--update', help='Telegram update JSON fayli (sinov uchun)')
    ap.add_argument('--push-siz', action='store_true', help='commit qiladi, lekin push qilmaydi')
    ap.add_argument('--sinov', action='store_true', help='Telegram\'ga yubormaydi, nima yuborilishini chiqaradi')
    ap.add_argument('--json', action='store_true', help='faqat admin/kitoblar.json ni yangilaydi')
    a = ap.parse_args()
    if a.json:
        return print(kitoblar_json(), 'ta kitob ->', KITOBLAR_JSON)
    if a.update:
        upd = json.load(open(a.update, encoding='utf-8'))
    else:
        ev = json.load(open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8'))
        upd = ev['client_payload']['update']
    tg = TG(os.environ.get('BOT_TOKEN', ''), sinov=a.sinov)
    ishla(upd, tg, push=not a.push_siz)
    if a.sinov:
        for m in tg.yuborildi:
            print('TG>', m[0], json.dumps({k: v for k, v in m[1].items() if k != 'parse_mode'}, ensure_ascii=False)[:600], m[2])


if __name__ == '__main__':
    main()
