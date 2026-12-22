#!/usr/bin/env python3
"""Sepa-QR-Desk 2.3 — narrow, scrollable Qt restaurant payment display."""
import argparse
import json
import os
import tempfile
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer, QSize, QStandardPaths, QUrl, Signal, QByteArray
from PySide6.QtGui import QPainter, QColor
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QTabWidget, QScrollArea, QLabel, QLineEdit, QComboBox, QPushButton,
    QCheckBox, QPlainTextEdit, QListWidget, QListWidgetItem, QMessageBox,
    QFileDialog, QCompleter, QSizePolicy, QFrame,
)
import qrcode.image.svg
from stdnum import iban as iban_check
from payment import Payment, make_qr, qr_image
from storage import Store, compact, formatted_iban, DEFAULTS
from i18n import tr, validation_error, LANGUAGES

VERSION = '2.3.0'
BIC_PATTERN = re.compile(r'[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?')


def valid_service_url(template):
    if template.count('{iban}') != 1:
        return False
    try:
        parsed = urlsplit(template.replace('{iban}', 'DE89370400440532013000'))
        return (parsed.scheme == 'https' and bool(parsed.hostname) and
                not parsed.username and not parsed.password and not parsed.fragment and
                '{' not in template.replace('{iban}', '') and '}' not in template.replace('{iban}', ''))
    except ValueError:
        return False


def parse_bic_response(data, iban):
    """Only accept a valid response for the requested IBAN and a syntactic BIC."""
    obj = json.loads(data)
    if not isinstance(obj, dict) or obj.get('valid') is not True or compact(str(obj.get('iban', ''))) != compact(iban):
        return None
    bank = obj.get('bankData')
    if not isinstance(bank, dict):
        return None
    bic = compact(str(bank.get('bic', '')))
    if not BIC_PATTERN.fullmatch(bic):
        return None
    return bic, str(bank.get('name', ''))[:200]


class IbanLineEdit(QLineEdit):
    def keyPressEvent(self, event):
        pos = self.cursorPosition()
        text = self.text()
        if not self.hasSelectedText() and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if event.key() == Qt.Key.Key_Backspace and pos > 1 and text[pos-1] == ' ':
                self.setSelection(pos-2, 2)
            elif event.key() == Qt.Key.Key_Delete and pos < len(text)-1 and text[pos] == ' ':
                self.setSelection(pos, 2)
        super().keyPressEvent(event)


