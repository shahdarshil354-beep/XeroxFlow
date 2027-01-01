/**
 * XeroxFlow Local WhatsApp Linked-Devices QR Bridge
 *
 * Connects your existing WhatsApp account (+91 88490 19419) directly to XeroxFlow
 * by scanning a QR code once (WhatsApp -> Linked Devices -> Link a device).
 *
 * Safety:
 *  - Ignores group chats, status updates, and self-sent bot echoes (no loops).
 *  - Preserves ALL 10 XeroxFlow printing safety rules (NEVER prints without exact START).
 *  - Talks ONLY to localhost (127.0.0.1:8765) using a local auto-generated bridge token.
 */
const fs = require('fs');
const path = require('path');
const pino = require('pino');
const qrcode = require('qrcode-terminal');
const { Boom } = require('@hapi/boom');
const {
  default: makeWASocket,
  useMultiFileAuthState,
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
} = require('@whiskeysockets/baileys');

const BACKEND_URL = (process.env.XEROXFLOW_URL || 'http://127.0.0.1:8765').replace(/\/+$/, '');
const AUTH_DIR = path.join(__dirname, 'auth_info');
const SECRET_FILE = path.resolve(__dirname, '..', 'backend', 'data', 'bridge_secret.txt');

const logger = pino({ level: 'silent' });
let activeSock = null;
let outboxTimer = null;

function readBridgeSecret() {
  if (process.env.XEROXFLOW_BRIDGE_SECRET) return process.env.XEROXFLOW_BRIDGE_SECRET.trim();
  if (fs.existsSync(SECRET_FILE)) {
    return fs.readFileSync(SECRET_FILE, 'utf-8').trim();
  }
  return '';
}

function bridgeHeaders(extra = {}) {
  const secret = readBridgeSecret();
  return {
    'X-Bridge-Secret': secret,
    ...extra,
  };
}

function phoneFromJid(jid) {
  return String(jid || '').split('@')[0].split(':')[0].replace(/\D+/g, '');
}

async function waitForBackend() {
  for (let i = 0; i < 30; i++) {
    try {
      const r = await fetch(`${BACKEND_URL}/api/health`);
      if (r.ok && readBridgeSecret()) return true;
    } catch {
      // keep waiting
    }
    if (i === 0) console.log(`[XeroxFlow Bridge] Waiting for XeroxFlow backend at ${BACKEND_URL}...`);
    await new Promise((res) => setTimeout(res, 1500));
  }
  return false;
}

async function ensureLocalBridgeMode() {
  try {
    await fetch(`${BACKEND_URL}/api/bridge/heartbeat`, {
      method: 'POST',
      headers: bridgeHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ connected: true }),
    });
  } catch {
    // ignore transient error
  }
}

async function sendTextToBackend(phone, name, text, msgId) {
  const resp = await fetch(`${BACKEND_URL}/api/bridge/text`, {
    method: 'POST',
    headers: bridgeHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      phone,
      name,
      text,
      external_message_id: msgId,
    }),
  });
  if (!resp.ok) {
    const errText = await resp.text();
    throw new Error(`Backend /api/bridge/text HTTP ${resp.status}: ${errText}`);
  }
  return resp.json();
}

async function sendDocumentToBackend(phone, name, filename, caption, buffer, mimeType, msgId) {
  const fd = new FormData();
  fd.append('phone', phone);
  fd.append('name', name);
  fd.append('caption', caption || '');
  fd.append('external_message_id', msgId || '');
  fd.append('file', new Blob([buffer], { type: mimeType || 'application/octet-stream' }), filename);

  const resp = await fetch(`${BACKEND_URL}/api/bridge/document`, {
    method: 'POST',
    headers: bridgeHeaders(),
    body: fd,
  });
  if (!resp.ok) {
    const errText = await resp.text();
    throw new Error(`Backend /api/bridge/document HTTP ${resp.status}: ${errText}`);
  }
  return resp.json();
}

async function pollOutboxLoop() {
  if (!activeSock) return;
  try {
    const resp = await fetch(`${BACKEND_URL}/api/bridge/outbox`, {
      headers: bridgeHeaders(),
    });
    if (!resp.ok) return;
    const data = await resp.json();
    const items = data.messages || [];
    const ackIds = [];
    for (const item of items) {
      const digits = String(item.to_phone || '').replace(/\D+/g, '');
      if (!digits) continue;
      const jid = `${digits}@s.whatsapp.net`;
      try {
        await activeSock.sendMessage(jid, { text: String(item.body || '') });
        ackIds.push(item.id);
        console.log(`[Reply -> +${digits}] ${String(item.body).replace(/\n/g, ' | ').slice(0, 110)}`);
      } catch (err) {
        console.error(`[Reply ERROR -> +${digits}]`, err.message);
      }
    }
    if (ackIds.length > 0) {
      await fetch(`${BACKEND_URL}/api/bridge/outbox/ack`, {
        method: 'POST',
        headers: bridgeHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ ids: ackIds }),
      });
    }
  } catch {
    // backend restarting / offline
  }
}

