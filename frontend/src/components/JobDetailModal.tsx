import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CopyPlus,
  Download,
  Plus,
  Printer,
  Receipt,
  RotateCcw,
  Save,
  Scissors,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import { api, formatDateTime, formatINR } from '../api';
import type { AuditLog, ChatMessage, JobItem, PrinterInfo, PrintJob } from '../types';
import { ReceiptView } from './ReceiptView';
import { StatusBadge } from './StatusBadge';

interface Props {
  jobId: number;
  emergencyStop: boolean;
  onClose: () => void;
  onChanged: (notice: string) => void;
}

function defaultDraftFromJob(job: PrintJob): JobItem[] {
  if (job.items && job.items.length > 0) {
    return job.items.map((it) => ({
      ...it,
      copies: Math.max(1, Number(it.copies) || 1),
      color_mode: it.color_mode || 'bw',
      duplex_mode: it.duplex_mode || 'single',
      paper_size: it.paper_size || 'A4',
      page_range: it.page_range || 'all',
      collate: it.collate !== false,
      binding: Boolean(it.binding),
      staple: Boolean(it.staple),
      printer_name: it.printer_override ?? '',
    }));
  }
  return [
    {
      label: 'Main Set',
      copies: Math.max(1, Number(job.copies) || 1),
      color_mode: job.color_mode === 'color' ? 'color' : 'bw',
      duplex_mode: job.duplex_mode === 'double' ? 'double' : 'single',
      paper_size: job.paper_size || 'A4',
      page_range: job.page_range && job.page_range !== 'mixed' ? job.page_range : 'all',
      collate: Boolean(job.collate),
      binding: Boolean(job.binding),
      staple: Boolean(job.staple),
      printer_name: job.printer_name || '',
      status: job.status,
    },
  ];
}

