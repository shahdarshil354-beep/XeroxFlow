"""Windows Print Spooler integration + Virtual Printer Simulator."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from .config import VIRTUAL_PRINT_DIR
from .pricing import expand_page_range

VIRTUAL_PRINTER_NAME = "Virtual Printer (XeroxFlow Simulator)"

try:
    import win32print  # type: ignore
    import win32api    # type: ignore
    HAS_WIN32 = True
except ImportError:
    win32print = None
    win32api = None
    HAS_WIN32 = False


@dataclass
class PrintResult:
    success: bool
    printer_name: str
    message: str
    artifact_path: str = ""
    spool_job_id: str = ""


def detect_printers() -> List[Dict[str, object]]:
    """Detect connected Windows printers (USB/network) and always include the Virtual Simulator."""
    printers: List[Dict[str, object]] = [
        {
            "name": VIRTUAL_PRINTER_NAME,
            "is_virtual": True,
            "is_default_os": False,
            "status": "Ready (Simulator)",
            "port": "VIRTUAL://XEROXFLOW",
            "driver": "XeroxFlow Virtual Ticket Printer v1.0",
            "supports_color": True,
            "supports_duplex": True,
            "paper_sizes": ["A4", "A3", "Letter", "Legal"],
        }
    ]

    if platform.system() != "Windows":
        return printers

    # Preferred: pywin32 (fast, reliable)
    if HAS_WIN32 and win32print is not None:
        try:
            default_os = win32print.GetDefaultPrinter()
        except Exception:
            default_os = ""
        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            for item in win32print.EnumPrinters(flags, None, 2):
                name = item.get("pPrinterName", "")
                if not name:
                    continue
                status_code = item.get("Status", 0)
                status_text = "Ready" if status_code == 0 else f"Spooler Status {status_code}"
                printers.append({
                    "name": name,
                    "is_virtual": False,
                    "is_default_os": name == default_os,
                    "status": status_text,
                    "port": item.get("pPortName", ""),
                    "driver": item.get("pDriverName", ""),
                    "supports_color": True,
                    "supports_duplex": True,
                    "paper_sizes": ["A4", "A3", "Letter", "Legal"],
                })
            return printers
        except Exception:
            pass

    # Fallback: PowerShell Get-Printer (no extra Python package needed)
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-Printer | Select-Object Name,DriverName,PortName,PrinterStatus,Default | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout.strip())
            if isinstance(data, dict):
                data = [data]
            for item in data:
                name = str(item.get("Name", "")).strip()
                if not name:
                    continue
                printers.append({
                    "name": name,
                    "is_virtual": False,
                    "is_default_os": bool(item.get("Default", False)),
                    "status": str(item.get("PrinterStatus", "Ready")),
                    "port": str(item.get("PortName", "")),
                    "driver": str(item.get("DriverName", "")),
                    "supports_color": True,
                    "supports_duplex": True,
                    "paper_sizes": ["A4", "A3", "Letter", "Legal"],
                })
    except Exception:
        # Running inside restricted sandbox or spooler unavailable
        pass

    return printers


def _find_sumatra_pdf() -> str | None:
    """Look for SumatraPDF CLI (widely used in India print shops for silent PDF printing)."""
    for candidate in (
        shutil.which("SumatraPDF.exe"),
        shutil.which("SumatraPDF"),
        r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
        r"C:\Program Files (x86)\SumatraPDF\SumatraPDF.exe",
    ):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def resolve_printer_for_item(item: dict, settings: dict) -> str:
    """Resolve best printer for a print item using role-based routing rules."""
    explicit = str(item.get("printer_name") or "").strip()
    if explicit:
        return explicit

    size = str(item.get("paper_size") or "A4").upper()
    color = str(item.get("color_mode") or "bw").lower()
    fallback = str(settings.get("default_printer") or VIRTUAL_PRINTER_NAME).strip() or VIRTUAL_PRINTER_NAME

    if size == "A3":
        a3_p = str(settings.get("default_a3_printer") or "").strip()
        if a3_p:
            return a3_p
    if color in {"color", "colour"}:
        col_p = str(settings.get("default_color_printer") or "").strip()
        if col_p:
            return col_p
    else:
        bw_p = str(settings.get("default_bw_printer") or "").strip()
        if bw_p:
            return bw_p
    return fallback


def print_job_document(
    file_path: Path,
    job: dict,
    printer_name: str,
    simulate_seconds: float = 1.0,
    simulate_fail: bool = False,
    item: dict | None = None,
) -> PrintResult:
    """Execute printing via Virtual Printer Simulator or Windows Print Spooler."""
    if not file_path.exists():
        return PrintResult(
            success=False,
            printer_name=printer_name,
            message=f"Source document missing on disk: {file_path.name}",
        )

    effective_spec = dict(job)
    if item:
        for k in ("copies", "color_mode", "duplex_mode", "paper_size", "page_range", "collate", "binding", "staple", "total_sheets", "item_code", "label"):
            if k in item and item[k] is not None:
                effective_spec[k] = item[k]
        effective_spec["item_subtotal_inr"] = item.get("subtotal")

    is_virtual = not printer_name or printer_name == VIRTUAL_PRINTER_NAME or "virtual" in printer_name.lower()

    if is_virtual:
        return _print_to_virtual_printer(file_path, effective_spec, printer_name or VIRTUAL_PRINTER_NAME, simulate_seconds, simulate_fail)

    if platform.system() != "Windows":
        return PrintResult(
            success=False,
            printer_name=printer_name,
            message="Physical Windows spooler printing is only available on Windows hosts. Switch to Virtual Printer.",
        )

    return _print_to_windows_printer(file_path, effective_spec, printer_name)


def _print_to_virtual_printer(
    file_path: Path,
    job: dict,
    printer_name: str,
    simulate_seconds: float,
    simulate_fail: bool,
) -> PrintResult:
    if simulate_seconds > 0:
        time.sleep(min(simulate_seconds, 5.0))

    if simulate_fail:
        return PrintResult(
            success=False,
            printer_name=printer_name,
            message="Simulated printer error: Paper jam in Tray 1. Check tray and click Retry.",
        )

    VIRTUAL_PRINT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
    job_code = job["job_code"]
    item_code = str(job.get("item_code") or "")
    ticket_prefix = item_code if item_code else job_code
    pages_list = expand_page_range(int(job.get("page_count", 1)), job.get("page_range"))
    ticket_path = VIRTUAL_PRINT_DIR / f"{ticket_prefix}_{stamp}.json"

    ticket = {
        "job_code": job_code,
        "item_code": item_code or f"{job_code}-A",
        "item_label": str(job.get("label") or "Main Set"),
        "printed_at": datetime.now().isoformat(),
        "printer": printer_name,
        "mode": "virtual_simulator",
        "customer_phone": job.get("customer_phone"),
        "customer_name": job.get("customer_name"),
        "original_filename": job.get("original_filename"),
        "source_file": str(file_path),
        "copies": job.get("copies"),
        "color_mode": job.get("color_mode"),
        "duplex_mode": job.get("duplex_mode"),
        "paper_size": job.get("paper_size"),
        "page_range": job.get("page_range"),
        "pages_sent": pages_list,
        "collate": bool(job.get("collate", True)),
        "binding": bool(job.get("binding", False)),
        "staple": bool(job.get("staple", False)),
        "total_sheets": job.get("total_sheets"),
        "estimated_cost_inr": job.get("item_subtotal_inr") if job.get("item_subtotal_inr") is not None else job.get("estimated_cost"),
        "start_command_verified": bool(job.get("start_command_received")),
        "approved_by": job.get("approved_by") or "customer_START",
    }
    ticket_path.write_text(json.dumps(ticket, indent=2), encoding="utf-8")

    return PrintResult(
        success=True,
        printer_name=printer_name,
        message=f"Virtual spool complete ({ticket['item_code']}): {job['copies']}x {job.get('color_mode')} ticket written to {ticket_path.name}",
        artifact_path=str(ticket_path),
        spool_job_id=f"V-{stamp}",
    )


def _print_to_windows_printer(file_path: Path, job: dict, printer_name: str) -> PrintResult:
    """Send document to Windows Print Spooler using SumatraPDF CLI (preferred) or win32api fallback."""
    copies = max(1, int(job.get("copies") or 1))
    duplex = (job.get("duplex_mode") or "single").lower()
    color = (job.get("color_mode") or "bw").lower()
    paper_size = (job.get("paper_size") or "A4").upper()
    page_range = (job.get("page_range") or "").strip()

    # Best option for PDFs on Windows: SumatraPDF supports copies, duplex, monochrome/color, paper size, page range silently!
    if file_path.suffix.lower() == ".pdf":
        sumatra = _find_sumatra_pdf()
        if sumatra:
            settings_parts = [f"{copies}x"]
            settings_parts.append("duplex" if duplex == "double" else "simplex")
            settings_parts.append("color" if color == "color" else "monochrome")
            if paper_size in {"A4", "A3", "LETTER", "LEGAL"}:
                settings_parts.append(f"paper={paper_size}")
            if page_range and page_range.lower() != "all":
                settings_parts.append(page_range.replace(" ", ""))
            cmd = [
                sumatra,
                "-print-to", printer_name,
                "-print-settings", ",".join(settings_parts),
                "-silent",
                str(file_path),
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
                if proc.returncode == 0:
                    return PrintResult(
                        success=True,
                        printer_name=printer_name,
                        message=f"Sent to Windows printer '{printer_name}' via SumatraPDF ({','.join(settings_parts)}).",
                        spool_job_id=f"SUMATRA-{job['job_code']}",
                    )
                return PrintResult(
                    success=False,
                    printer_name=printer_name,
                    message=f"SumatraPDF print failed (code {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}",
                )
            except Exception as exc:
                return PrintResult(success=False, printer_name=printer_name, message=f"SumatraPDF error: {exc}")

    # Fallback: pywin32 ShellExecute 'printto' (uses Windows default PDF/image handler)
    if HAS_WIN32 and win32api is not None and win32print is not None:
        try:
            # Verify printer exists
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            names = {p.get("pPrinterName") for p in win32print.EnumPrinters(flags, None, 2)}
            if printer_name not in names:
                return PrintResult(
                    success=False,
                    printer_name=printer_name,
                    message=f"Printer '{printer_name}' is not installed or offline.",
                )
            for _ in range(copies):
                win32api.ShellExecute(0, "printto", str(file_path), f'"{printer_name}"', ".", 0)
                time.sleep(0.35)
            return PrintResult(
                success=True,
                printer_name=printer_name,
                message=f"Queued {copies} copy/copies to '{printer_name}' via Windows Print Spooler. (Install SumatraPDF for automated duplex/color flags.)",
                spool_job_id=f"WIN32-{job['job_code']}",
            )
        except Exception as exc:
            return PrintResult(success=False, printer_name=printer_name, message=f"Windows spooler error: {exc}")

    return PrintResult(
        success=False,
        printer_name=printer_name,
        message=(
            "Neither SumatraPDF nor pywin32 is available for physical printing. "
            "Install SumatraPDF (recommended) or pywin32, or use Virtual Printer Simulator."
        ),
    )
