// Elektron kutubxona admin boti — Cloudflare Worker (Telegram webhook qabul qiluvchi).
// Vazifasi: Telegram xabarini qabul qiladi, admin ekanini tekshiradi, tezkor javob beradi
// va og'ir ishni GitHub Actions'ga (repository_dispatch) uzatadi.
//
// Secrets (Worker -> Settings -> Variables and Secrets):
//   BOT_TOKEN       BotFather bergan token
//   WEBHOOK_SECRET  ixtiyoriy uzun tasodifiy satr (setWebhook secret_token bilan bir xil)
//   ADMIN_IDS       adminlarning Telegram ID lari, vergul bilan: 123456789,987654321
//   GH_TOKEN        GitHub fine-grained token: faqat kutubxona repo, Contents: Read and write
//   GH_REPO         Abbosxon7978/kutubxona
//
// Mini app (admin/ sahifasi) API: POST /api (buyruq), POST /api/fayl (fayl yuklash).
// Har so'rov Telegram WebApp initData bilan keladi va BOT_TOKEN bo'yicha HMAC tekshiriladi.

const APP_URL = 'https://abbosxon7978.github.io/kutubxona/admin/?v=4';   // yangi versiyada raqamni oshiring (Telegram keshi)
const APP_ORIGIN = 'https://abbosxon7978.github.io';
const FAYL_MAX_MB = 49;   // Bot API orqali yuklash chegarasi 50 MB

const HELP = `<b>Elektron kutubxona · admin bot</b>

📱 /app — boshqaruv paneli (eng qulay usul)

/top Qodiriy — kitob qidirish
/kitob K040 — kitob kartasi

<b>Muqova:</b> rasm yuboring, izohga <code>K040</code> (PDF bo'lsa <code>K040 muqova</code>; QR o'zi qo'yiladi, kerak bo'lmasa <code>K040 qrsiz</code>). Sifat uchun «Fayl» sifatida yuboring.
/muqova K040 — avtomatik muqovaga qaytarish
/nom K040 … · /muallif K040 …

<b>Fayllar:</b> PDF yoki audio yuboring, izohga <code>K040</code> — keyingi qism bo'lib qo'shiladi. Aniq raqam: <code>K040 2</code> (bor bo'lsa almashtiradi)
<b>Havola:</b> <code>K040 https://youtu.be/…</code> yoki <code>K040 https://…/kitob.pdf</code>
/tozala K040 pdf | audio | youtube | muqova

<b>Yangi kitob:</b> /yangi Nomi | Muallif | Tarjimon (tarjimon ixtiyoriy). Muqova rasmi yoki PDF ni shu izoh bilan yuborsangiz, muqova shu bo'ladi

Fayl 2 GB gacha (katta audio saytga bo'laklab qo'yiladi). Har o'zgarishdan keyin sayt 1–2 daqiqada yangilanadi.
/id — Telegram ID ingiz`;

async function tg(env, method, body) {
  const r = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
  });
  return r.json().catch(() => ({}));
}

function say(env, chat_id, text, reply) {
  return tg(env, 'sendMessage', { chat_id, text, parse_mode: 'HTML', disable_web_page_preview: true,
    ...(reply ? { reply_parameters: { message_id: reply, allow_sending_without_reply: true } } : {}) });
}

