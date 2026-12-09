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

const HELP = `<b>Elektron kutubxona · admin bot</b>

/top Qodiriy — kitob qidirish
/kitob K040 — kitob kartasi

<b>Muqova:</b> rasm yuboring, izohga <code>K040</code> (QR o'zi qo'yiladi; kerak bo'lmasa <code>K040 qrsiz</code>). Sifat uchun «Fayl» sifatida yuboring.
/muqova K040 — avtomatik muqovaga qaytarish
/nom K040 … · /muallif K040 …

<b>Fayllar:</b> PDF yoki audio yuboring, izohga <code>K040</code> (2-kitob PDF: <code>K040 2</code>)
<b>Havola:</b> <code>K040 https://youtu.be/…</code> yoki <code>K040 https://…/kitob.pdf</code>
/tozala K040 pdf | audio | youtube | muqova
/yil K040 1938 — muallif vafot yili

<b>Yangi kitob:</b> /yangi Nomi | Muallif (vafot yili ixtiyoriy)

PDF va audio FAYL faqat jamoat mulki kitoblariga qabul qilinadi. Himoyadagi kitobga faqat YouTube havolasi.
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
  if (cmd === 'start' || cmd === 'yordam' || cmd === 'help') return say(env, chat, HELP);
  if (!text && !m.photo && !m.document && !m.audio && !m.voice) return say(env, chat, 'Tushunmadim. /yordam');

  const st = await dispatch(env, update);
  if (st === 204) {
    // /top va /kitob tez, boshqalari saytni qayta yasaydi
    if (!['top', 'kitob'].includes(cmd)) await say(env, chat, '⏳ Qabul qilindi, bajarilmoqda (odatda 1–2 daqiqa)…', mid);
  } else {
    await say(env, chat, `❌ GitHub'ga uzatib bo'lmadi (HTTP ${st}). GH_TOKEN muddati yoki ruxsatini tekshiring.`, mid);
  }
}

export default {
  async fetch(req, env, ctx) {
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