class IbanEdit(QWidget):
    changed = Signal()
    edited = Signal()

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = IbanLineEdit()
        self.edit.setMaxLength(60)
        self.edit.setPlaceholderText('DE89 3704 0044 0532 0130 00')
        self.mark = QLabel('—')
        self.mark.setFixedWidth(26)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.mark)
        self.edit.textChanged.connect(self.format)
        self.edit.textEdited.connect(lambda _text: self.edited.emit())

    def format(self, _text=None):
        raw = self.edit.text()
        pos = self.edit.cursorPosition()
        # Count significant characters before the cursor, then restore its position.
        count = len(compact(raw[:pos]))
        canonical = compact(raw)
        value = formatted_iban(canonical)
        if raw != value:
            self.edit.blockSignals(True)
            self.edit.setText(value)
            cursor = 0 if count == 0 else min(len(value), count + (count - 1) // 4)
            self.edit.setCursorPosition(cursor)
            self.edit.blockSignals(False)
        valid = iban_check.is_valid(canonical)
        self.mark.setText('✓' if valid else ('…' if canonical else '—'))
        self.mark.setStyleSheet('color:#31c18a;font-size:23px;font-weight:bold;' if valid else 'color:#e2b65c;font-size:20px;')
        self.changed.emit()

    def text(self):
        return compact(self.edit.text())

    def setText(self, text):
        self.edit.setText(text)


class QrCanvas(QWidget):
    def __init__(self, translate):
        super().__init__()
        self.t = translate
        self.qr = None
        self.setMinimumHeight(285)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(310)
        self.setAccessibleName('Payment QR')

    def sizeHint(self):
        return QSize(310, 310)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('white'))
        if self.qr is None:
            painter.setPen(QColor('#17212b'))
            painter.drawText(self.rect().adjusted(12,12,-12,-12), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             self.t('Enter payment details'))
            return
        matrix = self.qr.get_matrix()
        scale = max(1, min(self.width(), self.height()) // len(matrix))
        size = len(matrix) * scale
        x0, y0 = (self.width()-size)//2, (self.height()-size)//2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('black'))
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.drawRect(x0+x*scale, y0+y*scale, scale, scale)


class PaymentDisplay(QWidget):
    def __init__(self, window, simple=False):
        super().__init__()
        self.window = window
        self.simple = simple
        self.payload = ''
        self.qr = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = QrCanvas(window.t)
        layout.addWidget(self.canvas)
        self.summary = window.label('')
        self.summary.setStyleSheet('font-size:15px;')
        layout.addWidget(self.summary)
        self.status = window.label('')
        layout.addWidget(self.status)
        self.buttons = []
        grid = QGridLayout()
        exports = [] if simple else [('Save PNG','png'), ('Save SVG','svg'), ('Save text','txt'), ('Copy text','copy')]
        for index, (text, kind) in enumerate(exports):
            button = window.button(text, lambda _checked=False, k=kind: self.export(k))
            self.buttons.append(button)
            grid.addWidget(button, index//2, index%2)
        layout.addLayout(grid)
        self.raw = None
        if not simple:
            self.raw = QPlainTextEdit()
            self.raw.setReadOnly(True)
            self.raw.setFixedHeight(155)
            self.raw.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            layout.addWidget(window.label('QR data', key=True))
            layout.addWidget(self.raw)

    def render(self, payment=None):
        self.payload, self.qr = '', None
        try:
            if payment is None:
                raise ValueError('Select a beneficiary from the address book.')
            payload = payment.payload()
            qr = make_qr(payload)
        except ValueError as exc:
            message = str(exc)
            self.status.setText(self.window.t('Incomplete / invalid') + ': ' + validation_error(message, self.window.language))
            if message == 'Select a beneficiary from the address book.':
                self.status.setText(self.window.t(message))
            self.status.setStyleSheet('color:#e2b65c;')
            self.summary.clear()
            if self.raw:
                self.raw.clear()
            self.canvas.qr = None
            self.canvas.update()
            for b in self.buttons:
                b.setEnabled(False)
            return
        self.payload, self.qr = payload, qr
        self.canvas.qr = qr
        self.canvas.update()
        amount = next((v for v in payload.split('\n') if v.startswith('EUR')), '')
        self.summary.setText('\n'.join(filter(None, [payment.name, formatted_iban(payment.iban),
                            compact(payment.bic), amount, payment.remittance or payment.reference,
                            payment.information])))
        technical = '' if self.simple else f"{self.window.t('Passed')} · {len(payload.encode('utf-8'))}/331 bytes · QR {qr.version}\n"
        self.status.setText(technical + self.window.t('No payment has been confirmed.'))
        self.status.setStyleSheet('color:#a7b5bf;' if self.simple else 'color:#31c18a;')
        if self.raw:
            self.raw.setPlainText(payload)
        for b in self.buttons:
            b.setEnabled(True)

    def export(self, kind):
        self.window.refresh()
        if not self.qr:
            return
        if kind == 'copy':
            QApplication.clipboard().setText(self.payload)
            return
        path, _ = QFileDialog.getSaveFileName(self, self.window.t('Export payment QR'), 'sepa-payment.'+kind,
                                             f'{kind.upper()} (*.{kind})')
        if not path:
            return
        if not path.lower().endswith('.'+kind):
            path += '.'+kind
        try:
            if kind == 'png':
                if not qr_image(self.qr).save(path, 'PNG'):
                    raise OSError('PNG')
            elif kind == 'svg':
                self.qr.make_image(image_factory=qrcode.image.svg.SvgPathFillImage).save(path)
            else:
                Path(path).write_bytes(self.payload.encode('utf-8'))
        except (OSError, ValueError):
            self.window.error('Could not write file.')


class Window(QMainWindow):
    def __init__(self, db_path=None, config_path=None):
        super().__init__()
        self.config_path = Path(config_path) if config_path else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)) / 'storage.json'
        self.local_config = (json.loads(self.config_path.read_text(encoding='utf-8'))
                             if self.config_path.exists() else {})
        if not isinstance(self.local_config, dict):
            raise ValueError('Invalid local configuration.')
        self.remember_geometry = self.local_config.get('remember_window', True) is True
        if db_path is None and self.local_config.get('database'):
            db_path = Path(self.local_config['database']).expanduser()
            if not db_path.is_file():
                raise FileNotFoundError(f'Configured database is unavailable: {db_path}')
        if db_path is None:
            folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
            db_path = folder / 'recipients.sqlite3'
        db_path = Path(db_path).expanduser().resolve()
        self.store = Store(db_path, existing=db_path.exists())
        self.remittance_dirty = {}
        self.simple_loaded_id = None
        self.language = self.store.setting('language')
        if self.language not in ('en', 'de', 'vi'):
            self.language = 'en'
        self.net = QNetworkAccessManager(self)
        self.pending = set()
        self.lookup_timers = []
        self.generation = 0
        self.cache = {}
        self.detail_id = None
        self.book_id = None
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(120)
        self.refresh_timer.timeout.connect(self.refresh)
        self.setWindowTitle(f'Sepa-QR-Desk {VERSION} · hardwareker.de')
        self.resize(460, 880)
        self.setMinimumSize(340, 500)
        self.build()
        geometry = self.local_config.get('window_geometry')
        if self.remember_geometry and isinstance(geometry, str):
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode('ascii', errors='ignore')))

    def write_local_config(self, updates):
        config = self.local_config | updates
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.config_path.parent,
                                             delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(config, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.config_path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        self.local_config = config

    def t(self, text):
        return tr(text, self.language)

    def label(self, text, key=False):
        label = QLabel(self.t(text) if key else text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        return label

    def button(self, text, callback):
        button = QPushButton(self.t(text))
        button.clicked.connect(callback)
        button.setMinimumHeight(38)
        return button

    def field(self, layout, text, widget):
        layout.addWidget(self.label(text, key=True))
        layout.addWidget(widget)
        return widget

    def edit(self, max_length=140):
        edit = QLineEdit()
        edit.setMaxLength(max_length)
        edit.setMinimumHeight(38)
        return edit

    def page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 14, 12, 18)
        layout.setSpacing(9)
        scroll.setWidget(content)
        self.tabs.addTab(scroll, self.t(title))
        return layout

    def build(self, state=None):
        self.generation += 1
        self.simple_loaded_id = None
        self.remittance_dirty.clear()
        for timer in self.lookup_timers:
            timer.stop()
            timer.deleteLater()
        self.lookup_timers = []
        self.detail_id, self.book_id = None, None
        old = self.takeCentralWidget()
        if old:
            old.deleteLater()
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(5, 6, 5, 5)
        title = self.label('Sepa-QR-Desk · hardwareker.de')
        title.setObjectName('heading')
        outer.addWidget(title)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        outer.addWidget(self.tabs)
        self.setCentralWidget(central)
        self.build_simple()
        self.build_details()
        self.build_book()
        self.build_settings()
        self.reload_recipients()
        default = self.store.default()
        if default:
            self.select_simple(default['id'])
            self.load_detail(default)
        self.simple_remittance.setText(self.remittance_for(default))
        self.inputs['remittance'].setText(self.remittance_for(default))
        if state:
            self.restore_state(state)
        self.refresh()

    def build_simple(self):
        layout = self.page('Simple')
        self.simple_display = PaymentDisplay(self, simple=True)
        # QR and human-readable payment details are at the top for customers.
        layout.addWidget(self.simple_display.canvas)
        layout.addWidget(self.simple_display.summary)
        self.simple_combo = QComboBox()
        self.simple_combo.setEditable(True)
        self.simple_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.simple_combo.setMinimumHeight(40)
        self.simple_combo.activated.connect(lambda _index: self.simple_changed())
        self.simple_combo.editTextChanged.connect(lambda _text: self.simple_changed())
        self.field(layout, 'Beneficiary', self.simple_combo)
        self.simple_amount = self.field(layout, 'Amount (EUR)', self.edit(30))
        self.simple_amount.setPlaceholderText('49,90')
        self.simple_remittance = self.field(layout, 'Remittance text', self.edit())
        for widget in (self.simple_amount, self.simple_remittance):
            widget.textEdited.connect(lambda _text: self.mark_remittance('simple'))
            widget.editingFinished.connect(self.refresh)
        for edit in (self.simple_amount, self.simple_remittance):
            edit.textChanged.connect(lambda _text: self.refresh_timer.start())
        layout.addWidget(self.button('New payment', self.new_payment))
        layout.addWidget(self.simple_display)
        layout.addWidget(self.label('For an instant transfer, choose that option in your banking app. Verify receipt in the restaurant account.', key=True))
        layout.addStretch()

    def build_details(self):
        layout = self.page('Details')
        self.inputs = {}
        for key, text, length in [('name','Beneficiary *',70), ('iban','IBAN *',60),
                                  ('bic','BIC',20), ('amount','Amount (EUR)',30),
                                  ('remittance','Remittance text',140), ('reference','Structured reference',35),
                                  ('purpose','Purpose code',4), ('information','Additional information',70)]:
            edit = IbanEdit() if key == 'iban' else self.edit(length)
            self.inputs[key] = edit
            self.field(layout, text, edit)
            if key == 'iban':
                edit.changed.connect(lambda: self.refresh_timer.start())
            else:
                edit.textChanged.connect(lambda _text: self.refresh_timer.start())
        for key in ('remittance', 'amount'):
            self.inputs[key].textEdited.connect(lambda _text: self.mark_remittance('detail'))
            self.inputs[key].editingFinished.connect(self.refresh)
        self.inputs['name'].textEdited.connect(lambda _text: setattr(self, 'detail_id', None))
        self.detail_bank = self.label('')
        layout.addWidget(self.detail_bank)
        self.detail_lookup_status = self.label('')
        layout.addWidget(self.detail_lookup_status)
        layout.addWidget(self.button('BIC lookup', lambda: self.lookup('detail', force=True)))
        layout.addWidget(self.button('Save beneficiary', self.save_detail))
        self.version = QComboBox()
        self.version.addItems(['002', '001'])
        self.version.currentIndexChanged.connect(lambda _index: self.refresh_timer.start())
        self.field(layout, 'Payload version', self.version)
        layout.addWidget(self.label('Encoding: 1 · UTF-8', key=True))
        self.detail_display = PaymentDisplay(self)
        layout.addWidget(self.detail_display)
        layout.addWidget(self.label('Name and IBAN are required. Amount is optional. Use remittance text OR a structured reference.', key=True))
        layout.addWidget(self.label('Checks validate syntax, not account ownership. BIC may be required outside the EEA.', key=True))
        layout.addWidget(self.label('SEPA / EUR only. The QR does not enforce instant execution or confirm payment.', key=True))
        layout.addWidget(self.button('Clear payment', self.clear_details))
        layout.addStretch()
        self.setup_lookup_timer('detail', self.inputs['iban'])

    def build_book(self):
        layout = self.page('Address book')
        self.book_search = self.edit()
        self.book_search.setPlaceholderText(self.t('Type to search'))
        self.book_search.textChanged.connect(self.filter_book)
        layout.addWidget(self.book_search)
        self.book_list = QListWidget()
        self.book_list.setFixedHeight(190)
        self.book_list.setWordWrap(True)
        self.book_list.currentItemChanged.connect(self.book_selected)
        layout.addWidget(self.book_list)
        layout.addWidget(self.button('New beneficiary', self.new_book))
        self.book = {}
        for key, label, limit in [('name','Beneficiary *',70), ('iban','IBAN *',60), ('bic','BIC',20), ('bank','Bank',200), ('remittance','Remittance text',140)]:
            widget = IbanEdit() if key == 'iban' else self.edit(limit)
            self.book[key] = widget
            self.field(layout, label, widget)
        self.favorite = QComboBox()
        self.favorite.addItem(self.t('None'), None)
        for n in range(10):
            self.favorite.addItem(f'{n:02d}', n)
        self.field(layout, 'Favorite', self.favorite)
        layout.addWidget(self.label('00 is the startup default. Without 00, no beneficiary is preselected.', key=True))
        self.book_lookup_status = self.label('')
        layout.addWidget(self.book_lookup_status)
        layout.addWidget(self.button('BIC lookup', lambda: self.lookup('book', force=True)))
        layout.addWidget(self.button('Save', self.save_book))
        layout.addWidget(self.button('Delete', self.delete_book))
        layout.addStretch()
        self.setup_lookup_timer('book', self.book['iban'])

    def setting_heading(self, layout, text, first=False):
        if not first:
            layout.addSpacing(9)
            line = QFrame()
            line.setObjectName('settingSeparator')
            line.setFrameShape(QFrame.Shape.HLine)
            line.setFixedHeight(1)
            layout.addWidget(line)
            layout.addSpacing(6)
        heading = self.label(self.t(text).rstrip(':') + ':')
        heading.setObjectName('settingHeading')
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        layout.addWidget(heading)

    def build_settings(self):
        layout = self.page('Settings')
        self.setting_heading(layout, 'Language', first=True)
        self.language_combo = QComboBox()
        for name, code in LANGUAGES:
            self.language_combo.addItem(name, code)
        self.language_combo.setCurrentIndex(self.language_combo.findData(self.language))
        layout.addWidget(self.language_combo)

        self.setting_heading(layout, 'Default remittance text')
        self.default_text = self.edit()
        self.default_text.setText(self.store.setting('default_text'))
        layout.addWidget(self.default_text)

        self.setting_heading(layout, 'Update address book remittance for each payment')
        self.update_remittance = QCheckBox(self.t('Enabled'))
        self.update_remittance.setChecked(bool(self.store.setting('update_remittance')))
        layout.addWidget(self.update_remittance)

        self.setting_heading(layout, 'Database and settings file')
        self.db_path_edit = self.edit(4096)
        self.db_path_edit.setText(str(self.store.path))
        layout.addWidget(self.db_path_edit)
        layout.addWidget(self.button('Use existing database', self.choose_existing_database))
        layout.addWidget(self.button('Copy current database to a new file', self.choose_database))
        layout.addWidget(self.label('Existing files load their own recipients and settings. New files receive a copy of the current data. Apply a typed path with Save settings.', key=True))
        self.setting_heading(layout, 'Local configuration file')
        location = self.label(str(self.config_path))
        location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(location)
        layout.addWidget(self.label('Stores the database path and window preferences on this computer.', key=True))

        self.setting_heading(layout, 'Window size and position')
        self.remember_window = QCheckBox(self.t('Remember on exit'))
        self.remember_window.setChecked(self.remember_geometry)
        layout.addWidget(self.remember_window)

        self.setting_heading(layout, 'BIC service URL')
        self.bic_url = self.edit(2048)
        self.bic_url.setText(self.store.setting('bic_url'))
        layout.addWidget(self.bic_url)
        layout.addWidget(self.label('Use {iban} as a placeholder. HTTPS and OpenIBAN-compatible JSON required.', key=True))

        self.setting_heading(layout, 'Allow online BIC lookup')
        self.online = QCheckBox(self.t('Enabled'))
        self.online.setChecked(self.store.setting('online_bic'))
        layout.addWidget(self.online)
        layout.addWidget(self.label('When enabled, a valid IBAN is sent to the configured service after typing pauses. A BIC is not guaranteed.', key=True))
        layout.addSpacing(14)
        layout.addWidget(self.button('Save settings', self.save_settings))
        self.settings_status = self.label('')
        layout.addWidget(self.settings_status)
        layout.addWidget(self.label('Changes apply immediately after saving.', key=True))
        layout.addWidget(self.label('SQLite file contains beneficiaries and settings, not payment history.', key=True))
        layout.addStretch()

    def recipient_label(self, row):
        prefix = f"{row['favorite']:02d} · " if row['favorite'] is not None else ''
        return f"{prefix}{row['name']} · …{row['iban'][-8:]}"

    def simple_recipient(self):
        text = self.simple_combo.currentText()
        # An edited search string is never treated as the old selected account.
        for n in range(self.simple_combo.count()):
            if self.simple_combo.itemText(n) == text:
                recipient_id = self.simple_combo.itemData(n)
                return self.store.get(recipient_id) if recipient_id is not None else None
        return None

    def select_simple(self, recipient_id):
        index = self.simple_combo.findData(recipient_id)
        self.simple_combo.setCurrentIndex(index if index >= 0 else 0)
        self.simple_changed()

    def remittance_for(self, row):
        return row['remittance'] if row and row['remittance'].strip() else self.store.setting('default_text')

    def simple_changed(self):
        row = self.simple_recipient()
        recipient_id = row['id'] if row else None
        if recipient_id != self.simple_loaded_id:
            self.simple_loaded_id = recipient_id
            self.remittance_dirty.pop('simple', None)
            self.simple_remittance.setText(self.remittance_for(row))
        self.refresh_timer.start()

    def mark_remittance(self, context):
        if context == 'simple':
            row = self.simple_recipient()
        else:
            row = self.store.by_iban(self.inputs['iban'].text())
        if row:
            self.remittance_dirty[context] = row['id']

    def persist_remittance(self, context, payment, row):
        if not self.store.setting('update_remittance') or context not in self.remittance_dirty:
            return
        if not row or self.remittance_dirty[context] != row['id']:
            return
        try:
            payment.payload()
            self.store.update_remittance(row['id'], payment.remittance)
        except (ValueError, sqlite3.Error) as exc:
            if isinstance(exc, sqlite3.Error):
                self.remittance_dirty.pop(context, None)
                self.error('Could not write file.')
            return
        self.remittance_dirty.pop(context, None)
        if self.book_id == row['id']:
            self.book['remittance'].setText(payment.remittance)

    def reload_recipients(self):
        current = self.simple_recipient() if self.simple_combo.count() else None
        current_id = current['id'] if current else None
        rows = self.store.recipients()
        self.simple_combo.blockSignals(True)
        self.simple_combo.clear()
        self.simple_combo.addItem(self.t('Choose a beneficiary'), None)
        for row in rows:
            self.simple_combo.addItem(self.recipient_label(row), row['id'])
        self.select_simple(current_id)
        self.simple_combo.blockSignals(False)
        comp = self.simple_combo.completer()
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.name_map = {self.recipient_label(r): r for r in rows}
        completer = QCompleter(list(self.name_map), self)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.activated[str].connect(self.complete_name)
        old = self.inputs['name'].completer()
        self.inputs['name'].setCompleter(completer)
        if old:
            old.deleteLater()
        self.book_list.blockSignals(True)
        self.book_list.clear()
        for row in rows:
            item = QListWidgetItem(self.recipient_label(row)+'\n'+formatted_iban(row['iban']))
            item.setData(Qt.ItemDataRole.UserRole, row['id'])
            self.book_list.addItem(item)
            if row['id'] == self.book_id:
                self.book_list.setCurrentItem(item)
        self.book_list.blockSignals(False)
        self.filter_book()
        self.refresh_timer.start()

    def complete_name(self, label):
        row = self.name_map.get(label)
        if row:
            self.load_detail(self.store.get(row['id']))

    def load_detail(self, row):
        self.detail_id = row['id']
        self.remittance_dirty.pop('detail', None)
        self.inputs['remittance'].setText(self.remittance_for(row))
        self.inputs['name'].setText(row['name'])
        self.inputs['iban'].setText(row['iban'])
        self.inputs['bic'].setText(row['bic'])
        self.detail_bank.setText(row['bank'])
        self.detail_lookup_status.clear()
        self.refresh()

    def filter_book(self, _text=None):
        query = self.book_search.text().casefold()
        compact_query = compact(query)
        for n in range(self.book_list.count()):
            item = self.book_list.item(n)
            item.setHidden(query not in item.text().casefold() and compact_query not in compact(item.text()))

    def book_selected(self, current, previous=None):
        if not current:
            return
        row = self.store.get(current.data(Qt.ItemDataRole.UserRole))
        if row:
            self.book_id = row['id']
            for key, widget in self.book.items():
                widget.setText(row[key])
            self.favorite.setCurrentIndex(self.favorite.findData(row['favorite']))
            self.book_lookup_status.clear()

    def new_book(self):
        self.book_id = None
        self.book_list.setCurrentRow(-1)
        for widget in self.book.values():
            widget.setText('')
        self.favorite.setCurrentIndex(0)
        self.book_lookup_status.clear()

    def save_book(self):
        try:
            recipient_id = self.store.save(**{k: w.text() for k,w in self.book.items()},
                                           favorite=self.favorite.currentData(), recipient_id=self.book_id)
        except (ValueError, sqlite3.IntegrityError) as exc:
            self.storage_error(exc)
            return
        self.book_id = recipient_id
        self.reload_recipients()
        self.book_lookup_status.setText(self.t('Saved'))
        self.book_lookup_status.setStyleSheet('color:#31c18a;')

    def save_detail(self):
        existing = self.store.by_iban(self.inputs['iban'].text())
        try:
            recipient_id = self.store.save(self.inputs['name'].text(), self.inputs['iban'].text(),
                                           self.inputs['bic'].text(), self.detail_bank.text(),
                                           favorite=existing['favorite'] if existing else None,
                                           remittance=self.inputs['remittance'].text())
        except (ValueError, sqlite3.IntegrityError) as exc:
            self.storage_error(exc)
            return
        self.detail_id = recipient_id
        self.reload_recipients()
        self.detail_lookup_status.setText(self.t('Saved'))
        self.detail_lookup_status.setStyleSheet('color:#31c18a;')

    def storage_error(self, exc):
        self.error('Favorite already assigned or IBAN already belongs to another entry.' if isinstance(exc, sqlite3.IntegrityError) else str(exc))

    def delete_book(self):
        if self.book_id is None:
            return
        answer = QMessageBox.question(self, self.t('Delete beneficiary?'), self.t('Delete this address book entry?'),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            deleted_id = self.book_id
            self.store.delete(deleted_id)
            if self.detail_id == deleted_id:
                self.clear_details()
            self.new_book()
            self.reload_recipients()
            self.refresh()

    def refresh(self):
        row = self.simple_recipient()
        simple = Payment(name=row['name'], iban=row['iban'], bic=row['bic'], amount=self.simple_amount.text(),
                         remittance=self.simple_remittance.text()) if row else None
        self.simple_display.render(simple)
        detail = Payment(**{k:w.text() for k,w in self.inputs.items()}, version=self.version.currentText())
        self.detail_display.render(detail)
        if simple:
            self.persist_remittance('simple', simple, row)
        self.persist_remittance('detail', detail, self.store.by_iban(detail.iban))

    def new_payment(self):
        self.refresh()
        self.simple_amount.clear()
        self.select_simple((self.store.default() or {}).get('id'))
        self.remittance_dirty.pop('simple', None)
        self.simple_remittance.setText(self.remittance_for(self.simple_recipient()))
        self.refresh()

    def clear_details(self):
        self.refresh()
        self.remittance_dirty.pop('detail', None)
        self.detail_id = None
        for widget in self.inputs.values():
            widget.setText('')
        self.inputs['remittance'].setText(self.store.setting('default_text'))
        self.version.setCurrentIndex(0)
        self.detail_bank.clear()
        self.detail_lookup_status.clear()
        self.refresh()

    def state(self):
        row = self.simple_recipient()
        return dict(simple_id=row['id'] if row else None, amount=self.simple_amount.text(),
                    remittance=self.simple_remittance.text(), detail={k:w.text() for k,w in self.inputs.items()},
                    version=self.version.currentText(), detail_id=self.detail_id, book_id=self.book_id,
                    book={k:w.text() for k,w in self.book.items()}, favorite=self.favorite.currentData(),
                    tab=self.tabs.currentIndex(), bank=self.detail_bank.text())

    def restore_state(self, state):
        self.select_simple(state['simple_id'])
        self.simple_amount.setText(state['amount'])
        self.simple_remittance.setText(state['remittance'])
        for key, value in state['detail'].items():
            self.inputs[key].setText(value)
        self.version.setCurrentText(state['version'])
        self.detail_id, self.book_id = state['detail_id'], state['book_id']
        for key, value in state['book'].items():
            self.book[key].setText(value)
        self.favorite.setCurrentIndex(self.favorite.findData(state['favorite']))
        self.detail_bank.setText(state['bank'])
        self.tabs.setCurrentIndex(state['tab'])

    def choose_database(self):
        path, _ = QFileDialog.getSaveFileName(self, self.t('Database and settings file'),
                                             self.db_path_edit.text(), 'SQLite (*.sqlite3 *.db);;All files (*)',
                                             options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.db_path_edit.setText(path)

    def choose_existing_database(self):
        path, _ = QFileDialog.getOpenFileName(self, self.t('Use existing database'),
                                             str(self.store.path.parent),
                                             'SQLite (*.sqlite3 *.db);;All files (*)')
        if path:
            try:
                self.use_existing_database(path)
            except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
                self.error(str(exc))

    def use_existing_database(self, destination):
        destination = Path(destination).expanduser().resolve()
        if destination == self.store.path:
            self.db_path_edit.setText(str(destination))
            return
        new_store = Store(destination, existing=True)
        try:
            # Read settings before publishing the new path or altering the current UI.
            language = new_store.setting('language')
            new_store.recipients()
            self.write_local_config({'database': str(destination)})
        except Exception:
            new_store.close()
            raise
        # Invalidate callbacks before aborting: synchronous aborts must not cache
        # old BIC data into a different database with overlapping recipient IDs.
        self.generation += 1
        for reply in list(self.pending):
            reply.abort()
        self.refresh_timer.stop()
        old_store, self.store = self.store, new_store
        old_store.close()
        self.cache.clear()
        self.language = language if language in ('en', 'de', 'vi') else 'en'
        self.build()
        self.tabs.setCurrentIndex(3)
        self.settings_status.setText(self.t('Database loaded'))

    def relocate_database(self, destination):
        """Copy to a fresh file; publish the startup pointer only after validation."""
        destination = Path(destination).expanduser().resolve()
        if destination == self.store.path:
            return
        if destination.exists():
            raise ValueError('Choose a new file. Existing databases are not overwritten.')
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('xb'):
            pass
        new_store = None
        try:
            with sqlite3.connect(destination) as target:
                self.store.db.backup(target)
            new_store = Store(destination)
            self.write_local_config({'database': str(destination)})
        except Exception:
            if new_store:
                new_store.close()
            destination.unlink(missing_ok=True)
            raise
        old_store, self.store = self.store, new_store
        old_store.close()

    def save_settings(self):
        path = self.db_path_edit.text().strip()
        if not path:
            self.error('Choose a database file.')
            return
        destination = Path(path).expanduser().resolve()
        if destination != self.store.path and destination.exists():
            try:
                self.use_existing_database(destination)
            except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
                self.error(str(exc))
            return
        url = self.bic_url.text().strip()
        if not valid_service_url(url):
            self.error('Invalid service URL. Use HTTPS and exactly one {iban} placeholder.')
            return
        previous_default = self.store.setting('default_text')
        settings = {'language':self.language_combo.currentData(), 'default_text':self.default_text.text(),
                    'bic_url':url, 'online_bic':self.online.isChecked(),
                    'update_remittance':self.update_remittance.isChecked()}
        state = self.state()
        if state['remittance'] == previous_default and not (self.simple_recipient() or {}).get('remittance', '').strip():
            state['remittance'] = settings['default_text']
        if state['detail']['remittance'] == previous_default and not (self.store.by_iban(self.inputs['iban'].text()) or {}).get('remittance', '').strip():
            state['detail']['remittance'] = settings['default_text']
        # Do not let old responses alter newly configured forms.
        for reply in list(self.pending):
            reply.abort()
        if not self.db_path_edit.text().strip():
            self.error('Choose a database file.')
            return
        try:
            self.relocate_database(self.db_path_edit.text().strip())
            self.store.set_settings(settings)
            remember = self.remember_window.isChecked()
            self.write_local_config({'database': str(self.store.path), 'remember_window': remember,
                                     **({} if remember else {'window_geometry': None})})
            self.remember_geometry = remember
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.error(str(exc))
            return
        self.cache.clear()
        self.language = settings['language']
        self.build(state)
        self.settings_status.setText(self.t('Saved'))
        self.settings_status.setStyleSheet('color:#31c18a;')

    def setup_lookup_timer(self, context, widget):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(900)
        timer.timeout.connect(lambda: self.lookup(context))
        # Programmatic load also triggers the timer, but cached BICs skip requests.
        widget.changed.connect(timer.start)
        widget.changed.connect(lambda: self.clear_bic_for_new_iban(context))
        self.lookup_timers.append(timer)
        setattr(self, context+'_last_iban', '')

    def lookup_fields(self, context):
        if context == 'detail':
            return self.inputs, self.detail_lookup_status
        return self.book, self.book_lookup_status

    def clear_bic_for_new_iban(self, context):
        fields, status = self.lookup_fields(context)
        iban = fields['iban'].text()
        last = getattr(self, context+'_last_iban', '')
        if iban != last:
            fields['bic'].setText('')
            if context == 'book':
                fields['bank'].setText('')
            else:
                self.detail_bank.clear()
            status.clear()
            setattr(self, context+'_last_iban', iban)

    def lookup(self, context, force=False):
        fields, status = self.lookup_fields(context)
        if not self.store.setting('online_bic'):
            if force:
                status.setText(self.t('Online BIC lookup is disabled in Settings.'))
            return
        iban = fields['iban'].text()
        if not iban_check.is_valid(iban):
            if force:
                status.setText(self.t('Enter a valid IBAN first.'))
            return
        if fields['bic'].text() and not force:
            return
        # First use the address book, then successful lookups from this session.
        cached = self.store.by_iban(iban)
        result = (cached['bic'], cached['bank']) if cached and cached['bic'] else self.cache.get(iban)
        if result and not force:
            self.apply_lookup(context, iban, fields['bic'].text(), result)
            return
        template = self.store.setting('bic_url')
        if not valid_service_url(template):
            status.setText(self.t('Invalid service URL. Use HTTPS and exactly one {iban} placeholder.'))
            return
        signature = (context, iban, self.generation)
        if any(reply.property('signature') == signature for reply in self.pending):
            return
        request = QNetworkRequest(QUrl(template.replace('{iban}', iban)))
        request.setTransferTimeout(7000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setRawHeader(b'Accept', b'application/json')
        request.setRawHeader(b'User-Agent', b'SEPA-QR/2.0')
        original_bic = fields['bic'].text()
        generation = self.generation
        reply = self.net.get(request)
        reply.setProperty('signature', signature)
        reply.setReadBufferSize(65537)
        self.pending.add(reply)
        status.setText(self.t('Looking up BIC…'))
        status.setStyleSheet('color:#e2b65c;')
        timer = QTimer(reply)
        timer.setSingleShot(True)
        timer.setInterval(8000)
        timer.timeout.connect(reply.abort)
        timer.start()

        def finished():
            timer.stop()
            self.pending.discard(reply)
            result = None
            success = reply.error() == QNetworkReply.NetworkError.NoError and reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200
            try:
                raw = bytes(reply.readAll()) if success else b''
                if success and len(raw) <= 65536:
                    result = parse_bic_response(raw, iban)
            except (ValueError, TypeError, UnicodeError):
                success = False
            reply.deleteLater()
            if generation != self.generation or not self.store.setting('online_bic'):
                return
            if result:
                self.cache[iban] = result
                self.store.cache_bic(iban, *result)
            current_fields, current_status = self.lookup_fields(context)
            if current_fields['iban'].text() != iban:
                return
            if result:
                self.apply_lookup(context, iban, original_bic, result)
            else:
                current_status.setText(self.t('No BIC found. Enter it manually if needed.' if success else 'Lookup failed. Offline use is still available.'))
                current_status.setStyleSheet('color:#e2b65c;')
        reply.finished.connect(finished)

    def apply_lookup(self, context, iban, original_bic, result):
        fields, status = self.lookup_fields(context)
        if fields['iban'].text() != iban:
            return
        bic, bank = result
        current = compact(fields['bic'].text())
        # Never replace a manually supplied or edited BIC silently.
        if current and current != bic:
            status.setText(self.t('Existing BIC kept; edit it manually to replace it.'))
            return
        if fields['bic'].text() != original_bic and current != bic:
            return
        fields['bic'].setText(bic)
        if context == 'book':
            fields['bank'].setText(bank)
        else:
            self.detail_bank.setText(bank)
        status.setText(self.t('BIC found')+': '+bic)
        status.setStyleSheet('color:#31c18a;')
        self.refresh()

    def error(self, message):
        QMessageBox.warning(self, self.t('Error'), self.t(message))

    def closeEvent(self, event):
        for timer in self.lookup_timers:
            timer.stop()
        self.refresh_timer.stop()
        self.refresh()
        self.generation += 1
        for reply in list(self.pending):
            reply.abort()
        try:
            updates = {'remember_window': self.remember_geometry}
            if self.remember_geometry:
                updates['window_geometry'] = bytes(self.saveGeometry().toBase64()).decode('ascii')
            else:
                updates['window_geometry'] = None
            self.write_local_config(updates)
        except OSError:
            self.error('Could not save window preferences.')
        self.store.close()
        super().closeEvent(event)


STYLE = '''
QWidget { background:#0b1015; color:#dfe9ef; font-size:14px; }
QLabel#settingHeading { font-weight:700; color:#dfe9ef; }
QFrame#settingSeparator { background:#344552; border:0; }
QLabel#heading { font-size:21px; font-weight:700; color:#4ba9dc; padding:6px; }
QLineEdit,QComboBox,QPlainTextEdit,QListWidget { background:#151e27; border:1px solid #344552;
 border-radius:5px; padding:7px; selection-background-color:#167c59; }
QLineEdit:focus,QComboBox:focus { border:1px solid #31c18a; }
QPushButton { background:#153d30; border:1px solid #247556; border-radius:5px; padding:7px; }
QPushButton:hover { background:#20533e; }
QPushButton:disabled { background:#192029; border-color:#2b333c; color:#75808b; }
QTabBar::tab { background:#151e27; padding:9px 5px; font-size:12px; }
QTabBar::tab:selected { background:#153d30; color:#64e3af; border-bottom:2px solid #31c18a; }
QTabWidget::pane,QScrollArea { border:0; }
QPlainTextEdit { font-family:monospace; font-size:12px; }
QCheckBox { spacing:7px; }
QCheckBox::indicator { width:17px; height:17px; border:1px solid #6b8190; background:#151e27; border-radius:3px; }
QCheckBox::indicator:checked { background:#31c18a; border:1px solid #64e3af; }
QListWidget::item { padding:8px; }
'''


def main():
    parser = argparse.ArgumentParser(description='Sepa-QR-Desk — SEPA payment QR codes with an address book')
    parser.add_argument('--db', type=Path, help='Use a specific SQLite file (default: application data directory)')
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setOrganizationName('hardwareker')
    app.setApplicationName('sepa-qr')  # Keep existing configuration/database locations.
    app.setApplicationDisplayName('Sepa-QR-Desk')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    try:
        window = Window(args.db)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        QMessageBox.critical(None, 'Sepa-QR-Desk', f'Cannot open database: {exc}')
        return 1
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
