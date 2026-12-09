# Kitob qo'shish generatori

Saytga yangi kitob qo'shish endi bitta jadval qatori va bitta buyruq bilan bajariladi.

```
katalog.xlsx (Kitoblar varag'i)  ->  python tools/kutubxona.py qur  ->  k/K092/  muqova/K092.jpg  qr/K092.png  pdf/K092-1.pdf
                                                                      index.html (plitka + "N ta kitob")
                                                                      oqish/index.html (BOOKS, bo'laklar)
```

## Telegram admin bot

Muqova, PDF, audio va havolalarni Telegram orqali qo'shish: [`tools/bot/README.md`](bot/README.md).

## Fayllar

| Fayl | Vazifasi |
|---|---|
| `tools/katalog.xlsx` | Asosiy katalog. Varaqlar: **Kitoblar** (saytdagi har bir kitob), **Xulosa** (formulalar bilan hisob) |
| `tools/kutubxona.py` | Generator: `tekshir`, `qur`, `katalog-tikla` |
| `tools/muqova.py` | Faqat muqova: nom + muallif -> SVG, PNG (chop uchun 2560x3840), JPG (sayt uchun 600x900) |
| `tools/wikisource_pdf.py` | Wikisource matnidan A5 PDF (to'q ko'k titul beti bilan) |
| `tools/assets/` | Fon, UTY logosi, shriftlar (SIL OFL) |

## Yangi kitob qo'shish

1. `katalog.xlsx` -> **Kitoblar** varag'iga qator qo'shing:

| Ustun | Nima yoziladi |
|---|---|
| ID | Keyingi raqam: K092, K093 … (QR shu manzilga olib boradi, keyin o'zgartirmang) |
| Nomi, Muallif | Muqova va sahifa shundan yasaladi |
| Tarjimon | Tarjima bo'lsa |
| PDF manba | Fayl yo'li (`Shaxsiy-ulashilmagan\Ufq - Said Ahmad\Ufq.pdf`), havola (`https://...pdf`) yoki `wikisource:Sahifa_nomi`. To'plam: `wikisource:Vanka + G‘am`. Bir necha kitob (1-kitob, 2-kitob): `;` bilan |
| Audio (YouTube) | Bitta video, bir nechta video (har biri yangi qatorda yoki `;` bilan) yoki pleylist havolasi |
| Audio qismlar soni | Pleylist bo'lsa, qismlar soni (raqamli tugmalar uchun) |
| Izoh | Sahifada ko'rinadigan qisqa tavsif |
| Holat | `Yangi` |

2. Buyruq:

```
python tools/kutubxona.py qur --sinov      # avval nima bo'lishini ko'ring
python tools/kutubxona.py qur --baza "E:\OneDrive\Ishlanmalar\Elektron kutubxona"
python tools/kutubxona.py tekshir
git add -A && git commit -m "K092 qo'shildi" && git push
```

`qur` tugagach Holat `Saytda` ga o'zgaradi, Sahifa turi va havola yoziladi. Chop etish uchun muqova: `tools/chiqish/muqova/K092.png`.

## O'quvchilar uchun yuklab olish sahifasi (`yuklash/`)

`qur` har safar `yuklash/index.html` ni ham qayta yasaydi; alohida: `python tools/kutubxona.py yuklash`.
Ro'yxatga PDF fayli saytda bor va ID K039 dan boshlab bo'lgan kitoblar kiradi.
K001–K038 PDF lari haqida qaror hali yo'q, shuning uchun ular (K024, K035 ham) ro'yxatda ko'rsatilmaydi (`ESKI_OXIRGI = 38`).

## OneDrive bazasi

| Papka | Nima saqlanadi | Ulashish |
|---|---|---|
| `Elektron kutubxona\Elektron kitoblar\` | K001–K038 asl PDF lari | |
| `Elektron kutubxona\Shaxsiy-ulashilmagan\` | Ulashilmaydigan PDF va audiolar | Ulashilmaydi |
| `Elektron kutubxona\yangi-kitoblar\` | Wikisource matnidan yasalgan PDF lar | |

`PDF manba` da nisbiy yo'l yozilsa, u `--baza` papkasiga nisbatan olinadi.

## Kompyuterda bir martalik o'rnatish

```
pip install -r tools/requirements.txt
playwright install chromium
```

## Texnik eslatmalar

- 5 MB dan katta PDF telefonda ochilishi uchun `pdf/K0xx-1/c01.pdf …` 40 betlik bo'laklarga bo'linadi, ro'yxat `oqish/index.html` dagi `CH` ga yoziladi.
- GitHub 100 MB dan katta faylni qabul qilmaydi; 95 MB dan katta PDF rad etiladi.
- `index.html` va `oqish/index.html` har `qur` da katalogdan qayta yig'iladi. Eski (K001–K091) sahifalar qayta yozilmaydi, faqat `Qayta yasash` holatidagilar.
- GitHub Pages HTML ni ~10 daqiqa keshlaydi.
