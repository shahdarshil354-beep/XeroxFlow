import { formatDateTime, formatINR } from '../api';
import type { PrintJob } from '../types';

interface Props {
  job: PrintJob;
  shop: { name: string; address: string; phone: string; gstin: string };
  onClose: () => void;
}

export function ReceiptView({ job, shop, onClose }: Props) {
  return (
    <div className="fixed inset-0 z-[60] bg-slate-900/60 flex items-center justify-center p-4">
      <div className="bg-white rounded-xl shadow-2xl max-w-md w-full overflow-hidden">
        <div id="receipt-print-area" className="p-6 text-slate-900">
          <div className="text-center border-b-2 border-dashed border-slate-300 pb-4">
            <h2 className="text-xl font-extrabold tracking-tight">{shop.name || 'XeroxFlow Print Shop'}</h2>
            {shop.address && <p className="text-xs text-slate-600 mt-1">{shop.address}</p>}
            {shop.phone && <p className="text-xs text-slate-600">Ph: {shop.phone}</p>}
            {shop.gstin && <p className="text-xs text-slate-500 mt-0.5">GSTIN: {shop.gstin}</p>}
          </div>

          <div className="py-3 border-b border-dashed border-slate-300 text-xs space-y-1">
            <div className="flex justify-between">
              <span className="text-slate-500">Order ID:</span>
              <span className="font-mono font-bold">{job.job_code}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Date:</span>
              <span>{formatDateTime(job.completed_at || job.created_at)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Customer:</span>
              <span className="font-medium">{job.customer_name} (+{job.customer_phone})</span>
            </div>
          </div>

          <div className="py-3 border-b border-dashed border-slate-300 text-xs space-y-1.5">
            <div className="font-semibold text-slate-800 truncate">{job.original_filename}</div>
            {job.items && job.items.length > 1 ? (
              <div className="space-y-1.5 pt-1">
                {job.items.map((it, idx) => (
                  <div key={it.id || idx} className="flex justify-between gap-2 text-slate-700 border-b border-dotted border-slate-200 pb-1 last:border-b-0">
                    <div className="min-w-0">
                      <div className="font-semibold">
                        Set {idx + 1}: {it.copies} × {it.color_mode === 'color' ? 'Colour' : 'B&W'} ({it.duplex_mode === 'double' ? 'Double' : 'Single'}, {it.paper_size})
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {it.page_range === 'all' ? `All ${job.page_count}p` : `Pages ${it.page_range}`} · {it.total_sheets || 0} sheets
                        {it.binding ? ' · Binding' : ''}
                        {it.staple ? ' · Staple' : ''}
                      </div>
                    </div>
                    <span className="font-semibold whitespace-nowrap">{formatINR(it.subtotal || 0)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <>
                <div className="flex justify-between text-slate-600">
                  <span>Document Pages / Range</span>
                  <span>{job.selected_pages} of {job.page_count} ({job.page_range})</span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Copies × Mode</span>
                  <span>
                    {job.copies} × {job.color_mode === 'color' ? 'Colour' : 'B&W'} ({job.duplex_mode === 'double' ? 'Double' : 'Single'})
                  </span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Paper Size</span>
                  <span>{job.paper_size}</span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Total Physical Sheets</span>
                  <span className="font-semibold">{job.total_sheets} sheets @ {formatINR(job.rate_per_sheet)}</span>
                </div>
                {job.binding && (
                  <div className="flex justify-between text-slate-600">
                    <span>Spiral Binding</span>
                    <span>Included ({job.copies} sets)</span>
                  </div>
                )}
                {job.staple && (
                  <div className="flex justify-between text-slate-600">
                    <span>Stapling</span>
                    <span>Included ({job.copies} sets)</span>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="py-3 space-y-1 text-sm">
            <div className="flex justify-between text-xs text-slate-600">
              <span>Subtotal</span>
              <span>{formatINR(job.subtotal)}</span>
            </div>
            {job.discount > 0 && (
              <div className="flex justify-between text-xs text-emerald-700">
                <span>Bulk Discount</span>
                <span>-{formatINR(job.discount)}</span>
              </div>
            )}
            {job.gst_amount > 0 && (
              <div className="flex justify-between text-xs text-slate-600">
                <span>GST</span>
                <span>{formatINR(job.gst_amount)}</span>
              </div>
            )}
            <div className="flex justify-between text-base font-extrabold pt-2 border-t border-slate-300">
              <span>TOTAL</span>
              <span>{formatINR(job.estimated_cost)}</span>
            </div>
            <div className="flex justify-between text-xs pt-1">
              <span className="text-slate-500">Payment Status:</span>
              <span className="font-bold uppercase">
                {job.payment_status} {job.payment_method ? `(${job.payment_method})` : ''}
              </span>
            </div>
          </div>

          <p className="text-center text-[11px] text-slate-500 pt-3 border-t border-dashed border-slate-300">
            Thank you for printing with {shop.name || 'XeroxFlow'}!
          </p>
        </div>

        <div className="bg-slate-50 border-t border-slate-200 px-5 py-3 flex justify-end gap-2 print:hidden">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm font-medium text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-100"
          >
            Close
          </button>
          <button
            onClick={() => window.print()}
            className="px-4 py-2 text-sm font-semibold text-white bg-blue-600 rounded-lg hover:bg-blue-700"
          >
            Print Receipt
          </button>
        </div>
      </div>
    </div>
  );
}