function guessImageExt(mime) {
  if (!mime) return '.jpg';
  if (mime.includes('png')) return '.png';
  if (mime.includes('webp')) return '.webp';
  return '.jpg';
}

async function startBridge() {
  const ready = await waitForBackend();
  if (!ready) {
    console.error('[XeroxFlow Bridge] Could not reach backend or missing bridge_secret.txt. Start scripts\\start_xeroxflow.bat first!');
    process.exit(1);
  }

  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestBaileysVersion().catch(() => ({ version: undefined }));

  const sock = makeWASocket({
    version,
    auth: state,
    logger,
    printQRInTerminal: false,
    browser: ['XeroxFlow Print Shop', 'Chrome', '1.0.0'],
  });

  activeSock = sock;
  sock.ev.on('creds.update', saveCreds);

  sock.ev.on('connection.update', async (update) => {
    const { connection, lastDisconnect, qr } = update;

    if (qr) {
      console.clear();
      console.log('==============================================================');
      console.log('  SCAN THIS QR CODE WITH YOUR WHATSAPP PHONE');
      console.log('  WhatsApp -> Menu (⋮) / Settings -> Linked Devices -> Link');
      console.log('==============================================================\n');
      qrcode.generate(qr, { small: true });
      console.log('\nWaiting for scan... (This QR links your WhatsApp to XeroxFlow)');
    }

    if (connection === 'open') {
      console.log('\n==============================================================');
      console.log('  CONNECTED! Your WhatsApp is now linked to XeroxFlow!');
      console.log('  Anyone who sends a PDF/photo + instructions + START');
      console.log('  will appear live in http://127.0.0.1:8765');
      console.log('==============================================================\n');
      await ensureLocalBridgeMode();
      if (outboxTimer) clearInterval(outboxTimer);
      outboxTimer = setInterval(pollOutboxLoop, 1500);
    }

    if (connection === 'close') {
      if (outboxTimer) {
        clearInterval(outboxTimer);
        outboxTimer = null;
      }
      const statusCode = new Boom(lastDisconnect?.error)?.output?.statusCode;
      const shouldReconnect = statusCode !== DisconnectReason.loggedOut;
      console.log(`[XeroxFlow Bridge] Connection closed (code ${statusCode}). Reconnecting: ${shouldReconnect}`);
      if (shouldReconnect) {
        setTimeout(() => startBridge().catch(console.error), 3000);
      } else {
        console.log('[XeroxFlow Bridge] Logged out from phone. Delete wa_bridge\\auth_info and restart to scan again.');
      }
    }
  });

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    if (type !== 'notify') return;

    for (const msg of messages) {
      try {
        if (!msg.message) continue;
        const jid = msg.key?.remoteJid || '';
        // Ignore status updates, newsletters, and group chats (avoid accidental group printing!)
        if (!jid || jid === 'status@broadcast' || jid.endsWith('@g.us') || jid.endsWith('@newsletter')) continue;
        // Ignore our own outbound/echo messages to prevent infinite reply loops
        if (msg.key?.fromMe) continue;

        const phone = phoneFromJid(jid);
        const name = msg.pushName || `+${phone}`;
        const msgId = msg.key?.id || undefined;
        const m = msg.message;

        // Unwrap ephemeral / viewOnce containers if present
        const inner =
          m.ephemeralMessage?.message ||
          m.viewOnceMessage?.message ||
          m.viewOnceMessageV2?.message ||
          m;

        // 1. Document (PDF, etc.)
        if (inner.documentMessage) {
          const docMsg = inner.documentMessage;
          const filename = docMsg.fileName || `whatsapp_doc_${Date.now()}.pdf`;
          const caption = docMsg.caption || '';
          console.log(`[Document <- +${phone} (${name})] ${filename} ${caption ? `| "${caption}"` : ''}`);
          const buffer = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });
          await sendDocumentToBackend(phone, name, filename, caption, buffer, docMsg.mimetype, msgId);
          await pollOutboxLoop();
          continue;
        }

        // 2. Image / Photo
        if (inner.imageMessage) {
          const imgMsg = inner.imageMessage;
          const ext = guessImageExt(imgMsg.mimetype);
          const filename = `whatsapp_photo_${Date.now()}${ext}`;
          const caption = imgMsg.caption || '';
          console.log(`[Image <- +${phone} (${name})] ${filename} ${caption ? `| "${caption}"` : ''}`);
          const buffer = await downloadMediaMessage(msg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });
          await sendDocumentToBackend(phone, name, filename, caption, buffer, imgMsg.mimetype, msgId);
          await pollOutboxLoop();
          continue;
        }

        // 3. Text Message
        const text =
          inner.conversation ||
          inner.extendedTextMessage?.text ||
          '';
        if (text.trim()) {
          console.log(`[Text <- +${phone} (${name})] ${text.trim()}`);
          await sendTextToBackend(phone, name, text.trim(), msgId);
          await pollOutboxLoop();
        }
      } catch (err) {
        console.error('[XeroxFlow Bridge] Message error:', err.message);
      }
    }
  });
}

startBridge().catch((err) => {
  console.error('[XeroxFlow Bridge] Fatal error:', err);
  process.exit(1);
});