async function dispatch(env, update) {
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/dispatches`, {
    method: 'POST',
    headers: { authorization: `Bearer ${env.GH_TOKEN}`, accept: 'application/vnd.github+json',
      'user-agent': 'kutubxona-bot', 'x-github-api-version': '2022-11-28', 'content-type': 'application/json' },
    body: JSON.stringify({ event_type: 'telegram', client_payload: { update } }),
  });
  return r.status;   // 204 = qabul qilindi
}

export async function handle(update, env) {
  const m = update.message || update.edited_message;
  if (!m || !m.chat) return;
  const chat = m.chat.id, uid = m.from && m.from.id, mid = m.message_id;
  const text = (m.text || m.caption || '').trim();
  const cmd = (text.match(/^\/([A-Za-z_]+)/) || [])[1]?.toLowerCase();
  const admins = String(env.ADMIN_IDS || '').split(',').map(s => s.trim()).filter(Boolean);

  if (cmd === 'id') return say(env, chat, `Sizning Telegram ID: <code>${uid}</code>`, mid);
  if (!admins.includes(String(uid))) {
    return say(env, chat, `Bu bot faqat kutubxona admini uchun.\nSizning ID: <code>${uid}</code>`, mid);
  }
  if (cmd === 'start' || cmd === 'yordam' || cmd === 'help' || cmd === 'app') {
    // Menyu tugmasi faqat admin chatiga o'rnatiladi (boshqalarga ko'rinmaydi)
    await tg(env, 'setChatMenuButton', { chat_id: chat,
      menu_button: { type: 'web_app', text: 'Kutubxona', web_app: { url: APP_URL } } });
    return tg(env, 'sendMessage', { chat_id: chat, text: cmd === 'app' ? '📱 Boshqaruv paneli:' : HELP, parse_mode: 'HTML',
      disable_web_page_preview: true,
      reply_markup: { inline_keyboard: [[{ text: '📚 Boshqaruv panelini ochish', web_app: { url: APP_URL } }]] } });
  }
  if (!text && !m.photo && !m.document && !m.audio && !m.voice) return say(env, chat, 'Tushunmadim. /yordam');

  const st = await dispatch(env, update);
  if (st === 204) {
    // /top va /kitob tez, boshqalari saytni qayta yasaydi
    if (!['top', 'kitob'].includes(cmd)) await say(env, chat, '⏳ Qabul qilindi, bajarilmoqda (odatda 1–2 daqiqa)…', mid);
  } else {
    await say(env, chat, `❌ GitHub'ga uzatib bo'lmadi (HTTP ${st}). GH_TOKEN muddati yoki ruxsatini tekshiring.`, mid);
  }
}

// ---------------------------------------------------------------- mini app API
const enc = new TextEncoder();
async function hmac(key, data) {
  const k = await crypto.subtle.importKey('raw', typeof key === 'string' ? enc.encode(key) : key,
    { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', k, enc.encode(data)));
}
const hex = b => [...b].map(x => x.toString(16).padStart(2, '0')).join('');

// https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
export async function tekshirInitData(initData, botToken, maxYosh = 86400) {
  const p = new URLSearchParams(initData || '');
  const hash = p.get('hash');
  if (!hash) return null;
  p.delete('hash');
  const dcs = [...p.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([k, v]) => `${k}=${v}`).join('\n');
  const secret = await hmac('WebAppData', botToken);
  const h = hex(await hmac(secret, dcs));
  if (h.length !== hash.length) return null;
  let farq = 0;
  for (let i = 0; i < h.length; i++) farq |= h.charCodeAt(i) ^ hash.charCodeAt(i);
  if (farq) return null;
  const sana = Number(p.get('auth_date') || 0);
  if (!sana || Date.now() / 1000 - sana > maxYosh) return null;
  try { return JSON.parse(p.get('user') || 'null'); } catch { return null; }
}

function cors(extra = {}) {
  return { 'access-control-allow-origin': APP_ORIGIN, 'access-control-allow-methods': 'POST, OPTIONS',
    'access-control-allow-headers': 'content-type, x-init-data', 'access-control-max-age': '86400', vary: 'origin', ...extra };
}
const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: cors({ 'content-type': 'application/json' }) });

export async function api(req, env, path) {
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: cors() });
  const isForm = (req.headers.get('content-type') || '').includes('multipart/form-data');
  let body, form;
  try { if (isForm) form = await req.formData(); else body = await req.json(); }
  catch { return json({ ok: false, xato: "So'rov noto'g'ri" }, 400); }
  const initData = req.headers.get('x-init-data') || (form ? form.get('initData') : body.initData);
  const user = await tekshirInitData(initData, env.BOT_TOKEN);
  if (!user) return json({ ok: false, xato: 'Telegram imzosi tasdiqlanmadi. Panelni bot ichidan qayta oching.' }, 401);
  const admins = String(env.ADMIN_IDS || '').split(',').map(s => s.trim()).filter(Boolean);
  if (!admins.includes(String(user.id))) return json({ ok: false, xato: 'Faqat kutubxona admini uchun.' }, 403);
  const uid = user.id;
  const from = { id: uid, is_bot: false, first_name: user.first_name || 'admin' };

  if (path === '/api' && body.amal === 'kitoblar') {
    // Pages keshisiz, eng yangi ro'yxat (bot push qilgan zahoti)
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/contents/admin/kitoblar.json?ref=main`, {
      headers: { authorization: `Bearer ${env.GH_TOKEN}`, accept: 'application/vnd.github.raw', 'user-agent': 'kutubxona-bot' } });
    if (!r.ok) return json({ ok: false, xato: `GitHub HTTP ${r.status}` }, 502);
    return new Response(await r.text(), { headers: cors({ 'content-type': 'application/json' }) });
  }

  if (path === '/api' && Array.isArray(body.paket)) {
    // Bir nechta amal (yangi kitob + PDF/audio fayllar + havolalar) — bitta GitHub ishga tushishi, bitta commit
    const paket = body.paket.slice(0, 20).map(x => {
      const it = { message_id: Number(x.message_id) || 0 };
      if (typeof x.text === 'string') it.text = x.text.slice(0, 3000);
      if (typeof x.caption === 'string') it.caption = x.caption.slice(0, 200);
      const d = x.document;
      if (d && typeof d.file_id === 'string') it.document = { file_id: d.file_id, file_name: String(d.file_name || 'fayl'),
        mime_type: String(d.mime_type || ''), file_size: Number(d.file_size) || 0 };
      return it;
    }).filter(it => it.text || it.document);
    if (!paket.length) return json({ ok: false, xato: "Paket bo'sh" }, 400);
    const r = await tg(env, 'sendMessage', { chat_id: uid, text: `📱 Paket: ${paket.length} ta amal\n` +
      paket.map((it, i) => `${i + 1}. ${it.text || (it.document.file_name + ' · ' + (it.caption || ''))}`).join('\n').slice(0, 3500),
      disable_web_page_preview: true });
    const mid = r.ok ? r.result.message_id : 0;
    const st = await dispatch(env, { message: { message_id: mid, date: Math.floor(Date.now() / 1000),
      chat: { id: uid, type: 'private' }, from, text: '📦', paket } });
    return st === 204 ? json({ ok: true }) : json({ ok: false, xato: `GitHub'ga uzatib bo'lmadi (HTTP ${st})` }, 502);
  }

  if (path === '/api') {
    const matn = String(body.matn || '').trim().slice(0, 3000);
    if (!matn) return json({ ok: false, xato: "Buyruq bo'sh" }, 400);
    // Chatda ham ko'rinsin: buyruq matnini bot o'zi yozib qo'yadi, natija shu xabarga javob bo'lib keladi
    const r = await tg(env, 'sendMessage', { chat_id: uid, text: '📱 ' + matn, disable_web_page_preview: true });
    const mid = r.ok ? r.result.message_id : 0;
    const st = await dispatch(env, { message: { message_id: mid, date: Math.floor(Date.now() / 1000), chat: { id: uid, type: 'private' }, from, text: matn } });
    return st === 204 ? json({ ok: true }) : json({ ok: false, xato: `GitHub'ga uzatib bo'lmadi (HTTP ${st})` }, 502);
  }

  if (path === '/api/fayl') {
    const f = form.get('file'), izoh = String(form.get('izoh') || '').trim().slice(0, 200);
    if (!f || typeof f === 'string') return json({ ok: false, xato: 'Fayl tanlanmagan' }, 400);
    if (f.size > FAYL_MAX_MB * 1048576) {
      return json({ ok: false, xato: `Fayl ${FAYL_MAX_MB} MB dan katta. Uni bot chatiga to'g'ridan-to'g'ri yuboring, izohga «${izoh}» yozing.` }, 413);
    }
    const fd = new FormData();
    fd.append('chat_id', String(uid));
    fd.append('caption', izoh);
    fd.append('disable_content_type_detection', 'true');
    fd.append('document', f, f.name || 'fayl');
    const r = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/sendDocument`, { method: 'POST', body: fd })
      .then(x => x.json()).catch(e => ({ ok: false, description: String(e) }));
    if (!r.ok) return json({ ok: false, xato: 'Telegram faylni qabul qilmadi: ' + (r.description || '') }, 502);
    if (form.get('faqat')) {   // paket uchun: faqat Telegram'ga yuklaydi, ishlov keyin bitta paketda
      const res = r.result, d = res.document || res.audio || {};
      return json({ ok: true, xabar: { message_id: res.message_id, caption: izoh, document: { file_id: d.file_id,
        file_name: d.file_name || f.name, mime_type: d.mime_type || f.type, file_size: d.file_size || f.size } } });
    }
    const msg = { ...r.result, from, caption: izoh };
    const st = await dispatch(env, { message: msg });
    return st === 204 ? json({ ok: true }) : json({ ok: false, xato: `GitHub'ga uzatib bo'lmadi (HTTP ${st})` }, 502);
  }
  return json({ ok: false, xato: 'topilmadi' }, 404);
}

export default {
  async fetch(req, env, ctx) {
    const path = new URL(req.url).pathname;
    if (path === '/api' || path === '/api/fayl') return api(req, env, path).catch(e => json({ ok: false, xato: String(e) }, 500));
    if (req.method !== 'POST') return new Response('Elektron kutubxona bot: ishlayapti');
    if (env.WEBHOOK_SECRET && req.headers.get('x-telegram-bot-api-secret-token') !== env.WEBHOOK_SECRET) {
      return new Response('forbidden', { status: 403 });
    }
    let update;
    try { update = await req.json(); } catch { return new Response('bad json', { status: 400 }); }
    ctx.waitUntil(handle(update, env).catch(e => console.error(e)));
    return new Response('ok');   // Telegram'ga darhol 200, aks holda u qayta yuboradi
  },
};
