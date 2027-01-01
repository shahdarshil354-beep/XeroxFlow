import { Copy, ExternalLink, Printer, QrCode } from 'lucide-react';
import { api } from '../api';

interface Props {
  shopName: string;
  shopCode: string;
  whatsappNumber: string;
  waQrLink: string;
  versionKey?: string;
  onNotice: (msg: string) => void;
}

export function CounterQrCard({ shopName, shopCode, whatsappNumber, waQrLink, versionKey = '', onNotice }: Props) {
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(waQrLink);
      onNotice('WhatsApp customer link copied!');
    } catch {
      onNotice(waQrLink);
    }
  };

  return (
    <div className="bg-white border border-blue-200 rounded-xl shadow-sm p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <QrCode className="h-5 w-5 text-blue-600" />
          <div>
            <h3 className="text-sm font-bold text-slate-900">Counter QR Sticker (Print &amp; Paste on Desk)</h3>
            <p className="text-xs text-slate-500">Customers scan this once — WhatsApp opens straight to your shop queue.</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700"
          >
            <Copy className="h-3.5 w-3.5" /> Copy Link
          </button>
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white px-3 py-1.5 text-xs font-semibold"
          >
            <Printer className="h-3.5 w-3.5" /> Print Standee
          </button>
        </div>
      </div>

      {/* Printable area (reuses @media print rules from index.css) */}
      <div
        id="receipt-print-area"
        className="mx-auto max-w-sm rounded-2xl border-2 border-blue-600 bg-gradient-to-b from-blue-600 to-blue-700 p-1 shadow-md"
      >
        <div className="bg-white rounded-xl p-5 text-center space-y-3">
          <div className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 border border-blue-200 px-3 py-1 text-[11px] font-bold text-blue-700 uppercase tracking-wide">
            Scan to Print on WhatsApp
          </div>
          <div className="text-lg font-extrabold text-slate-900 leading-tight">{shopName || 'Your Photocopy Shop'}</div>

          <div className="mx-auto w-48 h-48 rounded-xl border border-slate-200 bg-white p-2 flex items-center justify-center">
            <img
              src={api.hubQrSvgUrl(`${shopCode}-${whatsappNumber}-${versionKey}`)}
              alt={`WhatsApp QR for ${shopCode}`}
              className="w-full h-full object-contain"
            />
          </div>

          <div className="rounded-lg bg-slate-900 text-white py-2 px-4 inline-block">
            <div className="text-[10px] uppercase tracking-widest text-slate-300">Shop Code</div>
            <div className="text-xl font-mono font-extrabold tracking-wider">{shopCode}</div>
          </div>

          <ol className="text-left text-xs text-slate-700 space-y-1 bg-slate-50 rounded-lg p-3 border border-slate-200">
            <li><strong>1.</strong> Scan QR &amp; send <strong>{shopCode}</strong> on WhatsApp</li>
            <li><strong>2.</strong> Send your PDF / photo &amp; print instructions</li>
            <li><strong>3.</strong> Reply <strong>START</strong> to begin printing</li>
          </ol>

          <div className="text-[10px] text-slate-400">
            WhatsApp: +{whatsappNumber} · Powered by XeroxFlow
          </div>
        </div>
      </div>

      <div className="text-center">
        <a
          href={waQrLink}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:underline font-mono"
        >
          {waQrLink}
          <ExternalLink className="h-3 w-3" />
        </a>
      </div>
    </div>
  );
}
