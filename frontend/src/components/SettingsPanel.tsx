import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  KeyRound,
  MessageSquare,
  RefreshCw,
  Save,
  ShieldCheck,
  Store,
  Trash2,
  WifiOff,
} from 'lucide-react';
import { api, formatDateTime } from '../api';
import type { HubClientStatus, ShopSettings } from '../types';
import { CounterQrCard } from './CounterQrCard';

interface Props {
  onNotice: (msg: string) => void;
  onSettingsChanged: () => void;
}

export function SettingsPanel({ onNotice, onSettingsChanged }: Props) {
  const [settings, setSettings] = useState<ShopSettings | null>(null);
  const [hubStatus, setHubStatus] = useState<HubClientStatus | null>(null);
  const [hubApiKey, setHubApiKey] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [qrVersion, setQrVersion] = useState('1');

  const [currPwd, setCurrPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');

  const loadAll = async () => {
    const [sRes, hRes] = await Promise.all([api.settings(), api.hubStatus()]);
    setSettings(sRes.settings);
    setHubStatus(hRes);
  };

  useEffect(() => {
    loadAll().catch(() => {});
  }, []);

  if (!settings) return <div className="p-8 text-sm text-slate-500">Loading settings...</div>;

  const set = <K extends keyof ShopSettings>(k: K, v: ShopSettings[K]) => {
    setSettings((prev) => (prev ? { ...prev, [k]: v } : prev));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const updates: Partial<ShopSettings> = {
        shop_name: settings.shop_name,
        shop_address: settings.shop_address,
        shop_phone: settings.shop_phone,
        shop_gstin: settings.shop_gstin,
        whatsapp_mode: settings.whatsapp_mode,
        hub_url: settings.hub_url,
        hub_shop_code: (settings.hub_shop_code || '').trim().toUpperCase(),
        hub_whatsapp_number: settings.hub_whatsapp_number,
        whatsapp_phone_number_id: settings.whatsapp_phone_number_id,
        whatsapp_verify_token: settings.whatsapp_verify_token,
        whatsapp_api_version: settings.whatsapp_api_version,
        strict_instruction_confirmation: settings.strict_instruction_confirmation,
        retention_hours: Number(settings.retention_hours) || 24,
        simulate_print_seconds: Number(settings.simulate_print_seconds) || 1.2,
      };
      if (hubApiKey.trim()) updates.hub_api_key = hubApiKey.trim();
      if (accessToken.trim()) updates.whatsapp_access_token = accessToken.trim();
      if (appSecret.trim()) updates.whatsapp_app_secret = appSecret.trim();

      await api.saveSettings(updates);
      setHubApiKey('');
      setAccessToken('');
      setAppSecret('');
      await loadAll();
      setQrVersion(String(Date.now()));
      onSettingsChanged();
      onNotice('Settings saved successfully.');
    } finally {
      setSaving(false);
    }
  };

  const handleSyncHub = async () => {
    setSyncing(true);
    try {
      // Save any pending Hub fields first so user doesn't have to click twice
      const updates: Partial<ShopSettings> = {
        whatsapp_mode: 'managed_hub',
        hub_url: settings.hub_url,
        hub_shop_code: (settings.hub_shop_code || '').trim().toUpperCase(),
        hub_whatsapp_number: settings.hub_whatsapp_number,
      };
      if (hubApiKey.trim()) updates.hub_api_key = hubApiKey.trim();
      await api.saveSettings(updates);
      setHubApiKey('');

      const res = await api.hubSyncNow();
      await loadAll();
      setQrVersion(String(Date.now()));
      onSettingsChanged();
      if (res.ok) {
        onNotice(`Connected to XeroxFlow Hub (${res.shop_code})! Synced ${res.sync?.processed ?? 0} new message(s).`);
      } else {
        onNotice(`Hub check failed: ${res.error || 'Unable to connect'}`);
      }
    } finally {
      setSyncing(false);
    }
  };

  const handleChangePwd = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.changePassword(currPwd, newPwd);
      setCurrPwd('');
      setNewPwd('');
      onNotice('Owner password updated successfully.');
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to change password');
    }
  };

  const handleCleanup = async () => {
    const res = await api.runRetention();
    onNotice(`Retention cleanup done: removed ${res.deleted_uploads} uploads & ${res.deleted_previews} previews.`);
  };

  const waLink =
    hubStatus?.wa_qr_link ||
    `https://wa.me/${(settings.hub_whatsapp_number || '918849019419').replace(/\D+/g, '')}?text=${(settings.hub_shop_code || 'SHOP101').toUpperCase()}`;

  return (
    <div className="max-w-4xl space-y-5">
      <form onSubmit={handleSave} className="space-y-5">
        {/* WhatsApp Connection Mode Selector (Simple first!) */}
        <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
            <MessageSquare className="h-5 w-5 text-emerald-600" />
            <div>
              <h2 className="text-base font-bold text-slate-900">WhatsApp Connection Mode</h2>
              <p className="text-xs text-slate-500">
                Shop owners should use <strong>Shared WhatsApp (Easy Mode)</strong> — zero Meta Developer setup required.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {[
              {
                key: 'local_bridge' as const,
                badge: 'Quickest',
                title: 'Link Your WhatsApp',
                desc: 'Scan QR from WhatsApp Linked Devices on this PC.',
              },
              {
                key: 'managed_hub' as const,
                badge: 'Multi-Shop',
                title: 'Shared WhatsApp',
                desc: 'Central Hub + Shop Code + Counter QR sticker.',
              },
              {
                key: 'cloud_api' as const,
                badge: 'Advanced',
                title: 'Own Meta API',
                desc: 'Connect your own Meta Developer app.',
              },
            ].map((item) => {
              const selected = settings.whatsapp_mode === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => set('whatsapp_mode', item.key)}
                  className={`rounded-xl border p-3.5 text-left transition-colors ${
                    selected
                      ? 'border-blue-600 bg-blue-50 text-blue-900 ring-1 ring-blue-600'
                      : 'border-slate-200 text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-bold">{item.title}</span>
                    <span
                      className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded ${
                        item.key === 'local_bridge' || item.key === 'managed_hub'
                          ? 'bg-emerald-100 text-emerald-800'
                          : 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      {item.badge}
                    </span>
                  </div>
                  <p className="text-xs font-normal mt-1 text-slate-500">{item.desc}</p>
                </button>
              );
            })}
          </div>

          {/* LOCAL QR BRIDGE MODE */}
          {settings.whatsapp_mode === 'local_bridge' && (
            <div className="rounded-xl bg-emerald-50/70 border border-emerald-200 p-4 space-y-2.5 text-xs text-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-bold text-sm text-emerald-900">
                  Link Your Existing WhatsApp (No Meta Account Needed!)
                </div>
                {settings.bridge_connected ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 text-white px-2.5 py-0.5 text-[11px] font-bold">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Bridge Active
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 text-amber-800 border border-amber-300 px-2.5 py-0.5 text-[11px] font-bold">
                    <WifiOff className="h-3.5 w-3.5" /> Start Bridge Script
                  </span>
                )}
              </div>
              <ol className="list-decimal list-inside space-y-1">
                <li>Keep XeroxFlow running (<code className="bg-white px-1 rounded">scripts\start_xeroxflow.bat</code>).</li>
                <li>Double-click <code className="bg-white px-1 rounded font-bold">scripts\start_whatsapp_bridge.bat</code>.</li>
                <li>Scan the QR code shown in the terminal from <strong>WhatsApp → Linked Devices → Link a device</strong>.</li>
                <li>Ask any customer (or a second phone) to send a PDF, instructions, and reply <strong>START</strong> to your WhatsApp!</li>
              </ol>
              {settings.bridge_last_seen_at && (
                <div className="text-[11px] text-emerald-800">
                  Last bridge heartbeat: {formatDateTime(settings.bridge_last_seen_at)}
                </div>
              )}
              <div className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                <strong>Note:</strong> Unofficial Linked-Devices bridge is great for local testing &amp; small reactive print queues. Do <strong>not</strong> send bulk promotional blasts on it to avoid WhatsApp restrictions. For multi-shop commercial rollout, switch to <strong>Shared WhatsApp (Official Hub)</strong>.
              </div>
            </div>
          )}

          {/* MANAGED HUB EASY MODE */}
          {settings.whatsapp_mode === 'managed_hub' && (
            <div className="rounded-xl bg-blue-50/50 border border-blue-200 p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  {hubStatus?.hub_status === 'connected' ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-100 border border-emerald-300 px-3 py-1 text-xs font-bold text-emerald-800">
                      <CheckCircle2 className="h-3.5 w-3.5" /> Connected to Hub
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 border border-amber-300 px-3 py-1 text-xs font-bold text-amber-800">
                      <WifiOff className="h-3.5 w-3.5" /> {hubStatus?.hub_status || 'Not connected'}
                    </span>
                  )}
                  {hubStatus?.hub_last_sync_at && (
                    <span className="text-xs text-slate-500">
                      Last sync: {formatDateTime(hubStatus.hub_last_sync_at)}
                    </span>
                  )}
                </div>

                <button
                  type="button"
                  onClick={handleSyncHub}
                  disabled={syncing}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:bg-emerald-300 text-white px-3.5 py-1.5 text-xs font-semibold"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${syncing ? 'animate-spin' : ''}`} />
                  {syncing ? 'Connecting...' : 'Test & Sync Now'}
                </button>
              </div>

              {hubStatus?.hub_last_error && (
                <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                  {hubStatus.hub_last_error}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Shop Code (Given by XeroxFlow)</label>
                  <input
                    value={settings.hub_shop_code}
                    onChange={(e) => set('hub_shop_code', e.target.value.toUpperCase())}
                    placeholder="SHOP101"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-mono font-bold uppercase"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Shop Pairing Key {settings.hub_api_key_masked && `(${settings.hub_api_key_masked})`}
                  </label>
                  <input
                    type="password"
                    value={hubApiKey}
                    onChange={(e) => setHubApiKey(e.target.value)}
                    placeholder="Leave blank to keep saved key"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Central Hub URL</label>
                  <input
                    value={settings.hub_url}
                    onChange={(e) => set('hub_url', e.target.value)}
                    placeholder="http://127.0.0.1:8766"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Central WhatsApp Number</label>
                  <input
                    value={settings.hub_whatsapp_number}
                    onChange={(e) => set('hub_whatsapp_number', e.target.value)}
                    placeholder="918849019419"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-mono"
                  />
                </div>
              </div>

              <div className="text-[11px] text-slate-600 bg-white rounded-lg p-3 border border-blue-100">
                <strong>Zero technical hassle:</strong> No ngrok, no Cloudflare tunnel, no Meta Developer account, and works on any shop Wi-Fi or 4G hotspot.
                For local testing, start the demo Hub using <code className="bg-slate-100 px-1 rounded">scripts\start_hub.bat</code> and use demo key{' '}
                <code className="bg-slate-100 px-1 rounded">xf-demo-key-shop101</code> for <code className="bg-slate-100 px-1 rounded">SHOP101</code>.
              </div>
            </div>
          )}

          {/* ADVANCED OWN META CLOUD API */}
          {settings.whatsapp_mode === 'cloud_api' && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm pt-2">
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">Phone Number ID</label>
                <input
                  value={settings.whatsapp_phone_number_id}
                  onChange={(e) => set('whatsapp_phone_number_id', e.target.value)}
                  placeholder="e.g. 123456789012345"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">Graph API Version</label>
                <input
                  value={settings.whatsapp_api_version}
                  onChange={(e) => set('whatsapp_api_version', e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Permanent Access Token {settings.whatsapp_access_token_masked && `(${settings.whatsapp_access_token_masked})`}
                </label>
                <input
                  type="password"
                  value={accessToken}
                  onChange={(e) => setAccessToken(e.target.value)}
                  placeholder="Leave blank to keep existing"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Meta App Secret {settings.whatsapp_app_secret_masked && `(${settings.whatsapp_app_secret_masked})`}
                </label>
                <input
                  type="password"
                  value={appSecret}
                  onChange={(e) => setAppSecret(e.target.value)}
                  placeholder="Leave blank to keep existing"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-600 mb-1">Webhook Verify Token</label>
                <input
                  value={settings.whatsapp_verify_token}
                  onChange={(e) => set('whatsapp_verify_token', e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
                <p className="text-[11px] text-slate-500 mt-1">
                  Meta Webhook Callback URL: <code className="bg-slate-100 px-1.5 py-0.5 rounded">https://your-domain/api/webhook/whatsapp</code>
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Printable Counter QR Standee */}
        {settings.whatsapp_mode === 'managed_hub' && (
          <CounterQrCard
            shopName={settings.shop_name}
            shopCode={(settings.hub_shop_code || 'SHOP101').toUpperCase()}
            whatsappNumber={(settings.hub_whatsapp_number || '918849019419').replace(/\D+/g, '')}
            waQrLink={waLink}
            versionKey={qrVersion}
            onNotice={onNotice}
          />
        )}

        {/* Shop Profile */}
        <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
            <Store className="h-5 w-5 text-blue-600" />
            <h2 className="text-base font-bold text-slate-900">Shop Details (Shown on Receipts &amp; QR Standee)</h2>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Shop Name</label>
              <input
                value={settings.shop_name}
                onChange={(e) => set('shop_name', e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Shop Phone</label>
              <input
                value={settings.shop_phone}
                onChange={(e) => set('shop_phone', e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold text-slate-600 mb-1">Address</label>
              <input
                value={settings.shop_address}
                onChange={(e) => set('shop_address', e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">GSTIN (optional)</label>
              <input
                value={settings.shop_gstin}
                onChange={(e) => set('shop_gstin', e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
              />
            </div>
          </div>
        </div>

        {/* Safety & Retention */}
        <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
            <ShieldCheck className="h-5 w-5 text-blue-600" />
            <h2 className="text-base font-bold text-slate-900">Safety Rules &amp; File Retention</h2>
          </div>

          <label className="flex items-start gap-2.5 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={settings.strict_instruction_confirmation}
              onChange={(e) => set('strict_instruction_confirmation', e.target.checked)}
              className="mt-1 rounded"
            />
            <div>
              <div className="font-semibold text-slate-800">Require explicit Colour &amp; Single/Double-sided before marking ready for review</div>
              <div className="text-xs text-slate-500">Recommended. Prevents costly misprints when customers forget to mention B&amp;W vs Colour.</div>
            </div>
          </label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm pt-2">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Auto-Delete Completed Files After (hours)</label>
              <input
                type="number"
                min={1}
                max={720}
                value={settings.retention_hours}
                onChange={(e) => set('retention_hours', Number(e.target.value) || 24)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div className="flex items-end">
              <button
                type="button"
                onClick={handleCleanup}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-3.5 py-2 text-xs font-semibold text-slate-700"
              >
                <Trash2 className="h-4 w-4 text-slate-500" />
                Run Retention Cleanup Now
              </button>
            </div>
          </div>

          <div className="pt-2 flex justify-end">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white px-5 py-2.5 text-sm font-semibold"
            >
              <Save className="h-4 w-4" />
              {saving ? 'Saving...' : 'Save All Settings'}
            </button>
          </div>
        </div>
      </form>

      {/* Owner Password */}
      <form onSubmit={handleChangePwd} className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 space-y-3">
        <div className="flex items-center gap-2">
          <KeyRound className="h-5 w-5 text-slate-600" />
          <h2 className="text-base font-bold text-slate-900">Change Owner Password</h2>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <input
            type="password"
            placeholder="Current password"
            value={currPwd}
            onChange={(e) => setCurrPwd(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            required
          />
          <input
            type="password"
            placeholder="New password (min 6 chars)"
            value={newPwd}
            onChange={(e) => setNewPwd(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            minLength={6}
            required
          />
        </div>
        <button
          type="submit"
          className="rounded-lg border border-blue-600 text-blue-700 hover:bg-blue-50 px-4 py-2 text-xs font-semibold"
        >
          Update Password
        </button>
      </form>
    </div>
  );
}
