import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileJson, Printer, RefreshCw } from 'lucide-react';
import { api } from '../api';
import type { PrinterInfo, PrinterRouting } from '../types';

interface Props {
  onNotice: (msg: string) => void;
}

export function PrintersPanel({ onNotice }: Props) {
  const [printers, setPrinters] = useState<PrinterInfo[]>([]);
  const [defaultPrinter, setDefaultPrinter] = useState('');
  const [routing, setRouting] = useState<PrinterRouting>({
    default_printer: '',
    default_bw_printer: '',
    default_color_printer: '',
    default_a3_printer: '',
  });
  const [failNext, setFailNext] = useState(false);
  const [artifacts, setArtifacts] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(false);
  const [savingRouting, setSavingRouting] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.printers();
      setPrinters(res.printers);
      setDefaultPrinter(res.default_printer);
      if (res.routing) {
        setRouting(res.routing);
      } else {
        setRouting((prev) => ({ ...prev, default_printer: res.default_printer }));
      }
      setFailNext(res.simulate_printer_fail_next);
      setArtifacts(res.virtual_artifacts);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const selectPrinter = async (name: string) => {
    await api.setDefaultPrinter(name);
    setDefaultPrinter(name);
    setRouting((prev) => ({ ...prev, default_printer: name }));
    onNotice(`Default printer set to "${name}".`);
  };

  const saveRouting = async () => {
    setSavingRouting(true);
    try {
      const res = await api.setPrinterRouting({
        default_bw_printer: routing.default_bw_printer,
        default_color_printer: routing.default_color_printer,
        default_a3_printer: routing.default_a3_printer,
      });
      setRouting(res.routing);
      onNotice('Printer auto-routing rules saved (B&W / Colour / A3).');
    } finally {
      setSavingRouting(false);
    }
  };

  const toggleFailNext = async () => {
    const next = !failNext;
    await api.setSimulateFail(next);
    setFailNext(next);
    onNotice(next ? 'Next virtual print will simulate a paper-jam failure.' : 'Simulated error cleared.');
  };

  return (
    <div className="space-y-5">
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="text-base font-bold text-slate-900">Connected Printers &amp; Virtual Simulator</h2>
            <p className="text-xs text-slate-500">
              Select the default Windows USB/network printer or use the Virtual Printer Simulator for safe testing.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={toggleFailNext}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold ${
                failNext
                  ? 'bg-red-600 text-white border-red-600'
                  : 'bg-amber-50 text-amber-800 border-amber-200 hover:bg-amber-100'
              }`}
            >
              <AlertTriangle className="h-3.5 w-3.5" />
              {failNext ? 'Paper-Jam Test ARMED' : 'Test Error Recovery'}
            </button>
            <button
              onClick={load}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Detect Printers
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {printers.map((p) => {
            const isDefault = p.name === defaultPrinter;
            return (
              <div
                key={p.name}
                className={`rounded-xl border p-4 transition-colors ${
                  isDefault ? 'border-blue-600 bg-blue-50/40 ring-1 ring-blue-600' : 'border-slate-200 bg-white'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-start gap-3">
                    <div
                      className={`h-10 w-10 rounded-lg flex items-center justify-center ${
                        isDefault ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      <Printer className="h-5 w-5" />
                    </div>
                    <div>
                      <div className="text-sm font-bold text-slate-900">{p.name}</div>
                      <div className="text-xs text-slate-500 mt-0.5">{p.driver}</div>
                      <div className="text-[11px] text-slate-500 mt-1">
                        Status: <strong className="text-emerald-700">{p.status}</strong> · Port: {p.port || 'Local'}
                      </div>
                    </div>
                  </div>
                  {isDefault ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-blue-600 text-white px-2.5 py-0.5 text-[11px] font-semibold">
                      <CheckCircle2 className="h-3 w-3" /> Default
                    </span>
                  ) : (
                    <button
                      onClick={() => selectPrinter(p.name)}
                      className="rounded-lg border border-slate-300 bg-white hover:bg-blue-50 hover:border-blue-400 px-3 py-1.5 text-xs font-semibold text-slate-700"
                    >
                      Set Default
                    </button>
                  )}
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {p.paper_sizes.map((s) => (
                    <span key={s} className="text-[10px] font-semibold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                      {s}
                    </span>
                  ))}
                  {p.supports_color && (
                    <span className="text-[10px] font-semibold bg-purple-50 text-purple-700 px-2 py-0.5 rounded">Colour</span>
                  )}
                  {p.supports_duplex && (
                    <span className="text-[10px] font-semibold bg-cyan-50 text-cyan-700 px-2 py-0.5 rounded">Duplex</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <div className="mt-4 rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-600">
          <strong>Tip for physical Windows printers:</strong> Install <strong>SumatraPDF</strong> (free, lightweight) on the shop PC for silent, automated duplex, colour/monochrome, A4/A3, and page-range spooling. XeroxFlow detects it automatically.
        </div>
      </div>

      {/* Auto-Routing Rules for Mixed Orders */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-slate-900">Automatic Printer Routing (B&amp;W / Colour / A3)</h3>
            <p className="text-xs text-slate-500">
              When a customer orders &ldquo;1 copy B&amp;W and 1 copy colour&rdquo;, XeroxFlow automatically sends each set to the matching machine.
            </p>
          </div>
          <button
            onClick={saveRouting}
            disabled={savingRouting}
            className="rounded-lg bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white px-3.5 py-2 text-xs font-semibold"
          >
            {savingRouting ? 'Saving...' : 'Save Routing'}
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
          {[
            { key: 'default_bw_printer' as const, label: 'B&W Laser Printer' },
            { key: 'default_color_printer' as const, label: 'Colour Printer' },
            { key: 'default_a3_printer' as const, label: 'A3 / Large Format Printer' },
          ].map((rule) => (
            <div key={rule.key}>
              <label className="block font-semibold text-slate-700 mb-1">{rule.label}</label>
              <select
                value={routing[rule.key] || ''}
                onChange={(e) => setRouting((prev) => ({ ...prev, [rule.key]: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="">Use Default Printer ({defaultPrinter || 'Simulator'})</option>
                {printers.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          ))}
        </div>
      </div>

      {/* Virtual Printer Output Log */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center gap-2">
          <FileJson className="h-4 w-4 text-blue-600" />
          <h3 className="text-sm font-bold text-slate-900">Virtual Printer Spool Tickets ({artifacts.length})</h3>
        </div>
        {artifacts.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            No virtual print tickets generated yet. Incoming WhatsApp jobs sent to the virtual printer will appear here.
          </div>
        ) : (
          <div className="divide-y divide-slate-100 max-h-[340px] overflow-y-auto">
            {artifacts.map((art, i) => (
              <div key={i} className="px-5 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <span className="font-mono font-bold text-blue-700 mr-2">
                    {String(art.item_code || art.job_code || '')}
                  </span>
                  <span className="font-semibold text-slate-900">{String(art.original_filename || '')}</span>
                  <span className="text-slate-500 ml-2">
                    ({String(art.copies)}x · {String(art.color_mode)} · {String(art.duplex_mode)} · {String(art.paper_size)}
                    {art.page_range && art.page_range !== 'all' ? ` · p.${String(art.page_range)}` : ''})
                  </span>
                </div>
                <div className="text-slate-500">
                  {String(art.total_sheets)} sheets · ₹{String(art.estimated_cost_inr)} ·{' '}
                  <span className="text-emerald-700 font-semibold">{String(art.printed_at || '').slice(11, 19)}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
