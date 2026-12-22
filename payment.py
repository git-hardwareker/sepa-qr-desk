#!/usr/bin/env python3
"""Offline EPC069-12 v3.1 payment QR generator. Python 3.10+."""
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re
import sys
import unicodedata

try:
    import qrcode
    import qrcode.image.svg
    from stdnum import iban as iban_check
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
    from PySide6.QtWidgets import (
        QApplication, QComboBox, QFileDialog, QFormLayout, QGroupBox,
        QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
        QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
    )
except ImportError as exc:
    raise SystemExit(f"Missing dependency: {exc.name}\nInstall with: python3 -m pip install -r requirements.txt") from exc

EEA = set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IS IE IT LV LI LT LU MT NL NO PL PT RO SK SI ES SE".split())
SOURCE = "https://www.europeanpaymentscouncil.eu/document-library/guidance-documents/quick-response-code-guidelines-enable-data-capture-initiation"


def clean(value, label, limit):
    if any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError(f"{label}: control characters and line breaks are not allowed.")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{label}: maximum {limit} characters.")
    return value


@dataclass
class Payment:
    name: str = ""
    iban: str = ""
    amount: str = ""
    bic: str = ""
    purpose: str = ""
    reference: str = ""
    remittance: str = ""
    information: str = ""
    version: str = "002"

    def payload(self):
        if self.version not in ("001", "002"):
            raise ValueError("Unsupported payload version.")
        name = clean(self.name, "Beneficiary", 70)
        if not name:
            raise ValueError("Enter the beneficiary name.")
        iban = re.sub(r"\s+", "", self.iban).upper()
        if not iban_check.is_valid(iban):
            raise ValueError("IBAN: invalid country, length, format or checksum.")
        bic = re.sub(r"\s+", "", self.bic).upper()
        if bic and not re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", bic):
            raise ValueError("BIC: expected 8 or 11 characters in BIC format.")
        if not bic and (self.version == "001" or iban[:2] not in EEA):
            raise ValueError("Enter the BIC for version 001 or a beneficiary outside the EEA.")
        amount = self.amount.strip()
        if amount:
            if not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,2})?", amount):
                raise ValueError("Amount: use e.g. 49.90 or 49,90, without thousands separators.")
            number = Decimal(amount.replace(",", "."))
            if not Decimal("0.01") <= number <= Decimal("999999999.99"):
                raise ValueError("Amount must be between EUR 0.01 and EUR 999999999.99.")
            amount = f"EUR{number:.2f}"
        purpose = clean(self.purpose, "Purpose code", 4).upper()
        if purpose and not re.fullmatch(r"[A-Z]{4}", purpose):
            raise ValueError("Purpose code: use a four-letter ISO 20022 code or leave blank.")
        reference = clean(self.reference, "Structured reference", 35)
        remittance = clean(self.remittance, "Remittance text", 140)
        if reference and remittance:
            raise ValueError("Use either a structured reference or remittance text, not both.")
        if reference.upper().startswith("RF"):
            reference = re.sub(r"\s+", "", reference).upper()
            if not re.fullmatch(r"RF[0-9]{2}[A-Z0-9]{1,21}", reference):
                raise ValueError("RF reference: invalid ISO 11649 format.")
            rearranged = reference[4:] + reference[:4]
            digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in rearranged)
            if int(digits) % 97 != 1:
                raise ValueError("RF reference: invalid checksum.")
        info = clean(self.information, "Additional information", 70)
        fields = ["BCD", self.version, "1", "SCT", bic, name, iban,
                  amount, purpose, reference, remittance, info]
        while fields and not fields[-1]:
            fields.pop()
        payload = "\n".join(fields)
        size = len(payload.encode("utf-8"))
        if size > 331:
            raise ValueError(f"Payload is {size} bytes; EPC allows 331. Shorten optional text.")
        return payload


def make_qr(payload):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=10, border=4)
    # One byte-mode segment preserves the exact UTF-8 bytes; no ECI prefix.
    qr.add_data(qrcode.util.QRData(payload.encode("utf-8"), mode=qrcode.util.MODE_8BIT_BYTE), optimize=0)
    qr.make(fit=True)
    if qr.version > 13:
        raise ValueError("QR version exceeds the EPC limit of 13.")
    return qr


def qr_image(qr, scale=10):
    matrix = qr.get_matrix()
    image = QImage(len(matrix) * scale, len(matrix) * scale, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("black"))
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                painter.drawRect(x * scale, y * scale, scale, scale)
    painter.end()
    return image

