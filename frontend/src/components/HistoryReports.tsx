import { useEffect, useState } from 'react';
import { Download, IndianRupee, Layers, Printer, Users } from 'lucide-react';
import { api, formatDateTime, formatINR } from '../api';
import type { AuditLog, CustomerRecord, DashboardSummary, PrintJob } from '../types';
import { StatusBadge } from './StatusBadge';

interface Props {
  summary: DashboardSummary | null;
  jobs: PrintJob[];
  onSelectJob: (job: PrintJob) => void;
}

export function HistoryReports({ summary, jobs, onSelectJob }: Props) {
  const [customers, setCustomers] = useState<CustomerRecord[]>([]);
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [subTab, setSubTab] = useState<'overview' | 'customers' | 'audit'>('overview');

  useEffect(() => {
    api.customers().then((r) => setCustomers(r.customers)).catch(() => {});
    api.auditLogs().then((r) => setLogs(r.logs)).catch(() => {});
  }, [jobs.length]);

  const trend = summary?.daily_trend || [];
  const maxRev = Math.max(10, ...trend.map((d) => d.revenue));
  const completedAll = jobs.filter((j) => j.status === 'Completed');
  const totalRevenue = completedAll.reduce((acc, j) => acc + Number(j.estimated_cost || 0), 0);
  const totalCopies = completedAll.reduce((acc, j) => acc + Number(j.copies || 0), 0);
  const totalSheets = completedAll.reduce((acc, j) => acc + Number(j.total_sheets || 0), 0);

  return (
    <div className="space-y-5">
      {/* Top Totals */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase">
            <span>Total Revenue</span>
            <IndianRupee className="h-4 w-4 text-blue-600" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-2">{formatINR(totalRevenue)}</div>
          <div className="text-xs text-slate-500 mt-0.5">{completedAll.length} completed orders</div>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase">
            <span>Copies Printed</span>
            <Printer className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-2">{totalCopies.toLocaleString('en-IN')}</div>
          <div className="text-xs text-slate-500 mt-0.5">all-time completed</div>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase">
            <span>Physical Sheets</span>
            <Layers className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-2">{totalSheets.toLocaleString('en-IN')}</div>
          <div className="text-xs text-slate-500 mt-0.5">paper consumed</div>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500 uppercase">
            <span>Customers</span>
            <Users className="h-4 w-4 text-blue-600" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-2">{customers.length}</div>
          <div className="text-xs text-slate-500 mt-0.5">unique WhatsApp numbers</div>
        </div>
      </div>

      {/* Sub-navigation + Export */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden">
        <div className="px-5 py-3 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex gap-2">
            {[
              { key: 'overview', label: '7-Day Revenue & History' },
              { key: 'customers', label: 'Customer-wise Orders' },
              { key: 'audit', label: 'Safety & Event Logs' },
            ].map((t) => (
              <button
                key={t.key}
                onClick={() => setSubTab(t.key as typeof subTab)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                  subTab === t.key ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <a
            href={api.exportCsvUrl()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700"
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV Report
          </a>
        </div>

        {subTab === 'overview' && (
          <div className="p-5 space-y-6">
            {/* Simple crisp SVG bar chart for last 7 days */}
            <div>
              <h3 className="text-sm font-bold text-slate-800 mb-3">Daily Revenue (Last 7 Days)</h3>
              <div className="grid grid-cols-7 gap-2 items-end h-44 bg-slate-50 border border-slate-200 rounded-xl p-4">
                {trend.map((d) => {
                  const pct = Math.max(4, Math.round((d.revenue / maxRev) * 100));
                  return (
                    <div key={d.date} className="flex flex-col items-center justify-end h-full gap-1.5">
                      <span className="text-[11px] font-bold text-slate-700">{formatINR(d.revenue)}</span>
                      <div
                        className="w-full max-w-[44px] rounded-t-md bg-blue-600 transition-all"
                        style={{ height: `${d.revenue > 0 ? pct : 3}%`, opacity: d.revenue > 0 ? 1 : 0.2 }}
                        title={`${d.label}: ${d.jobs} jobs, ${d.sheets} sheets, ₹${d.revenue}`}
                      />
                      <span className="text-[11px] font-medium text-slate-500">{d.label}</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Print History Table */}
            <div className="overflow-x-auto">
              <h3 className="text-sm font-bold text-slate-800 mb-2">Recent Print History</h3>
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-y border-slate-200 text-slate-500 uppercase font-bold">
                    <th className="py-2.5 px-3">Job</th>
                    <th className="py-2.5 px-3">Customer</th>
                    <th className="py-2.5 px-3">File</th>
                    <th className="py-2.5 px-3">Sheets</th>
                    <th className="py-2.5 px-3">Amount</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3">Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {jobs.slice(0, 40).map((j) => (
                    <tr key={j.id} onClick={() => onSelectJob(j)} className="hover:bg-blue-50/40 cursor-pointer">
                      <td className="py-2.5 px-3 font-mono font-bold text-blue-700">{j.job_code}</td>
                      <td className="py-2.5 px-3 font-medium text-slate-900">{j.customer_name}</td>
                      <td className="py-2.5 px-3 truncate max-w-[200px] text-slate-600">{j.original_filename}</td>
                      <td className="py-2.5 px-3">{j.total_sheets}</td>
                      <td className="py-2.5 px-3 font-bold">{formatINR(j.estimated_cost)}</td>
                      <td className="py-2.5 px-3"><StatusBadge status={j.status} /></td>
                      <td className="py-2.5 px-3 text-slate-500">{formatDateTime(j.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {subTab === 'customers' && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase text-slate-500">
                  <th className="py-3 px-4">Customer</th>
                  <th className="py-3 px-4">Phone</th>
                  <th className="py-3 px-4 text-right">Orders</th>
                  <th className="py-3 px-4 text-right">Sheets Printed</th>
                  <th className="py-3 px-4 text-right">Total Spent</th>
                  <th className="py-3 px-4">Last Seen</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {customers.map((c) => (
                  <tr key={c.phone} className="hover:bg-slate-50">
                    <td className="py-3 px-4 font-semibold text-slate-900">{c.display_name}</td>
                    <td className="py-3 px-4 text-slate-600 font-mono text-xs">+{c.phone}</td>
                    <td className="py-3 px-4 text-right font-semibold">{c.total_orders}</td>
                    <td className="py-3 px-4 text-right">{c.total_pages_printed}</td>
                    <td className="py-3 px-4 text-right font-bold text-blue-700">{formatINR(c.total_spent)}</td>
                    <td className="py-3 px-4 text-xs text-slate-500">{formatDateTime(c.last_seen_at)}</td>
                  </tr>
                ))}
                {customers.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-sm text-slate-500">
                      No customers yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {subTab === 'audit' && (
          <div className="divide-y divide-slate-100 max-h-[520px] overflow-y-auto">
            {logs.map((l) => (
              <div key={l.id} className="px-5 py-3 flex items-start justify-between gap-4 text-xs">
                <div>
                  <div className="font-bold text-slate-800">
                    {l.event_type} {l.job_code && <span className="font-mono text-blue-700 ml-1">({l.job_code})</span>}
                  </div>
                  <div className="text-slate-600 mt-0.5">{l.details}</div>
                </div>
                <div className="text-right shrink-0 text-slate-400">
                  <div>{formatDateTime(l.created_at)}</div>
                  <div>{l.actor}</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
