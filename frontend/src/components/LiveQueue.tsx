import { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Clock,
  Eye,
  IndianRupee,
  Pause,
  Play,
  Printer,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { formatINR, formatTime } from '../api';
import type { DashboardSummary, PrintJob } from '../types';
import { StatusBadge } from './StatusBadge';

interface Props {
  summary: DashboardSummary | null;
  jobs: PrintJob[];
  onRefresh: () => void;
  onSelectJob: (job: PrintJob) => void;
  onAdminPrint: (job: PrintJob) => void;
  onRetry: (job: PrintJob) => void;
  onCancel: (job: PrintJob) => void;
  onTogglePause: () => void;
}

const FILTERS = [
  { key: 'all', label: 'All Jobs' },
  { key: 'active', label: 'Active Queue' },
  { key: 'Waiting for START', label: 'Pending Review' },
  { key: 'Ready to Print', label: 'Customer Confirmed' },
  { key: 'Document Received', label: 'Needs Info' },
  { key: 'Printing', label: 'Printing' },
  { key: 'Partially Completed', label: 'Partial' },
  { key: 'Completed', label: 'Completed' },
  { key: 'Failed', label: 'Failed' },
  { key: 'Cancelled', label: 'Cancelled' },
];

export function LiveQueue({
  summary,
  jobs,
  onRefresh,
  onSelectJob,
  onAdminPrint,
  onRetry,
  onCancel,
  onTogglePause,
}: Props) {
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === '/' && document.activeElement?.tagName !== 'INPUT' && document.activeElement?.tagName !== 'TEXTAREA') {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const filtered = jobs.filter((j) => {
    if (filter === 'active') {
      if (!['New Request', 'Document Received', 'Waiting for START', 'Ready to Print', 'Printing', 'Partially Completed'].includes(j.status)) {
        return false;
      }
    } else if (filter !== 'all' && j.status !== filter) {
      return false;
    }
    if (search.trim()) {
      const q = search.toLowerCase();
      return (
        j.job_code.toLowerCase().includes(q) ||
        j.customer_name.toLowerCase().includes(q) ||
        j.customer_phone.toLowerCase().includes(q) ||
        j.original_filename.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const m = summary?.metrics;

  return (
    <div className="space-y-5">
      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase tracking-wide">
            <span>Pending Review</span>
            <Clock className="h-4 w-4 text-blue-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900">{m?.waiting_for_start ?? 0}</span>
            <span className="text-xs text-slate-500">awaiting your Start</span>
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase tracking-wide">
            <span>Printing / Active</span>
            <Printer className="h-4 w-4 text-cyan-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900">{m?.printing_now ?? 0}</span>
            <span className="text-xs text-slate-500">{m?.active_queue ?? 0} total active</span>
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase tracking-wide">
            <span>Completed Today</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900">{m?.completed_today ?? 0}</span>
            <span className="text-xs text-slate-500">{m?.total_sheets_today ?? 0} sheets</span>
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase tracking-wide">
            <span>Today&apos;s Revenue</span>
            <IndianRupee className="h-4 w-4 text-blue-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-blue-700">{formatINR(m?.revenue_today ?? 0)}</span>
            <span className="text-xs text-slate-500">+{formatINR(m?.pending_revenue_today ?? 0)} pending</span>
          </div>
        </div>
      </div>

      {/* Main Queue Panel */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden">
        {/* Toolbar */}
        <div className="p-4 border-b border-slate-200 flex flex-col lg:flex-row lg:items-center gap-3 justify-between">
          <div className="relative flex-1 max-w-md">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              ref={searchRef}
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search job ID, customer, phone or file... (press /)"
              className="w-full rounded-lg border border-slate-300 pl-9 pr-3 py-2 text-sm focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-100"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={onTogglePause}
              disabled={summary?.emergency_stop}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold border transition-colors ${
                summary?.queue_paused
                  ? 'bg-emerald-600 hover:bg-emerald-700 text-white border-emerald-600'
                  : 'bg-amber-50 hover:bg-amber-100 text-amber-800 border-amber-200'
              } disabled:opacity-50 disabled:cursor-not-allowed`}
            >
              {summary?.queue_paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />}
              {summary?.queue_paused ? 'Resume Queue' : 'Pause Queue'}
            </button>

            <button
              onClick={onRefresh}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 px-3 py-2 text-sm font-medium"
              title="Refresh queue"
            >
              <RefreshCw className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Status Filter Pills */}
        <div className="px-4 py-2.5 bg-slate-50/70 border-b border-slate-200 flex items-center gap-1.5 overflow-x-auto">
          {FILTERS.map((f) => {
            const active = filter === f.key;
            return (
              <button
                key={f.key}
                onClick={() => setFilter(f.key)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-colors ${
                  active
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-100'
                }`}
              >
                {f.label}
              </button>
            );
          })}
        </div>

        {/* Queue Table */}
        <div className="overflow-x-auto">
          {filtered.length === 0 ? (
            <div className="py-16 px-4 text-center">
              <div className="mx-auto h-14 w-14 rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center mb-3">
                <Printer className="h-7 w-7" />
              </div>
              <h3 className="text-base font-bold text-slate-800">No print jobs match this view</h3>
              <p className="text-sm text-slate-500 mt-1 max-w-md mx-auto">
                Incoming WhatsApp PDFs and images appear here automatically. Printing starts <strong className="text-slate-700">only</strong> after you review the document and click <strong className="text-slate-700">Start Print</strong>.
              </p>
            </div>
          ) : (
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  <th className="py-3 px-4">Job / Customer</th>
                  <th className="py-3 px-4">Document</th>
                  <th className="py-3 px-4">Print Spec</th>
                  <th className="py-3 px-4 text-right">Est. Pages / ₹</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Time</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {filtered.map((job) => {
                  const canApprove =
                    ['Document Received', 'Waiting for START', 'Ready to Print'].includes(job.status) &&
                    !summary?.emergency_stop;
                  const canCancel = !['Completed', 'Cancelled'].includes(job.status);
                  const isFailed = job.status === 'Failed' || job.status === 'Partially Completed';

                  return (
                    <tr
                      key={job.id}
                      className="hover:bg-blue-50/40 transition-colors cursor-pointer"
                      onClick={() => onSelectJob(job)}
                    >
                      <td className="py-3.5 px-4 align-top">
                        <div className="font-mono text-xs font-bold text-blue-700">{job.job_code}</div>
                        <div className="font-semibold text-slate-900 mt-0.5">{job.customer_name || 'Customer'}</div>
                        <div className="text-xs text-slate-500">+{job.customer_phone}</div>
                      </td>

                      <td className="py-3.5 px-4 align-top max-w-[240px]">
                        <div className="font-medium text-slate-900 truncate" title={job.original_filename}>
                          {job.original_filename}
                        </div>
                        <div className="text-xs text-slate-500 mt-0.5 flex items-center gap-2">
                          <span>{job.page_count} pg</span>
                          <span>•</span>
                          <span>{job.paper_size}</span>
                          {job.scan_warnings.length > 0 && (
                            <span className="inline-flex items-center gap-0.5 text-amber-700 font-semibold">
                              <ShieldAlert className="h-3 w-3" /> warn
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="py-3.5 px-4 align-top">
                        {job.settings_confirmed ? (
                          job.items && job.items.length > 1 ? (
                            <div className="space-y-1">
                              <span className="inline-flex items-center gap-1 rounded-md bg-purple-50 border border-purple-200 px-2 py-0.5 text-[11px] font-bold text-purple-800">
                                {job.items.length} Print Sets (Mixed)
                              </span>
                              {job.items.slice(0, 3).map((it, idx) => (
                                <div key={it.id || idx} className="text-xs text-slate-700 leading-tight">
                                  <span className="font-semibold">{it.copies}×</span>{' '}
                                  <span className={it.color_mode === 'color' ? 'text-purple-700 font-semibold' : 'text-slate-700'}>
                                    {it.color_mode === 'color' ? 'Colour' : 'B&W'}
                                  </span>{' '}
                                  <span className="text-slate-500">
                                    ({it.duplex_mode === 'double' ? '2S' : '1S'}, {it.page_range === 'all' ? 'all' : `p.${it.page_range}`})
                                  </span>
                                </div>
                              ))}
                              {job.items.length > 3 && (
                                <div className="text-[11px] text-slate-400">+{job.items.length - 3} more sets</div>
                              )}
                            </div>
                          ) : (
                            <div className="space-y-0.5">
                              <div className="font-semibold text-slate-800">
                                {job.copies} {job.copies === 1 ? 'copy' : 'copies'} ·{' '}
                                <span className={job.color_mode === 'color' ? 'text-purple-700' : 'text-slate-700'}>
                                  {job.color_mode === 'color' ? 'Colour' : 'B&W'}
                                </span>
                              </div>
                              <div className="text-xs text-slate-500">
                                {job.duplex_mode === 'double' ? 'Double-sided' : 'Single-sided'} ·{' '}
                                {job.page_range === 'all' ? 'All pages' : `p. ${job.page_range}`}
                              </div>
                            </div>
                          )
                        ) : (
                          <div className="text-xs text-amber-700 font-semibold bg-amber-50 border border-amber-200 rounded-md px-2 py-1 inline-block">
                            Waiting: {job.missing_fields.join(', ') || 'settings'}
                          </div>
                        )}
                      </td>

                      <td className="py-3.5 px-4 align-top text-right whitespace-nowrap">
                        <div className="font-bold text-slate-900">{formatINR(job.estimated_cost)}</div>
                        <div className="text-xs text-slate-500">{job.total_sheets} sheets</div>
                        {job.payment_status === 'paid' && (
                          <span className="inline-block mt-0.5 text-[10px] font-bold uppercase text-emerald-700 bg-emerald-50 border border-emerald-200 px-1.5 rounded">
                            Paid
                          </span>
                        )}
                      </td>

                      <td className="py-3.5 px-4 align-top">
                        <StatusBadge status={job.status} />
                        {job.error_message && (
                          <div className="text-[11px] text-red-600 mt-1 max-w-[180px] truncate" title={job.error_message}>
                            {job.error_message}
                          </div>
                        )}
                      </td>

                      <td className="py-3.5 px-4 align-top text-xs text-slate-500 whitespace-nowrap">
                        {formatTime(job.created_at)}
                      </td>

                      <td
                        className="py-3.5 px-4 align-top text-right whitespace-nowrap"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            onClick={() => onSelectJob(job)}
                            className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-600"
                            title="View document & details"
                          >
                            <Eye className="h-4 w-4" />
                          </button>

                          {isFailed && (
                            <button
                              onClick={() => onRetry(job)}
                              className="inline-flex items-center gap-1 rounded-lg bg-amber-600 hover:bg-amber-700 text-white px-2.5 py-1.5 text-xs font-semibold"
                              title="Retry failed print job"
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                              Retry
                            </button>
                          )}

                          {canApprove && (
                            <button
                              onClick={() => onAdminPrint(job)}
                              className="inline-flex items-center gap-1 rounded-lg bg-blue-600 hover:bg-blue-700 text-white px-2.5 py-1.5 text-xs font-semibold"
                              title="Approve and start printing"
                            >
                              <Printer className="h-3.5 w-3.5" />
                              Start Print
                            </button>
                          )}

                          {canCancel && (
                            <button
                              onClick={() => onCancel(job)}
                              className="p-1.5 rounded-lg border border-red-200 text-red-600 hover:bg-red-50"
                              title="Cancel job"
                            >
                              <XCircle className="h-4 w-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
