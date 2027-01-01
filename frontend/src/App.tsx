import { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  IndianRupee,
  LayoutList,
  LogOut,
  OctagonAlert,
  Printer,
  Settings,
  ShieldCheck,
  Wifi,
} from 'lucide-react';
import { api, getToken, openLiveSocket, setToken } from './api';
import { HistoryReports } from './components/HistoryReports';
import { JobDetailModal } from './components/JobDetailModal';
import { LiveQueue } from './components/LiveQueue';
import { LoginScreen } from './components/LoginScreen';
import { PricingPanel } from './components/PricingPanel';
import { PrintersPanel } from './components/PrintersPanel';
import { SettingsPanel } from './components/SettingsPanel';
import type { DashboardSummary, PrintJob, TabKey } from './types';

const NAV_ITEMS: { key: TabKey; label: string; icon: typeof LayoutList }[] = [
  { key: 'queue', label: 'Live Print Queue', icon: LayoutList },
  { key: 'history', label: 'History & Reports', icon: BarChart3 },
  { key: 'printers', label: 'Printers', icon: Printer },
  { key: 'pricing', label: 'Pricing (₹)', icon: IndianRupee },
  { key: 'settings', label: 'Settings', icon: Settings },
];

export default function App() {
  const [authed, setAuthed] = useState<boolean>(Boolean(getToken()));
  const [username, setUsername] = useState('admin');
  const [activeTab, setActiveTab] = useState<TabKey>('queue');
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [jobs, setJobs] = useState<PrintJob[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [notice, setNotice] = useState('');
  const [wsConnected, setWsConnected] = useState(false);

  const showNotice = useCallback((msg: string) => {
    setNotice(msg);
    setTimeout(() => setNotice((curr) => (curr === msg ? '' : curr)), 4500);
  }, []);

  const refreshData = useCallback(async () => {
    try {
      const [sum, jobRes] = await Promise.all([api.summary(), api.jobs({})]);
      setSummary(sum);
      setJobs(jobRes.jobs);
    } catch {
      // handled by unauthorized event
    }
  }, []);

  useEffect(() => {
    const onUnauth = () => setAuthed(false);
    window.addEventListener('xf:unauthorized', onUnauth);
    return () => window.removeEventListener('xf:unauthorized', onUnauth);
  }, []);

  useEffect(() => {
    if (!authed) return;
    api
      .me()
      .then((m) => {
        setUsername(m.username);
        refreshData();
      })
      .catch(() => setAuthed(false));

    const ws = openLiveSocket(() => {
      refreshData();
    });
    if (ws) {
      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => setWsConnected(false);
      ws.onerror = () => setWsConnected(false);
    }
    const poll = window.setInterval(refreshData, 10000);
    return () => {
      window.clearInterval(poll);
      ws?.close();
    };
  }, [authed, refreshData]);

  // Keyboard shortcut: Ctrl+Shift+E toggles Emergency Stop confirmation
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'e' && authed && summary) {
        e.preventDefault();
        handleEmergencyStop();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const handleEmergencyStop = async () => {
    const active = Boolean(summary?.emergency_stop);
    if (!active) {
      if (!window.confirm('ACTIVATE MASTER EMERGENCY STOP? All printing will halt immediately until manually reset.')) return;
      await api.setEmergencyStop(true, 'Shop owner emergency stop');
      showNotice('MASTER EMERGENCY STOP ACTIVATED. All printing is halted.');
    } else {
      if (!window.confirm('Clear Emergency Stop and allow printing again? (Queue remains paused until resumed.)')) return;
      await api.setEmergencyStop(false);
      showNotice('Emergency Stop cleared. Resume queue when ready.');
    }
    await refreshData();
  };

  const handleTogglePause = async () => {
    if (!summary) return;
    const next = !summary.queue_paused;
    const res = await api.setQueuePaused(next);
    showNotice(
      next
        ? 'Queue paused. Verified START jobs will wait safely in Ready to Print.'
        : `Queue resumed. ${res.resumed_jobs_started ? `${res.resumed_jobs_started} queued job(s) started.` : ''}`
    );
    await refreshData();
  };

  const handleAdminPrint = async (job: PrintJob) => {
    if (!window.confirm(`Start printing ${job.job_code} (${job.original_filename}) now?`)) return;
    try {
      const res = await api.adminPrint(job.id);
      showNotice(res.message);
      await refreshData();
    } catch (e) {
      showNotice(e instanceof Error ? e.message : 'Print failed');
    }
  };

  const handleRetry = async (job: PrintJob) => {
    try {
      const res = await api.retryJob(job.id);
      showNotice(res.message);
      await refreshData();
    } catch (e) {
      showNotice(e instanceof Error ? e.message : 'Retry failed');
    }
  };

  const handleCancel = async (job: PrintJob) => {
    if (!window.confirm(`Cancel job ${job.job_code}?`)) return;
    try {
      await api.cancelJob(job.id);
      showNotice(`Job ${job.job_code} cancelled.`);
      await refreshData();
    } catch (e) {
      showNotice(e instanceof Error ? e.message : 'Cancel failed');
    }
  };

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setToken('');
    setAuthed(false);
  };

  if (!authed) {
    return (
      <LoginScreen
        onSuccess={(u, mustChange) => {
          setUsername(u);
          setAuthed(true);
          if (mustChange) {
            showNotice('Reminder: Please change the default password in Settings.');
          }
        }}
      />
    );
  }

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-white border-r border-slate-200 flex flex-col">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-lg bg-blue-600 text-white flex items-center justify-center shadow-sm">
            <Printer className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="font-extrabold text-base tracking-tight text-slate-900 leading-tight">XeroxFlow</div>
            <div className="text-[11px] font-medium text-slate-500 truncate">
              {summary?.shop_name || 'Local Print Shop'}
            </div>
          </div>
        </div>

        <nav className="p-3 space-y-1 flex-1">
          {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
            const active = activeTab === key;
            const badge = key === 'queue' ? summary?.metrics.waiting_for_start : 0;
            return (
              <button
                key={key}
                onClick={() => setActiveTab(key)}
                className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-semibold transition-colors ${
                  active ? 'bg-blue-600 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {label}
                </span>
                {badge ? (
                  <span
                    className={`text-[11px] font-bold px-1.5 py-0.5 rounded-full ${
                      active ? 'bg-white/20 text-white' : 'bg-blue-100 text-blue-700'
                    }`}
                  >
                    {badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-slate-200 space-y-2">
          <div className="rounded-lg bg-blue-50 border border-blue-100 p-2.5 text-[11px] text-blue-800 flex items-start gap-2">
            <ShieldCheck className="h-4 w-4 text-blue-600 shrink-0 mt-0.5" />
            <span>
              <strong>Owner Approval ON:</strong> Nothing prints until you review &amp; click <strong>Start Print</strong>.
            </span>
          </div>

          <button
            onClick={handleLogout}
            className="w-full flex items-center justify-center gap-2 rounded-lg border border-slate-200 hover:bg-slate-50 py-2 text-xs font-semibold text-slate-600"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out ({username})
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* TopBar */}
        <header className="h-16 bg-white border-b border-slate-200 px-6 flex items-center justify-between gap-4 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <h1 className="text-lg font-extrabold text-slate-900 truncate">
              {NAV_ITEMS.find((n) => n.key === activeTab)?.label}
            </h1>
            <span
              className={`hidden sm:inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                summary?.whatsapp_mode === 'cloud_api' ||
                summary?.whatsapp_mode === 'managed_hub' ||
                summary?.whatsapp_mode === 'local_bridge'
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-blue-50 text-blue-700 border-blue-200'
              }`}
            >
              {summary?.whatsapp_mode === 'local_bridge'
                ? 'WhatsApp Linked (QR)'
                : summary?.whatsapp_mode === 'managed_hub'
                ? 'Shared WhatsApp'
                : summary?.whatsapp_mode === 'cloud_api'
                ? 'WhatsApp Live API'
                : 'WhatsApp Not Connected'}
            </span>
            <span className="hidden md:inline-flex items-center gap-1 text-xs text-slate-500">
              <Wifi className={`h-3.5 w-3.5 ${wsConnected ? 'text-emerald-600' : 'text-slate-400'}`} />
              {wsConnected ? 'Live' : 'Polling'}
            </span>
          </div>

          <button
            onClick={handleEmergencyStop}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-extrabold uppercase tracking-wide border transition-colors shrink-0 ${
              summary?.emergency_stop
                ? 'bg-red-700 hover:bg-red-800 text-white border-red-800 shadow-sm'
                : 'bg-red-50 hover:bg-red-600 text-red-700 hover:text-white border-red-300'
            }`}
            title="Shortcut: Ctrl+Shift+E"
          >
            <OctagonAlert className="h-4 w-4" />
            {summary?.emergency_stop ? 'Reset Emergency Stop' : 'Emergency Stop'}
          </button>
        </header>

        {/* Emergency Stop Banner */}
        {summary?.emergency_stop && (
          <div className="bg-red-600 text-white px-6 py-2.5 text-sm font-bold flex items-center justify-between">
            <span>
              MASTER EMERGENCY STOP ACTIVE — All printing and Start Print triggers are blocked.
            </span>
            <button
              onClick={handleEmergencyStop}
              className="rounded-md bg-white text-red-700 px-3 py-1 text-xs font-extrabold hover:bg-red-50"
            >
              Reset
            </button>
          </div>
        )}

        {/* Toast Banner */}
        {notice && (
          <div className="mx-6 mt-4 rounded-lg bg-slate-900 text-white px-4 py-2.5 text-xs font-semibold flex items-center justify-between shadow-md">
            <span>{notice}</span>
            <button onClick={() => setNotice('')} className="text-slate-300 hover:text-white ml-4">
              Dismiss
            </button>
          </div>
        )}

        {/* Active View */}
        <main className="flex-1 p-6 overflow-y-auto">
          {activeTab === 'queue' && (
            <LiveQueue
              summary={summary}
              jobs={jobs}
              onRefresh={refreshData}
              onSelectJob={(j) => setSelectedJobId(j.id)}
              onAdminPrint={handleAdminPrint}
              onRetry={handleRetry}
              onCancel={handleCancel}
              onTogglePause={handleTogglePause}
            />
          )}
          {activeTab === 'history' && (
            <HistoryReports summary={summary} jobs={jobs} onSelectJob={(j) => setSelectedJobId(j.id)} />
          )}
          {activeTab === 'printers' && <PrintersPanel onNotice={showNotice} />}
          {activeTab === 'pricing' && <PricingPanel onNotice={showNotice} />}
          {activeTab === 'settings' && <SettingsPanel onNotice={showNotice} onSettingsChanged={refreshData} />}
        </main>
      </div>

      {selectedJobId !== null && (
        <JobDetailModal
          jobId={selectedJobId}
          emergencyStop={Boolean(summary?.emergency_stop)}
          onClose={() => setSelectedJobId(null)}
          onChanged={(msg) => {
            showNotice(msg);
            refreshData();
          }}
        />
      )}
    </div>
  );
}
