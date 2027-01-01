import type {
  AuditLog,
  ChatMessage,
  CustomerRecord,
  DashboardSummary,
  HubClientStatus,
  JobItem,
  PricingConfig,
  PrintJob,
  PrinterInfo,
  PrinterRouting,
  ShopSettings,
} from './types';

const TOKEN_KEY = 'xf_session_token';

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setToken(token: string): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(path, { ...options, headers });
  if (resp.status === 401) {
    setToken('');
    window.dispatchEvent(new Event('xf:unauthorized'));
    throw new Error('Session expired. Please sign in again.');
  }
  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      // ignore parse error
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  login: (username: string, password: string) =>
    apiFetch<{ token: string; username: string; role: string; require_password_change: boolean }>(
      '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ username, password }) }
    ),
  logout: () => apiFetch<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  me: () => apiFetch<{ username: string; role: string; shop_name: string; require_password_change: boolean }>('/api/auth/me'),
  changePassword: (current_password: string, new_password: string) =>
    apiFetch<{ ok: boolean }>('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password, new_password }),
    }),

  summary: () => apiFetch<DashboardSummary>('/api/dashboard/summary'),
  jobs: (params: { status?: string; search?: string; phone?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.status) qs.set('status', params.status);
    if (params.search) qs.set('search', params.search);
    if (params.phone) qs.set('phone', params.phone);
    return apiFetch<{ jobs: PrintJob[] }>(`/api/jobs?${qs.toString()}`);
  },
  jobDetail: (id: number) =>
    apiFetch<{ job: PrintJob; audit_logs: AuditLog[]; messages: ChatMessage[] }>(`/api/jobs/${id}`),
  updateJob: (id: number, payload: Partial<PrintJob>) =>
    apiFetch<{ job: PrintJob }>(`/api/jobs/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  replaceJobItems: (id: number, items: Partial<JobItem>[]) =>
    apiFetch<{ ok: boolean; message: string; job: PrintJob }>(`/api/jobs/${id}/items`, {
      method: 'PUT',
      body: JSON.stringify({ items }),
    }),
  retryJobItem: (jobId: number, itemId: number) =>
    apiFetch<{ ok: boolean; message: string; job: PrintJob }>(`/api/jobs/${jobId}/items/${itemId}/retry`, {
      method: 'POST',
    }),
  updatePayment: (id: number, payment_status: string, payment_method: string) =>
    apiFetch<{ job: PrintJob }>(`/api/jobs/${id}/payment`, {
      method: 'POST',
      body: JSON.stringify({ payment_status, payment_method }),
    }),
  adminPrint: (id: number) =>
    apiFetch<{ ok: boolean; message: string; job: PrintJob }>(`/api/jobs/${id}/admin-print`, { method: 'POST' }),
  retryJob: (id: number) =>
    apiFetch<{ ok: boolean; message: string; job: PrintJob }>(`/api/jobs/${id}/retry`, { method: 'POST' }),
  cancelJob: (id: number) =>
    apiFetch<{ ok: boolean; job: PrintJob }>(`/api/jobs/${id}/cancel`, { method: 'POST' }),
  receipt: (id: number) =>
    apiFetch<{ job: PrintJob; shop: { name: string; address: string; phone: string; gstin: string }; generated_at: string }>(
      `/api/jobs/${id}/receipt`
    ),

  setQueuePaused: (paused: boolean) =>
    apiFetch<{ queue_paused: boolean; resumed_jobs_started: number }>('/api/queue/pause', {
      method: 'POST',
      body: JSON.stringify({ paused }),
    }),
  setEmergencyStop: (active: boolean, reason = '') =>
    apiFetch<{ emergency_stop: boolean; queue_paused: boolean }>('/api/queue/emergency-stop', {
      method: 'POST',
      body: JSON.stringify({ active, reason }),
    }),

  printers: () =>
    apiFetch<{
      printers: PrinterInfo[];
      default_printer: string;
      routing?: PrinterRouting;
      simulate_printer_fail_next: boolean;
      simulate_print_seconds: number;
      virtual_artifacts: Record<string, unknown>[];
    }>('/api/printers'),
  setDefaultPrinter: (printer_name: string) =>
    apiFetch<{ default_printer: string }>('/api/printers/default', {
      method: 'POST',
      body: JSON.stringify({ printer_name }),
    }),
  setPrinterRouting: (routing: Partial<PrinterRouting>) =>
    apiFetch<{ routing: PrinterRouting }>('/api/printers/routing', {
      method: 'POST',
      body: JSON.stringify(routing),
    }),
  setSimulateFail: (fail_next: boolean) =>
    apiFetch<{ simulate_printer_fail_next: boolean }>('/api/printers/simulate-fail', {
      method: 'POST',
      body: JSON.stringify({ fail_next }),
    }),

  customers: () => apiFetch<{ customers: CustomerRecord[] }>('/api/customers'),
  auditLogs: () => apiFetch<{ logs: AuditLog[] }>('/api/audit-logs'),

  pricing: () => apiFetch<{ pricing: PricingConfig }>('/api/pricing'),
  savePricing: (pricing: Partial<PricingConfig>) =>
    apiFetch<{ pricing: PricingConfig }>('/api/pricing', { method: 'PUT', body: JSON.stringify({ pricing }) }),

  settings: () => apiFetch<{ settings: ShopSettings }>('/api/settings'),
  saveSettings: (updates: Partial<ShopSettings>) =>
    apiFetch<{ ok: boolean; updated: string[] }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({ updates }),
    }),
  runRetention: () =>
    apiFetch<{ deleted_uploads: number; deleted_previews: number; retention_hours: number }>('/api/retention/run', {
      method: 'POST',
    }),

  hubStatus: () => apiFetch<HubClientStatus>('/api/hub-client/status'),
  hubSyncNow: () =>
    apiFetch<{
      ok: boolean;
      status: string;
      shop_code?: string;
      shop_name?: string;
      whatsapp_number?: string;
      wa_qr_link?: string;
      error?: string;
      sync?: { ok: boolean; processed: number };
    }>('/api/hub-client/sync-now', { method: 'POST' }),
  hubQrSvgUrl: (bust = '') => `/api/hub-client/qr.svg?token=${encodeURIComponent(getToken())}${bust ? `&v=${bust}` : ''}`,

  messages: (phone?: string) => {
    const qs = phone ? `?phone=${encodeURIComponent(phone)}` : '';
    return apiFetch<{ messages: ChatMessage[] }>(`/api/messages${qs}`);
  },

  previewUrl: (jobId: number, pageNum: number) =>
    `/api/jobs/${jobId}/preview/${pageNum}?token=${encodeURIComponent(getToken())}`,
  fileUrl: (jobId: number) => `/api/jobs/${jobId}/file?token=${encodeURIComponent(getToken())}`,
  exportCsvUrl: () => `/api/reports/export-csv?token=${encodeURIComponent(getToken())}`,
};

export function openLiveSocket(onEvent: (event: { event: string; payload: Record<string, unknown> }) => void): WebSocket | null {
  const token = getToken();
  if (!token) return null;
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${proto}//${window.location.host}/api/ws?token=${encodeURIComponent(token)}`);
  ws.onmessage = (evt) => {
    try {
      const parsed = JSON.parse(evt.data);
      onEvent(parsed);
    } catch {
      // ignore
    }
  };
  return ws;
}

export function formatINR(amount: number | null | undefined): string {
  const num = Number(amount || 0);
  return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: num % 1 === 0 ? 0 : 2, maximumFractionDigits: 2 })}`;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}
