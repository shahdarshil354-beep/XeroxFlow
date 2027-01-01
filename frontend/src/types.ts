export type JobStatus =
  | 'New Request'
  | 'Document Received'
  | 'Waiting for START'
  | 'Ready to Print'
  | 'Printing'
  | 'Partially Completed'
  | 'Completed'
  | 'Failed'
  | 'Cancelled';

export interface JobItem {
  id?: number;
  job_id?: number;
  item_index?: number;
  item_code?: string;
  label: string;
  copies: number;
  color_mode: 'bw' | 'color' | null;
  duplex_mode: 'single' | 'double' | null;
  paper_size: string;
  page_range: string;
  collate: boolean;
  binding: boolean;
  staple: boolean;
  printer_name: string;
  printer_override?: string;
  selected_pages?: number;
  sheets_per_copy?: number;
  total_sheets?: number;
  total_impressions?: number;
  rate_per_sheet?: number;
  subtotal?: number;
  status?: string;
  print_attempts?: number;
  error_message?: string;
  print_artifact_path?: string;
}

export interface PrinterRouting {
  default_printer: string;
  default_bw_printer: string;
  default_color_printer: string;
  default_a3_printer: string;
}

export interface PrintJob {
  id: number;
  job_code: string;
  customer_phone: string;
  customer_name: string;
  original_filename: string;
  stored_filename: string;
  file_ext: string;
  file_size_bytes: number;
  file_sha256: string;
  scan_status: string;
  scan_warnings: string[];
  page_count: number;
  preview_count: number;
  raw_instructions: string;
  copies: number | null;
  color_mode: 'bw' | 'color' | 'mixed' | null;
  duplex_mode: 'single' | 'double' | 'mixed' | null;
  paper_size: string;
  page_range: string;
  collate: boolean;
  binding: boolean;
  staple: boolean;
  missing_fields: string[];
  settings_confirmed: boolean;
  settings_hash: string;
  confirmed_settings_hash?: string;
  variant_count?: number;
  items?: JobItem[];
  selected_pages: number;
  sheets_per_copy: number;
  total_sheets: number;
  total_impressions: number;
  rate_per_sheet: number;
  subtotal: number;
  discount: number;
  gst_amount: number;
  estimated_cost: number;
  payment_status: 'unpaid' | 'paid' | 'waived';
  payment_method: string;
  status: JobStatus;
  printer_name: string;
  print_attempts: number;
  start_command_received: boolean;
  start_message_id: string | null;
  started_at: string | null;
  completed_at: string | null;
  error_message: string;
  approved_by: string;
  print_artifact_path: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: number;
  external_message_id: string | null;
  customer_phone: string;
  customer_name: string;
  direction: 'inbound' | 'outbound';
  message_type: string;
  body: string;
  attachment_name: string;
  related_job_id: number | null;
  source: string;
  created_at: string;
}

export interface AuditLog {
  id: number;
  job_id: number | null;
  job_code: string | null;
  actor: string;
  event_type: string;
  details: string;
  created_at: string;
}

export interface CustomerRecord {
  phone: string;
  display_name: string;
  total_orders: number;
  total_pages_printed: number;
  total_spent: number;
  last_seen_at: string;
  created_at: string;
}

export interface PrinterInfo {
  name: string;
  is_virtual: boolean;
  is_default_os: boolean;
  status: string;
  port: string;
  driver: string;
  supports_color: boolean;
  supports_duplex: boolean;
  paper_sizes: string[];
}

export interface DailyPoint {
  date: string;
  label: string;
  jobs: number;
  sheets: number;
  revenue: number;
}

export interface DashboardSummary {
  queue_paused: boolean;
  emergency_stop: boolean;
  emergency_stop_reason: string;
  whatsapp_mode: 'simulation' | 'local_bridge' | 'managed_hub' | 'cloud_api';
  default_printer: string;
  shop_name: string;
  metrics: {
    active_queue: number;
    waiting_for_start: number;
    printing_now: number;
    failed_jobs: number;
    completed_today: number;
    total_copies_today: number;
    total_sheets_today: number;
    revenue_today: number;
    pending_revenue_today: number;
    total_customers: number;
  };
  status_counts: Record<string, number>;
  daily_trend: DailyPoint[];
}

export interface PricingConfig {
  bw_single_a4: number;
  bw_double_a4: number;
  color_single_a4: number;
  color_double_a4: number;
  bw_single_a3: number;
  bw_double_a3: number;
  color_single_a3: number;
  color_double_a3: number;
  letter_multiplier: number;
  legal_multiplier: number;
  spiral_binding_fee: number;
  staple_fee: number;
  bulk_discount_threshold_sheets: number;
  bulk_discount_percent: number;
  odd_duplex_single_rate?: boolean;
  gst_enabled: boolean;
  gst_percent: number;
  currency: string;
  currency_symbol: string;
}

export interface ShopSettings {
  shop_name: string;
  shop_address: string;
  shop_phone: string;
  shop_gstin: string;
  whatsapp_mode: 'simulation' | 'local_bridge' | 'managed_hub' | 'cloud_api';
  bridge_connected?: boolean;
  bridge_last_seen_at?: string;
  hub_url: string;
  hub_shop_code: string;
  hub_api_key: string;
  hub_api_key_masked?: string;
  hub_whatsapp_number: string;
  hub_status?: string;
  hub_last_sync_at?: string;
  hub_last_error?: string;
  whatsapp_phone_number_id: string;
  whatsapp_access_token: string;
  whatsapp_access_token_masked?: string;
  whatsapp_verify_token: string;
  whatsapp_app_secret: string;
  whatsapp_app_secret_masked?: string;
  whatsapp_api_version: string;
  default_printer: string;
  queue_paused: boolean;
  emergency_stop: boolean;
  emergency_stop_reason: string;
  strict_instruction_confirmation: boolean;
  auto_default_paper_size: string;
  retention_hours: number;
  simulate_print_seconds: number;
  require_default_password_change?: boolean;
}

export interface HubClientStatus {
  whatsapp_mode: 'simulation' | 'local_bridge' | 'managed_hub' | 'cloud_api';
  hub_url: string;
  shop_code: string;
  shop_name: string;
  whatsapp_number: string;
  wa_qr_link: string;
  hub_status: string;
  hub_last_sync_at: string;
  hub_last_error: string;
  has_api_key: boolean;
}

export type TabKey = 'queue' | 'history' | 'printers' | 'pricing' | 'settings';
