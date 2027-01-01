import { useEffect, useState } from 'react';
import { IndianRupee, Save } from 'lucide-react';
import { api } from '../api';
import type { PricingConfig } from '../types';

interface Props {
  onNotice: (msg: string) => void;
}

export function PricingPanel({ onNotice }: Props) {
  const [pricing, setPricing] = useState<PricingConfig | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api.pricing().then((r) => setPricing(r.pricing)).catch(() => {});
  }, []);

  if (!pricing) return <div className="p-8 text-sm text-slate-500">Loading pricing rules...</div>;

  const setField = (key: keyof PricingConfig, val: number | boolean) => {
    setPricing((prev) => (prev ? { ...prev, [key]: val } : prev));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const res = await api.savePricing(pricing);
      setPricing(res.pricing);
      onNotice('Pricing updated! All new estimates will use these rates.');
    } finally {
      setSaving(false);
    }
  };

  const numInput = (label: string, key: keyof PricingConfig, step = '0.5') => (
    <div>
      <label className="block text-xs font-semibold text-slate-600 mb-1">{label}</label>
      <div className="relative">
        <span className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-xs">₹</span>
        <input
          type="number"
          step={step}
          min={0}
          value={Number(pricing[key])}
          onChange={(e) => setField(key, Number(e.target.value) || 0)}
          className="w-full rounded-lg border border-slate-300 pl-7 pr-3 py-2 text-sm font-semibold focus:border-blue-600 focus:outline-none"
        />
      </div>
    </div>
  );

  return (
    <form onSubmit={handleSave} className="max-w-3xl space-y-5">
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 space-y-5">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2">
            <IndianRupee className="h-5 w-5 text-blue-600" />
            <div>
              <h2 className="text-base font-bold text-slate-900">Per-Sheet Printing Rates (INR)</h2>
              <p className="text-xs text-slate-500">Double-sided rates are charged per physical sheet (front + back).</p>
            </div>
          </div>
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 text-sm font-semibold"
          >
            <Save className="h-4 w-4" />
            {saving ? 'Saving...' : 'Save Rates'}
          </button>
        </div>

        <div>
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">A4 Paper Size</h3>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {numInput('B&W Single-Sided', 'bw_single_a4')}
            {numInput('B&W Double-Sided', 'bw_double_a4')}
            {numInput('Colour Single-Sided', 'color_single_a4')}
            {numInput('Colour Double-Sided', 'color_double_a4')}
          </div>
        </div>

        <div>
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">A3 Paper Size</h3>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {numInput('B&W Single-Sided', 'bw_single_a3')}
            {numInput('B&W Double-Sided', 'bw_double_a3')}
            {numInput('Colour Single-Sided', 'color_single_a3')}
            {numInput('Colour Double-Sided', 'color_double_a3')}
          </div>
        </div>

        <div>
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">Finishing &amp; Bulk Discounts</h3>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {numInput('Spiral Binding / set', 'spiral_binding_fee', '1')}
            {numInput('Staple Fee / set', 'staple_fee', '1')}
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Bulk Discount At (sheets)</label>
              <input
                type="number"
                min={0}
                value={pricing.bulk_discount_threshold_sheets}
                onChange={(e) => setField('bulk_discount_threshold_sheets', Number(e.target.value) || 0)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Bulk Discount (%)</label>
              <input
                type="number"
                step="0.5"
                min={0}
                max={90}
                value={pricing.bulk_discount_percent}
                onChange={(e) => setField('bulk_discount_percent', Number(e.target.value) || 0)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold"
              />
            </div>
          </div>
        </div>

        <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center gap-5">
          <label className="inline-flex items-center gap-2 text-sm font-semibold text-slate-800 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(pricing.odd_duplex_single_rate)}
              onChange={(e) => setField('odd_duplex_single_rate', e.target.checked)}
              className="rounded"
            />
            Charge odd last duplex page at single-sided rate
          </label>
          <label className="inline-flex items-center gap-2 text-sm font-semibold text-slate-800 cursor-pointer">
            <input
              type="checkbox"
              checked={pricing.gst_enabled}
              onChange={(e) => setField('gst_enabled', e.target.checked)}
              className="rounded"
            />
            Apply GST on invoices
          </label>
          {pricing.gst_enabled && (
            <div className="flex items-center gap-2 text-sm">
              <span className="text-slate-600">GST Rate (%):</span>
              <input
                type="number"
                value={pricing.gst_percent}
                onChange={(e) => setField('gst_percent', Number(e.target.value) || 0)}
                className="w-20 rounded-lg border border-slate-300 px-2.5 py-1 text-sm font-semibold"
              />
            </div>
          )}
        </div>
      </div>
    </form>
  );
}