export function JobDetailModal({ jobId, emergencyStop, onClose, onChanged }: Props) {
  const [job, setJob] = useState<PrintJob | null>(null);
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [printers, setPrinters] = useState<PrinterInfo[]>([]);
  const [draftItems, setDraftItems] = useState<JobItem[]>([]);
  const [dirtySets, setDirtySets] = useState(false);
  const [pageIdx, setPageIdx] = useState(1);
  const [tab, setTab] = useState<'specs' | 'chat' | 'audit'>('specs');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [receiptShop, setReceiptShop] = useState<{ name: string; address: string; phone: string; gstin: string } | null>(null);

  const load = async () => {
    try {
      const [res, prRes] = await Promise.all([api.jobDetail(jobId), api.printers()]);
      setJob(res.job);
      setLogs(res.audit_logs);
      setMessages(res.messages);
      setPrinters(prRes.printers);
      setDraftItems(defaultDraftFromJob(res.job));
      setDirtySets(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load job');
    }
  };

  useEffect(() => {
    load();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [jobId]);

  const editable =
    job &&
    ['New Request', 'Document Received', 'Waiting for START', 'Ready to Print', 'Failed', 'Partially Completed'].includes(
      job.status
    );

  const updateItemField = <K extends keyof JobItem>(idx: number, key: K, val: JobItem[K]) => {
    setDraftItems((prev) => prev.map((it, i) => (i === idx ? { ...it, [key]: val } : it)));
    setDirtySets(true);
  };

  const addSet = (color: 'bw' | 'color') => {
    setDirtySets(true);
    const base = draftItems[0] || {
      paper_size: job?.paper_size || 'A4',
      duplex_mode: 'single' as const,
      collate: true,
    };
    setDraftItems((prev) => [
      ...prev,
      {
        label: color === 'color' ? 'Colour Set' : 'B&W Set',
        copies: 1,
        color_mode: color,
        duplex_mode: base.duplex_mode || 'single',
        paper_size: base.paper_size || 'A4',
        page_range: 'all',
        collate: true,
        binding: false,
        staple: false,
        printer_name: '',
      },
    ]);
  };

  const applyPage1ColorSplit = () => {
    if (!job || job.page_count < 2) {
      setError('Page 1 Colour / Rest B&W split needs a document with at least 2 pages.');
      return;
    }
    const base = draftItems[0] || { paper_size: job.paper_size || 'A4', duplex_mode: 'single' as const, copies: 1 };
    setError('');
    setDirtySets(true);
    setDraftItems([
      {
        label: 'Cover (Colour)',
        copies: Math.max(1, Number(base.copies) || 1),
        color_mode: 'color',
        duplex_mode: 'single',
        paper_size: base.paper_size || 'A4',
        page_range: '1',
        collate: true,
        binding: false,
        staple: false,
        printer_name: '',
      },
      {
        label: 'Rest (B&W)',
        copies: Math.max(1, Number(base.copies) || 1),
        color_mode: 'bw',
        duplex_mode: base.duplex_mode || 'single',
        paper_size: base.paper_size || 'A4',
        page_range: `2-${job.page_count}`,
        collate: true,
        binding: Boolean(base.binding),
        staple: Boolean(base.staple),
        printer_name: '',
      },
    ]);
  };

  const removeSet = (idx: number) => {
    if (draftItems.length <= 1) return;
    if (draftItems[idx]?.status === 'Completed') {
      setError('Cannot remove an already-completed print set.');
      return;
    }
    setDraftItems((prev) => prev.filter((_, i) => i !== idx));
    setDirtySets(true);
  };

  const handleSave = async () => {
    if (!job) return;
    setSaving(true);
    setError('');
    try {
      const payload = draftItems.map((it) => ({
        label: it.label || '',
        copies: Math.max(1, Number(it.copies) || 1),
        color_mode: it.color_mode || 'bw',
        duplex_mode: it.duplex_mode || 'single',
        paper_size: it.paper_size || 'A4',
        page_range: (it.page_range || 'all').trim() || 'all',
        collate: it.collate !== false,
        binding: Boolean(it.binding),
        staple: Boolean(it.staple),
        printer_name: it.printer_override ?? '',
      }));
      const res = await api.replaceJobItems(job.id, payload);
      setJob(res.job);
      setDirtySets(false);
      onChanged(res.message);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Update failed');
    } finally {
      setSaving(false);
    }
  };

  const handleRetryItem = async (itemId: number) => {
    if (!job) return;
    setError('');
    try {
      const res = await api.retryJobItem(job.id, itemId);
      setJob(res.job);
      onChanged(res.message);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Retry failed');
    }
  };

  const handlePayment = async (status: string, method: string) => {
    if (!job) return;
    try {
      const res = await api.updatePayment(job.id, status, method);
      setJob(res.job);
      onChanged(`Payment marked ${status.toUpperCase()} for ${job.job_code}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Payment update failed');
    }
  };

  const handlePrint = async () => {
    if (!job) return;
    if (dirtySets) {
      setError('You have unsaved print set changes. Click "Save All Sets" first before printing.');
      return;
    }
    const count = job.items?.length || draftItems.length;
    if (
      !window.confirm(
        `Start printing ${job.job_code} (${count} print set${count > 1 ? 's' : ''}) now? Please verify preview, copies, colour, and paper size.`
      )
    )
      return;
    setError('');
    try {
      const res = await api.adminPrint(job.id);
      setJob(res.job);
      onChanged(res.message);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Print failed');
    }
  };

  const handleRetry = async () => {
    if (!job) return;
    setError('');
    try {
      const res = await api.retryJob(job.id);
      setJob(res.job);
      onChanged(res.message);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Retry failed');
    }
  };

  const handleCancel = async () => {
    if (!job) return;
    if (!window.confirm(`Cancel job ${job.job_code}? Cancelled jobs cannot be restarted.`)) return;
    setError('');
    try {
      const res = await api.cancelJob(job.id);
      setJob(res.job);
      onChanged(`Job ${job.job_code} cancelled.`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Cancel failed');
    }
  };

  const openReceipt = async () => {
    if (!job) return;
    const data = await api.receipt(job.id);
    setReceiptShop(data.shop);
  };

  if (!job) {
    return (
      <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
        <div className="bg-white rounded-xl p-8 text-sm text-slate-600 shadow-xl">
          {error || 'Loading print job details...'}
        </div>
      </div>
    );
  }

  const hashSynced =
    Boolean(job.settings_hash) &&
    (!job.confirmed_settings_hash || job.settings_hash === job.confirmed_settings_hash);

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-3 sm:p-5">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-6xl max-h-[92vh] flex flex-col overflow-hidden border border-slate-200">
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between bg-slate-50">
          <div className="flex items-center gap-3 min-w-0">
            <span className="font-mono text-sm font-extrabold text-blue-700 bg-blue-50 border border-blue-200 px-2.5 py-1 rounded-lg">
              {job.job_code}
            </span>
            <div className="min-w-0">
              <h2 className="text-base font-bold text-slate-900 truncate">{job.original_filename}</h2>
              <p className="text-xs text-slate-500">
                {job.customer_name} (+{job.customer_phone}) · {job.page_count} pages · {draftItems.length} print set
                {draftItems.length > 1 ? 's' : ''} · Received {formatDateTime(job.created_at)}
              </p>
            </div>
            <StatusBadge status={job.status} />
          </div>
          <button onClick={onClose} className="p-2 rounded-lg hover:bg-slate-200 text-slate-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        {error && (
          <div className="mx-5 mt-3 rounded-lg bg-red-50 border border-red-200 px-3.5 py-2 text-xs font-medium text-red-700">
            {error}
          </div>
        )}

        {/* Split Body */}
        <div className="flex-1 overflow-y-auto grid grid-cols-1 lg:grid-cols-12 gap-0 divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
          {/* Document Preview Pane */}
          <div className="lg:col-span-4 bg-slate-100 p-4 flex flex-col">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-bold uppercase tracking-wide text-slate-600">Safe Raster Preview</span>
              <a
                href={api.fileUrl(job.id)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:underline"
              >
                <Download className="h-3.5 w-3.5" /> Original
              </a>
            </div>

            <div className="flex-1 min-h-[260px] bg-white rounded-xl border border-slate-200 flex items-center justify-center overflow-hidden p-2">
              {job.preview_count > 0 ? (
                <img
                  src={api.previewUrl(job.id, pageIdx)}
                  alt={`Page ${pageIdx}`}
                  className="max-h-[400px] w-auto object-contain rounded shadow-sm"
                />
              ) : (
                <div className="text-center text-xs text-slate-500 p-6">
                  Preview image unavailable for this file type (or cleaned by retention policy).
                </div>
              )}
            </div>

            {job.preview_count > 1 && (
              <div className="mt-2 flex items-center justify-center gap-3 text-xs font-semibold text-slate-700">
                <button
                  disabled={pageIdx <= 1}
                  onClick={() => setPageIdx((p) => p - 1)}
                  className="p-1 rounded bg-white border border-slate-300 disabled:opacity-40"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <span>
                  Preview {pageIdx} / {job.preview_count} {job.page_count > job.preview_count ? `(of ${job.page_count})` : ''}
                </span>
                <button
                  disabled={pageIdx >= job.preview_count}
                  onClick={() => setPageIdx((p) => p + 1)}
                  className="p-1 rounded bg-white border border-slate-300 disabled:opacity-40"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            )}

            <div className="mt-3 rounded-lg bg-white border border-slate-200 p-2.5 text-[11px] text-slate-600 flex items-start gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-slate-800">Scan: {job.scan_status}</div>
                <div className="text-slate-500">
                  START Verified: <strong>{job.start_command_received ? 'Yes' : 'Not yet'}</strong> · Quote Hash:{' '}
                  <span className={`font-mono ${hashSynced ? 'text-emerald-700' : 'text-amber-700'}`}>
                    {job.settings_hash || 'pending'}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Right Controls Pane */}
          <div className="lg:col-span-8 flex flex-col">
            <div className="px-5 pt-3 border-b border-slate-200 flex gap-4 text-sm font-semibold">
              {[
                { key: 'specs', label: `Print Sets (${draftItems.length}) & Billing` },
                { key: 'chat', label: `WhatsApp Chat (${messages.length})` },
                { key: 'audit', label: `Safety Audit (${logs.length})` },
              ].map((t) => (
                <button
                  key={t.key}
                  onClick={() => setTab(t.key as typeof tab)}
                  className={`pb-2.5 border-b-2 transition-colors ${
                    tab === t.key ? 'border-blue-600 text-blue-700' : 'border-transparent text-slate-500 hover:text-slate-800'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <div className="p-5 flex-1 overflow-y-auto space-y-4">
              {tab === 'specs' && (
                <>
                  {job.raw_instructions && (
                    <div className="rounded-lg bg-blue-50 border border-blue-100 p-3 text-xs">
                      <div className="font-bold text-blue-800 mb-1">Customer WhatsApp Instructions</div>
                      <p className="text-slate-700 whitespace-pre-line">{job.raw_instructions}</p>
                    </div>
                  )}

                  {job.error_message && (
                    <div className="rounded-lg bg-red-50 border border-red-200 p-3 text-xs text-red-700 font-medium">
                      <strong>Print Error:</strong> {job.error_message}
                    </div>
                  )}

                  {/* Quick Split / Add Variant Toolbar */}
                  {editable && (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => addSet('color')}
                        className="inline-flex items-center gap-1 rounded-lg bg-purple-50 hover:bg-purple-100 text-purple-800 border border-purple-200 px-2.5 py-1.5 text-xs font-semibold"
                      >
                        <CopyPlus className="h-3.5 w-3.5" /> + Add Colour Copy
                      </button>
                      <button
                        type="button"
                        onClick={() => addSet('bw')}
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-300 px-2.5 py-1.5 text-xs font-semibold"
                      >
                        <Plus className="h-3.5 w-3.5" /> + Add B&amp;W Copy
                      </button>
                      {job.page_count >= 2 && !draftItems.some((d) => d.status === 'Completed') && (
                        <button
                          type="button"
                          onClick={applyPage1ColorSplit}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-200 px-2.5 py-1.5 text-xs font-semibold"
                        >
                          <Scissors className="h-3.5 w-3.5" /> Split: P1 Colour / Rest B&amp;W
                        </button>
                      )}
                      <button
                        onClick={handleSave}
                        disabled={saving}
                        className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white px-3.5 py-1.5 text-xs font-semibold"
                      >
                        <Save className="h-3.5 w-3.5" />
                        {saving ? 'Saving...' : 'Save All Sets'}
                      </button>
                    </div>
                  )}

                  {/* Variant Cards */}
                  <div className="space-y-3">
                    {draftItems.map((it, idx) => {
                      const itemEditable = Boolean(editable) && it.status !== 'Completed';
                      return (
                      <div
                        key={it.id || `draft-${idx}`}
                        className={`rounded-xl border p-3.5 space-y-3 ${
                          it.color_mode === 'color'
                            ? 'border-purple-200 bg-purple-50/20'
                            : 'border-slate-200 bg-white'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs font-bold text-slate-700 bg-slate-100 border border-slate-200 px-2 py-0.5 rounded">
                              {it.item_code || `Set ${idx + 1}`}
                            </span>
                            <input
                              type="text"
                              disabled={!itemEditable}
                              value={it.label || ''}
                              onChange={(e) => updateItemField(idx, 'label', e.target.value)}
                              placeholder={`Set ${idx + 1} label`}
                              className="text-xs font-semibold text-slate-800 bg-transparent border-b border-transparent focus:border-blue-500 focus:outline-none px-1 py-0.5"
                            />
                            {it.status && (
                              <span
                                className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded border ${
                                  it.status === 'Completed'
                                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                    : it.status === 'Failed'
                                    ? 'bg-red-50 text-red-700 border-red-200'
                                    : 'bg-slate-100 text-slate-600 border-slate-200'
                                }`}
                              >
                                {it.status}
                              </span>
                            )}
                          </div>

                          <div className="flex items-center gap-2">
                            {it.subtotal !== undefined && (
                              <span className="text-xs font-bold text-slate-800">
                                {formatINR(it.subtotal)} ({it.total_sheets || 0} sh)
                              </span>
                            )}
                            {it.id && it.status === 'Failed' && (
                              <button
                                onClick={() => handleRetryItem(it.id!)}
                                disabled={emergencyStop}
                                className="inline-flex items-center gap-1 rounded-md bg-amber-600 hover:bg-amber-700 text-white px-2 py-1 text-[11px] font-semibold"
                              >
                                <RotateCcw className="h-3 w-3" /> Retry Set
                              </button>
                            )}
                            {itemEditable && draftItems.length > 1 && (
                              <button
                                type="button"
                                onClick={() => removeSet(idx)}
                                className="p-1 rounded hover:bg-red-50 text-red-600"
                                title="Remove set"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </div>
                        </div>

                        <div className="grid grid-cols-2 sm:grid-cols-6 gap-2.5 text-xs">
                          <div>
                            <label className="block text-[11px] font-semibold text-slate-500 mb-0.5">Copies</label>
                            <input
                              type="number"
                              min={1}
                              max={5000}
                              disabled={!itemEditable}
                              value={it.copies}
                              onChange={(e) => updateItemField(idx, 'copies', Math.max(1, Number(e.target.value) || 1))}
                              className="w-full rounded-lg border border-slate-300 px-2 py-1.5 disabled:bg-slate-100"
                            />
                          </div>
                          <div>
                            <label className="block text-[11px] font-semibold text-slate-500 mb-0.5">Colour</label>
                            <select
                              disabled={!itemEditable}
                              value={it.color_mode || 'bw'}
                              onChange={(e) => updateItemField(idx, 'color_mode', e.target.value as 'bw' | 'color')}
                              className="w-full rounded-lg border border-slate-300 px-2 py-1.5 disabled:bg-slate-100"
                            >
                              <option value="bw">B&amp;W</option>
                              <option value="color">Colour</option>
                            </select>
                          </div>
                          <div>
                            <label className="block text-[11px] font-semibold text-slate-500 mb-0.5">Sides</label>
                            <select
                              disabled={!itemEditable}
                              value={it.duplex_mode || 'single'}
                              onChange={(e) => updateItemField(idx, 'duplex_mode', e.target.value as 'single' | 'double')}
                              className="w-full rounded-lg border border-slate-300 px-2 py-1.5 disabled:bg-slate-100"
                            >
                              <option value="single">Single</option>
                              <option value="double">Double</option>
                            </select>
                          </div>
                          <div>
                            <label className="block text-[11px] font-semibold text-slate-500 mb-0.5">Size</label>
                            <select
                              disabled={!itemEditable}
                              value={it.paper_size || 'A4'}
                              onChange={(e) => updateItemField(idx, 'paper_size', e.target.value)}
                              className="w-full rounded-lg border border-slate-300 px-2 py-1.5 disabled:bg-slate-100"
                            >
                              <option value="A4">A4</option>
                              <option value="A3">A3</option>
                              <option value="Letter">Letter</option>
                              <option value="Legal">Legal</option>
                            </select>
                          </div>
                          <div className="col-span-2">
                            <label className="block text-[11px] font-semibold text-slate-500 mb-0.5">Pages (all, 1, 2-5)</label>
                            <input
                              type="text"
                              disabled={!itemEditable}
                              value={it.page_range || 'all'}
                              onChange={(e) => updateItemField(idx, 'page_range', e.target.value)}
                              className="w-full rounded-lg border border-slate-300 px-2 py-1.5 disabled:bg-slate-100"
                            />
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-3 text-xs">
                          <label className="inline-flex items-center gap-1.5 cursor-pointer">
                            <input
                              type="checkbox"
                              disabled={!itemEditable}
                              checked={Boolean(it.binding)}
                              onChange={(e) => updateItemField(idx, 'binding', e.target.checked)}
                              className="rounded"
                            />
                            Spiral Bind
                          </label>
                          <label className="inline-flex items-center gap-1.5 cursor-pointer">
                            <input
                              type="checkbox"
                              disabled={!itemEditable}
                              checked={Boolean(it.staple)}
                              onChange={(e) => updateItemField(idx, 'staple', e.target.checked)}
                              className="rounded"
                            />
                            Stapled
                          </label>
                          <div className="ml-auto flex items-center gap-1.5 min-w-[200px]">
                            <span className="text-[11px] text-slate-500 whitespace-nowrap">Printer:</span>
                            <select
                              disabled={!itemEditable}
                              value={it.printer_name || ''}
                              onChange={(e) => updateItemField(idx, 'printer_name', e.target.value)}
                              className="w-full rounded-md border border-slate-300 px-2 py-1 text-[11px] disabled:bg-slate-100"
                            >
                              <option value="">Auto-route ({it.color_mode === 'color' ? 'Colour' : 'B&W'})</option>
                              {printers.map((p) => (
                                <option key={p.name} value={p.name}>
                                  {p.name}
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>
                        {it.error_message && (
                          <div className="text-[11px] text-red-600 font-medium">{it.error_message}</div>
                        )}
                      </div>
                      );
                    })}
                  </div>

                  {/* Cost & Payment Card */}
                  <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="text-xs font-semibold text-slate-500">
                          Combined Total ({job.total_sheets} sheets across {job.items?.length || draftItems.length} set
                          {(job.items?.length || draftItems.length) > 1 ? 's' : ''})
                        </div>
                        <div className="text-2xl font-extrabold text-slate-900">{formatINR(job.estimated_cost)}</div>
                      </div>
                      <button
                        onClick={openReceipt}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-700"
                      >
                        <Receipt className="h-4 w-4" />
                        Printable Receipt
                      </button>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-200 text-xs">
                      <span className="font-semibold text-slate-600">Payment:</span>
                      <button
                        onClick={() => handlePayment('paid', 'upi')}
                        className={`px-2.5 py-1 rounded-md font-semibold border ${
                          job.payment_status === 'paid' && job.payment_method === 'upi'
                            ? 'bg-emerald-600 text-white border-emerald-600'
                            : 'bg-white border-slate-300 text-slate-700 hover:bg-emerald-50'
                        }`}
                      >
                        <CheckCircle2 className="h-3 w-3 inline mr-1" />
                        Paid (UPI)
                      </button>
                      <button
                        onClick={() => handlePayment('paid', 'cash')}
                        className={`px-2.5 py-1 rounded-md font-semibold border ${
                          job.payment_status === 'paid' && job.payment_method === 'cash'
                            ? 'bg-emerald-600 text-white border-emerald-600'
                            : 'bg-white border-slate-300 text-slate-700 hover:bg-emerald-50'
                        }`}
                      >
                        <CheckCircle2 className="h-3 w-3 inline mr-1" />
                        Paid (Cash)
                      </button>
                      <button
                        onClick={() => handlePayment('unpaid', '')}
                        className={`px-2.5 py-1 rounded-md font-semibold border ${
                          job.payment_status === 'unpaid'
                            ? 'bg-amber-100 text-amber-800 border-amber-300'
                            : 'bg-white border-slate-300 text-slate-700'
                        }`}
                      >
                        Unpaid
                      </button>
                    </div>
                  </div>
                </>
              )}

              {tab === 'chat' && (
                <div className="space-y-2.5 max-h-[380px] overflow-y-auto pr-1">
                  {messages.map((m) => (
                    <div key={m.id} className={`flex ${m.direction === 'inbound' ? 'justify-start' : 'justify-end'}`}>
                      <div
                        className={`max-w-[85%] rounded-xl px-3 py-2 text-xs whitespace-pre-line border ${
                          m.direction === 'inbound'
                            ? 'bg-white border-slate-200 text-slate-800'
                            : 'bg-blue-600 border-blue-600 text-white'
                        }`}
                      >
                        {m.attachment_name && (
                          <div className={`font-semibold mb-1 ${m.direction === 'inbound' ? 'text-blue-700' : 'text-blue-100'}`}>
                            📎 {m.attachment_name}
                          </div>
                        )}
                        <div>{m.body}</div>
                        <div className={`text-[10px] mt-1 ${m.direction === 'inbound' ? 'text-slate-400' : 'text-blue-200'}`}>
                          {formatDateTime(m.created_at)}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {tab === 'audit' && (
                <div className="space-y-2">
                  {logs.map((l) => (
                    <div key={l.id} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs">
                      <div className="flex justify-between font-semibold text-slate-800">
                        <span>{l.event_type}</span>
                        <span className="text-slate-400 font-normal">{formatDateTime(l.created_at)}</span>
                      </div>
                      <p className="text-slate-600 mt-0.5">{l.details}</p>
                      <div className="text-[10px] text-slate-400 mt-0.5">Actor: {l.actor}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Action Footer */}
            <div className="px-5 py-3.5 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {!['Completed', 'Cancelled'].includes(job.status) && (
                  <button
                    onClick={handleCancel}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-white hover:bg-red-50 text-red-700 px-3.5 py-2 text-xs font-semibold"
                  >
                    <XCircle className="h-4 w-4" />
                    Cancel Job
                  </button>
                )}
              </div>

              <div className="flex items-center gap-2">
                {(job.status === 'Failed' || job.status === 'Partially Completed') && (
                  <button
                    onClick={handleRetry}
                    disabled={emergencyStop}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 disabled:bg-amber-300 text-white px-4 py-2 text-xs font-semibold"
                  >
                    <RotateCcw className="h-4 w-4" />
                    Retry Failed Sets
                  </button>
                )}

                {['Document Received', 'Waiting for START', 'Ready to Print'].includes(job.status) && (
                  <button
                    onClick={handlePrint}
                    disabled={emergencyStop}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:bg-slate-400 text-white px-4 py-2 text-xs font-semibold"
                  >
                    <Printer className="h-4 w-4" />
                    Start Print
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>

      {receiptShop && <ReceiptView job={job} shop={receiptShop} onClose={() => setReceiptShop(null)} />}
    </div>
  );
}
