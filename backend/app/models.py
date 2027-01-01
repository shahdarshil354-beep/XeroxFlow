"""Pydantic schemas for XeroxFlow REST API."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6)


class JobItemInput(BaseModel):
    label: str = ""
    copies: int = Field(default=1, ge=1, le=5000)
    color_mode: Optional[str] = "bw"
    duplex_mode: Optional[str] = "single"
    paper_size: str = "A4"
    page_range: str = "all"
    collate: bool = True
    binding: bool = False
    staple: bool = False
    printer_name: str = ""


class JobItemsReplaceRequest(BaseModel):
    items: List[JobItemInput] = Field(min_length=1, max_length=20)


class JobUpdateRequest(BaseModel):
    copies: Optional[int] = Field(default=None, ge=1, le=5000)
    color_mode: Optional[str] = None
    duplex_mode: Optional[str] = None
    paper_size: Optional[str] = None
    page_range: Optional[str] = None
    collate: Optional[bool] = None
    binding: Optional[bool] = None
    staple: Optional[bool] = None
    printer_name: Optional[str] = None
    payment_status: Optional[str] = None
    payment_method: Optional[str] = None
    confirm_settings: Optional[bool] = None


class PaymentUpdateRequest(BaseModel):
    payment_status: str  # unpaid | paid | waived
    payment_method: str = ""  # cash | upi | card


class SimulatorTextRequest(BaseModel):
    phone: str
    name: str = ""
    text: str
    external_message_id: Optional[str] = None


class EmergencyStopRequest(BaseModel):
    active: bool
    reason: str = ""


class QueuePauseRequest(BaseModel):
    paused: bool


class SettingsUpdateRequest(BaseModel):
    updates: Dict[str, Any]


class PricingUpdateRequest(BaseModel):
    pricing: Dict[str, Any]


class DefaultPrinterRequest(BaseModel):
    printer_name: str


class PrinterRoutingRequest(BaseModel):
    default_printer: Optional[str] = None
    default_bw_printer: Optional[str] = None
    default_color_printer: Optional[str] = None
    default_a3_printer: Optional[str] = None


class SimulateFailRequest(BaseModel):
    fail_next: bool
