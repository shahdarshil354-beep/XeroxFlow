import type { JobStatus } from '../types';

const STATUS_STYLES: Record<JobStatus, { bg: string; text: string; dot: string; border: string }> = {
  'New Request': { bg: 'bg-slate-100', text: 'text-slate-700', dot: 'bg-slate-400', border: 'border-slate-200' },
  'Document Received': { bg: 'bg-amber-50', text: 'text-amber-800', dot: 'bg-amber-500', border: 'border-amber-200' },
  'Waiting for START': { bg: 'bg-blue-50', text: 'text-blue-700', dot: 'bg-blue-600', border: 'border-blue-200' },
  'Ready to Print': { bg: 'bg-indigo-50', text: 'text-indigo-700', dot: 'bg-indigo-600', border: 'border-indigo-200' },
  Printing: { bg: 'bg-cyan-50', text: 'text-cyan-800', dot: 'bg-cyan-600', border: 'border-cyan-200' },
  'Partially Completed': { bg: 'bg-orange-50', text: 'text-orange-800', dot: 'bg-orange-500', border: 'border-orange-200' },
  Completed: { bg: 'bg-emerald-50', text: 'text-emerald-800', dot: 'bg-emerald-600', border: 'border-emerald-200' },
  Failed: { bg: 'bg-red-50', text: 'text-red-700', dot: 'bg-red-600', border: 'border-red-200' },
  Cancelled: { bg: 'bg-slate-100', text: 'text-slate-500', dot: 'bg-slate-400', border: 'border-slate-200' },
};

const STATUS_LABELS: Record<JobStatus, string> = {
  'New Request': 'New Request',
  'Document Received': 'Needs Info',
  'Waiting for START': 'Pending Review',
  'Ready to Print': 'Confirmed — Review',
  Printing: 'Printing',
  'Partially Completed': 'Partially Completed',
  Completed: 'Completed',
  Failed: 'Failed',
  Cancelled: 'Cancelled',
};

export function StatusBadge({ status }: { status: JobStatus }) {
  const s = STATUS_STYLES[status] || STATUS_STYLES['New Request'];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${s.bg} ${s.text} ${s.border}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
      {STATUS_LABELS[status] || status}
    </span>
  );
}
