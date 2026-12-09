# Admin bot (Telegram)

Kutubxona admini Telegram orqali saytni yangilaydi: muqova almashtiradi, PDF, audio va havolalarni qo'shadi, yangi kitob ochadi.

## Qanday ishlaydi

```
Admin (Telegram) ──> Cloudflare Worker ──repository_dispatch──> GitHub Actions (bot.yml)
        ^              (webhook, admin tekshiruvi,             tools/bot/ishlov.py:
        |               "⏳ qabul qilindi")                     katalog.xlsx + generator -> git push main
        └──────────────────── natija, muqova rasmi, QR ─────────┘                 └──> GitHub Pages (1–2 daqiqa)
```

| Qism | Qayerda ishlaydi | Narxi |
|---|---|---|
| `worker/worker.js` | Cloudflare Workers (doim yoniq, webhook) | Bepul reja: kuniga 100 000 so'rov |
| `ishlov.py` + `.github/workflows/bot.yml` | GitHub Actions | Ochiq repo uchun bepul |

Kompyuter yoqilgan bo'lishi shart emas.

## Mini app (boshqaruv paneli)

Botda chap pastdagi «Kutubxona» menyu tugmasi yoki `/app` buyrug'i panelni ochadi:
`https://abbosxon7978.github.io/kutubxona/admin/` (sahifa `admin/index.html`).

- Kitoblar ro'yxati `admin/kitoblar.json` dan o'qiladi. Uni bot har o'zgarishdan keyin yangilaydi;
  qo'lda: `python tools/bot/ishlov.py --json`.
- Panel tugmalari oddiy bot buyruqlariga aylanadi va Worker'ning `POST /api` manziliga yuboriladi
  (bot chatida «📱 /nom K040 …» ko'rinishida chiqadi, natija shu xabarga javob bo'lib keladi).
- Fayllar `POST /api/fayl` orqali: Worker faylni bot chatiga hujjat qilib yuboradi va xuddi admin yuborgandek
  GitHub'ga uzatadi. Panel orqali 49 MB gacha (Bot API yuklash chegarasi), kattasini chatga to'g'ridan-to'g'ri yuboring.
- Har so'rovdagi Telegram `initData` imzosi BOT_TOKEN bilan HMAC orqali tekshiriladi (24 soatdan eski bo'lmasin),
  foydalanuvchi ADMIN_IDS da bo'lishi shart. Sahifa ochiq bo'lsa ham, Telegram'siz hech narsani o'zgartirib bo'lmaydi.
- Bir nechta fayl/havola (yangi kitob formasida ham) **paket** bo'lib ketadi: fayllar `POST /api/fayl` (`faqat=1`) bilan
  Telegram'ga yuklanadi, so'ng `POST /api {paket:[...]}` bitta GitHub ishga tushishi va bitta commit beradi.
  Paketdagi `YANGI` so'zi o'sha paketdagi `/yangi` yaratgan ID ga almashadi. Huquq qorovuli har bir element uchun ishlaydi.
- To'g'ridan-to'g'ri audio havola (`K040 https://…/qism.mp3`) ham qabul qilinadi (faqat jamoat mulki).
- Menyu tugmasini Worker o'zi o'rnatadi: admin `/start` yoki `/app` yozganda, faqat o'sha admin chatiga (`setChatMenuButton`).

## Buyruqlar

| Xabar | Natija |
|---|---|
| `/top Qodiriy` | Kitob qidirish |
| `/kitob K040` | Kitob kartasi: muqova, huquq, PDF/audio soni. Kartaga **javob qilib** fayl yuborsangiz, ID yozish shart emas |
| Rasm + izoh `K040` | Muqova almashadi, QR o'ng pastki burchakka qo'yiladi. `K040 qrsiz` — QR siz. Chop etish uchun 1600×2400 PNG qaytariladi |
| `/muqova K040` | Avtomatik muqovaga qaytish (nom + muallif + QR) |
| `/nom K040 …`, `/muallif K040 …` | Katalog, sahifa sarlavhasi va avtomatik muqova yangilanadi |
| PDF + izoh `K040` (`K040 2` — 2-kitob) | PDF saytga, 5 MB dan kattasi telefon uchun bo'laklanadi |
| Audio (mp3/m4a/ogg) + izoh `K040` | Keyingi qism bo'lib sahifaga pleyer qo'shiladi |
| `K040 https://youtu.be/…` | YouTube audio almashadi (bir nechta video yoki pleylist; pleylistdan keyin qismlar soni) |
| `K040 https://…/kitob.pdf` | PDF havoladan yuklanadi (95 MB gacha) |
| `/tozala K040 pdf\|audio\|youtube\|muqova` | Olib tashlash |
| `/yangi Nomi \| Muallif` (vafot yili ixtiyoriy) | Yangi kitob: keyingi ID, sahifa, muqova, QR |
| `/yil K040 1938` (tarjima: `/yil K040 1938 1950`) | Vafot yilini yozadi, huquq holatini o'zi aniqlaydi |
| `/id` | O'z Telegram ID ingiz |

## Qoidalar (bot o'zi tekshiradi)

- PDF va audio **fayl** faqat jamoat mulki kitoblariga (katalogda Huquq = Jamoat mulki, muallif va tarjimon vafot etganiga 70 yildan oshgan). Himoyadagi kitobga faqat YouTube havolasi.
- K001–K038 kabi saytida PDF bor, lekin huquqi tasdiqlanmagan kitoblarda bot sahifani qayta yasamaydi (aks holda PDF yo'qoladi). Muqova va nomni o'zgartirish ishlaydi.
- Fayl 2 GB gacha. 20 MB gacha Bot API bilan, kattasi MTProto (Telethon, bot tokeni bilan) orqali olinadi — buning uchun `TG_API_ID` va `TG_API_HASH` secrets kerak.
- GitHub bitta faylni 100 MB gacha qabul qiladi: 95 MB dan katta audio ffmpeg bilan (qayta kodlamasdan) bo'laklarga bo'linadi; 95 MB dan katta PDF qabul qilinmaydi.
- Admin yuborgan muqova `tools/muqova-maxsus/` da saqlanadi va `kutubxona.py qur` uni qayta yozmaydi.
- Bir vaqtda bir nechta xabar kelsa, har biri eng yangi `main` ustida qayta bajariladi (5 urinish).

## Bir martalik sozlash

1. **Bot**: Telegram'da @BotFather → `/newbot` → nom bering → **token**ni saqlang.
2. **GitHub token** (Worker GitHub'ga signal berishi uchun): github.com → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
   Repository access: *Only select repositories* → `kutubxona`. Permissions → Repository → **Contents: Read and write**. Muddat: 1 yil.
3. **GitHub secrets**: repo `kutubxona` → Settings → Secrets and variables → Actions → New repository secret:
   - `BOT_TOKEN` — 1-qadamdagi token
   - `ADMIN_IDS` — adminlarning Telegram ID lari, vergul bilan (bilmasangiz, 6-qadamdan keyin botga `/id` yozing)
   - `TG_API_ID`, `TG_API_HASH` — 20 MB dan katta fayllar uchun. my.telegram.org → API development tools (Telethon uchun olgan qiymatlaringiz ham bo'ladi)
4. **Cloudflare Worker**: dash.cloudflare.com (bepul ro'yxatdan o'tish) → Workers & Pages → Create → Hello World → nomi `kutubxona-bot` → Deploy → **Edit code** → `worker.js` mazmunini to'liq qo'ying → Deploy.
5. Worker → Settings → **Variables and Secrets**:
   - `GH_REPO` (Text): `Abbosxon7978/kutubxona`
   - `BOT_TOKEN`, `GH_TOKEN`, `ADMIN_IDS`, `WEBHOOK_SECRET` (Secret). `WEBHOOK_SECRET` — o'zingiz o'ylab topgan 30–60 belgili tasodifiy satr (faqat harf, raqam, `_`, `-`).
6. **Webhook**: brauzerda oching (TOKEN, manzil va SECRET ni o'zingiznikiga almashtiring):
   ```
   https://api.telegram.org/botTOKEN/setWebhook?url=https://kutubxona-bot.SIZNING-NOM.workers.dev&secret_token=SECRET&allowed_updates=["message"]
   ```
   Javob `"ok":true` bo'lishi kerak.
7. Botga `/start` yozing. ID ingiz `ADMIN_IDS` da bo'lmasa, bot ID ni ko'rsatadi — uni 3- va 5-qadamdagi `ADMIN_IDS` ga yozing.

Tekshirish: `/kitob K040` → 30–60 soniyada karta keladi. Xato bo'lsa, GitHub → Actions → «Telegram admin bot» logida sabab yoziladi va bot ham xabar beradi.

## Mahalliy sinov

```
python tools/bot/ishlov.py --update xabar.json --push-siz --sinov
```
`--sinov` Telegram'ga hech narsa yubormaydi, `--push-siz` commit qiladi, lekin push qilmaydi.
