"""Offline regression tests, including independently decoding QR images."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
import zxingcpp
from PySide6.QtCore import Qt, QByteArray, QTimer, QUrl, QObject, Signal
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtTest import QTest
from sepa_qr import QApplication, Window, IbanEdit, valid_service_url, parse_bic_response, QMessageBox
from storage import Store, formatted_iban
from payment import Payment, make_qr
from i18n import TEXT, tr
IBAN='DE89370400440532013000'
OTHER='DE71110220330123456789'
BIC='COBADEFFXXX'
app=QApplication.instance() or QApplication([])


class FakeReply(QObject):
    finished = Signal()

    def __init__(self, data, failure=False):
        super().__init__()
        self.data = json.dumps(data).encode()
        self.failure = failure

    def setReadBufferSize(self, _size):
        pass

    def error(self):
        return QNetworkReply.NetworkError.HostNotFoundError if self.failure else QNetworkReply.NetworkError.NoError

    def attribute(self, _key):
        return 200

    def readAll(self):
        return QByteArray(self.data)

    def abort(self):
        self.failure = True
        self.finished.emit()


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'recipients.sqlite3'
        self.store=Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_persistence_order_and_unique_favorites(self):
        self.store.save('Other',OTHER,favorite=9)
        default=self.store.save('Nhà hàng Việt',IBAN,BIC,favorite=0)
        self.store.set_settings({'language':'vi','default_text':'Bàn 12'})
        self.store.close()
        self.store=Store(self.path)
        self.assertEqual(self.store.default()['id'],default)
        self.assertEqual([r['favorite'] for r in self.store.recipients()],[0,9])
        self.assertEqual(self.store.setting('language'),'vi')
        self.assertEqual(self.store.setting('default_text'),'Bàn 12')
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save('Other',OTHER,favorite=0)
        self.assertEqual(self.store.default()['id'],default)
        self.store.delete(default)
        self.assertIsNone(self.store.default())

    def test_upgrade_v1_preserves_data_and_settings(self):
        self.store.close()
        self.path.unlink()
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE recipients (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    iban TEXT NOT NULL UNIQUE, bic TEXT NOT NULL DEFAULT '',
                    bank TEXT NOT NULL DEFAULT '', favorite INTEGER UNIQUE,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                PRAGMA user_version=1;
            """)
            db.execute('INSERT INTO recipients(name,iban,favorite) VALUES(?,?,0)', ('Old', IBAN))
            db.execute('INSERT INTO settings VALUES(?,?)', ('language', '"de"'))
        self.store = Store(self.path, existing=True)
        self.assertEqual(self.store.default()['name'], 'Old')
        self.assertEqual(self.store.default()['remittance'], '')
        self.assertEqual(self.store.setting('language'), 'de')
        self.store.save('Old', IBAN, favorite=0, remittance='Rent')
        self.store.save('Renamed', IBAN, favorite=0)
        self.assertEqual(self.store.default()['remittance'], 'Rent')
        self.assertEqual(self.store.db.execute('PRAGMA user_version').fetchone()[0], 2)

    def test_cache_never_overwrites_manual_bic(self):
        self.store.save('Test',IBAN)
        self.store.cache_bic(IBAN,BIC,'Bank')
        self.assertEqual(self.store.by_iban(IBAN)['bic'],BIC)
        self.store.cache_bic(IBAN,'BHBLDEHHXXX','Wrong')
        self.assertEqual(self.store.by_iban(IBAN)['bic'],BIC)
        with self.assertRaises(ValueError):
            self.store.save('Invalid','DE00')


class GuiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.sqlite3'
        self.config=Path(self.tmp.name)/'local'/'storage.json'
        self.w=Window(self.path, config_path=self.config)

    def tearDown(self):
        self.w.close()
        app.processEvents()
        self.tmp.cleanup()

    def test_defaults_only_favorite_zero(self):
        rid=self.w.store.save('Restaurant',IBAN,BIC,favorite=3)
        self.w.build()
        self.assertIsNone(self.w.simple_recipient())
        self.assertEqual(self.w.inputs['iban'].text(),'')
        self.w.store.save('Restaurant',IBAN,BIC,favorite=0,recipient_id=rid)
        self.w.build()
        self.assertEqual(self.w.simple_recipient()['id'],rid)
        self.assertEqual(self.w.inputs['iban'].text(),IBAN)
        self.w.simple_amount.setText('12,50')
        self.w.refresh()
        self.assertIn('EUR12.50',self.w.simple_display.payload)
        self.w.simple_combo.setEditText('unknown')
        self.w.refresh()
        self.assertIsNone(self.w.simple_display.qr)

    def test_live_iban_format_validation_and_backspace(self):
        field=self.w.inputs['iban']
        QTest.keyClicks(field.edit,IBAN.lower())
        self.assertEqual(field.edit.text(),formatted_iban(IBAN))
        self.assertEqual(field.mark.text(),'✓')
        field.edit.setCursorPosition(5)
        QTest.keyClick(field.edit,Qt.Key.Key_Backspace)
        self.assertEqual(field.text(),IBAN[:3]+IBAN[4:])
        self.assertNotEqual(field.mark.text(),'✓')
        field.setText(IBAN)
        self.w.inputs['bic'].setText(BIC)
        field.setText(OTHER)
        self.assertEqual(self.w.inputs['bic'].text(),'')

    def test_save_autocomplete_book_edit_delete(self):
        self.w.inputs['name'].setText('Nhà hàng Việt')
        self.w.inputs['iban'].setText(IBAN)
        self.w.inputs['bic'].setText(BIC)
        self.w.save_detail()
        rid=self.w.store.by_iban(IBAN)['id']
        self.assertEqual(len(self.w.name_map),1)
        self.w.clear_details()
        self.w.complete_name(next(iter(self.w.name_map)))
        self.assertEqual(self.w.inputs['name'].text(),'Nhà hàng Việt')
        self.assertEqual(self.w.inputs['bic'].text(),BIC)
        self.w.book_list.setCurrentRow(0)
        self.w.favorite.setCurrentIndex(self.w.favorite.findData(0))
        self.w.save_book()
        self.assertEqual(self.w.store.default()['id'],rid)
        with patch('sepa_qr.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes):
            self.w.delete_book()
        self.assertEqual(self.w.store.recipients(),[])

    def test_settings_languages_preserve_inputs_and_persist(self):
        self.w.simple_amount.setText('25,40')
        for language in ('de','vi','en'):
            self.w.language_combo.setCurrentIndex(self.w.language_combo.findData(language))
            self.w.default_text.setText('Bàn 7')
            self.w.save_settings()
            self.assertEqual(self.w.tabs.tabText(0),tr('Simple',language))
            self.assertEqual(self.w.simple_amount.text(),'25,40')
            self.assertEqual(self.w.simple_remittance.text(),'Bàn 7')
            self.assertEqual(self.w.store.setting('language'),language)
            self.assertEqual(self.w.tabs.count(),4)
        self.w.close()
        self.w=Window(self.path, config_path=self.config)
        self.assertEqual(self.w.simple_remittance.text(),'Bàn 7')

    def edit_text(self, widget, text):
        widget.setFocus()
        widget.selectAll()
        QTest.keyClicks(widget, text)
        self.w.refresh()

    def test_recipient_remittance_precedes_global_default(self):
        rid = self.w.store.save('Rent', IBAN, favorite=0, remittance='Monthly rent')
        other = self.w.store.save('Other', OTHER, remittance='')
        self.w.build()
        self.assertEqual(self.w.simple_remittance.text(), 'Monthly rent')
        self.assertEqual(self.w.inputs['remittance'].text(), 'Monthly rent')
        self.w.select_simple(other)
        self.assertEqual(self.w.simple_remittance.text(), 'Restaurant')
        self.w.select_simple(rid)
        self.w.simple_remittance.setText('One off')
        self.w.new_payment()
        self.assertEqual(self.w.simple_remittance.text(), 'Monthly rent')
        self.w.default_text.setText('New default')
        self.w.save_settings()
        self.assertEqual(self.w.simple_remittance.text(), 'Monthly rent')
        self.w.complete_name(next(k for k,v in self.w.name_map.items() if v['id'] == other))
        self.assertEqual(self.w.inputs['remittance'].text(), 'New default')

    def test_auto_update_toggle_validity_and_recipient_isolation(self):
        rid = self.w.store.save('Rent', IBAN, remittance='Original')
        other = self.w.store.save('Other', OTHER, remittance='Other purpose')
        self.w.reload_recipients()
        self.w.select_simple(rid)
        self.edit_text(self.w.simple_remittance, 'Disabled')
        self.assertEqual(self.w.store.get(rid)['remittance'], 'Original')
        self.w.store.set_settings({'update_remittance': True})
        self.w.simple_amount.setText('0')
        self.edit_text(self.w.simple_remittance, 'New purpose')
        self.assertEqual(self.w.store.get(rid)['remittance'], 'Original')
        self.w.simple_amount.setText('12')
        self.w.refresh()
        self.assertEqual(self.w.store.get(rid)['remittance'], 'New purpose')
        self.w.select_simple(other)
        self.assertEqual(self.w.simple_remittance.text(), 'Other purpose')
        self.assertEqual(self.w.store.get(other)['remittance'], 'Other purpose')
        # Autocomplete fetches fresh data, not the snapshot taken before updating.
        self.w.complete_name(next(k for k,v in self.w.name_map.items() if v['id'] == rid))
        self.assertEqual(self.w.inputs['remittance'].text(), 'New purpose')
        self.edit_text(self.w.inputs['remittance'], 'Details purpose')
        self.assertEqual(self.w.store.get(rid)['remittance'], 'Details purpose')
        self.w.close()
        self.w = Window(self.path, config_path=self.config)
        self.assertEqual(self.w.store.get(rid)['remittance'], 'Details purpose')

    def test_default_is_saved_when_amount_is_edited(self):
        rid = self.w.store.save('Test', IBAN, favorite=0)
        self.w.store.set_settings({'update_remittance': True})
        self.w.build()
        self.edit_text(self.w.simple_amount, '12')
        self.assertEqual(self.w.store.get(rid)['remittance'], 'Restaurant')

    def test_book_remittance_manual_edit_and_empty_fallback(self):
        self.w.book['name'].setText('Test')
        self.w.book['iban'].setText(IBAN)
        self.w.book['remittance'].setText('Book purpose')
        self.w.save_book()
        rid = self.w.store.by_iban(IBAN)['id']
        self.w.book_list.setCurrentRow(0)
        self.assertEqual(self.w.book['remittance'].text(), 'Book purpose')
        self.w.book['remittance'].clear()
        self.w.save_book()
        self.w.select_simple(rid)
        self.assertEqual(self.w.simple_remittance.text(), 'Restaurant')

    def test_relocate_retains_data_settings_and_startup_path(self):
        config = Path(self.tmp.name)/'config'/'storage.json'
        self.w.config_path = config
        rid = self.w.store.save('Test', IBAN, remittance='Invoice')
        destination = Path(self.tmp.name)/'new'/'shared.sqlite3'
        self.w.db_path_edit.setText(str(destination))
        self.w.default_text.setText('Configured default')
        self.w.update_remittance.setChecked(True)
        self.w.save_settings()
        self.assertEqual(self.w.store.path, destination)
        self.assertEqual(self.w.store.get(rid)['remittance'], 'Invoice')
        self.assertTrue(self.path.exists())
        self.assertEqual(json.loads(config.read_text())['database'], str(destination))
        self.w.close()
        self.w = Window(config_path=config)
        self.assertEqual(self.w.store.path, destination)
        self.assertEqual(self.w.store.setting('default_text'), 'Configured default')
        self.assertTrue(self.w.update_remittance.isChecked())

    def create_other_database(self):
        path = Path(self.tmp.name)/'other.sqlite3'
        store = Store(path)
        rid = store.save('Different account', OTHER, favorite=0, remittance='Other purpose')
        store.set_settings({'language': 'vi', 'default_text': 'Other default', 'online_bic': False})
        store.close()
        return path, rid

    def test_open_existing_uses_target_settings_and_clears_old_forms(self):
        old = self.w.store.save('Old account', IBAN, favorite=0, remittance='Old purpose')
        self.w.build()
        self.w.simple_amount.setText('78')
        self.w.inputs['reference'].setText('Old reference')
        self.w.book_list.setCurrentRow(0)
        target, rid = self.create_other_database()
        self.assertEqual(old, rid)  # IDs overlap, but represent different accounts.
        self.w.db_path_edit.setText(str(target))
        self.w.default_text.setText('Must not overwrite target')
        self.w.save_settings()
        self.assertEqual(self.w.store.path, target)
        self.assertEqual(self.w.language, 'vi')
        self.assertEqual(self.w.default_text.text(), 'Other default')
        self.assertEqual(self.w.simple_recipient()['iban'], OTHER)
        self.assertEqual(self.w.simple_remittance.text(), 'Other purpose')
        self.assertEqual(self.w.simple_amount.text(), '')
        self.assertEqual(self.w.inputs['reference'].text(), '')
        self.assertIsNone(self.w.book_id)
        self.assertEqual(self.w.book['name'].text(), '')
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT name FROM recipients').fetchone()[0], 'Old account')
        self.w.close()
        self.w = Window(config_path=self.config)
        self.assertEqual(self.w.store.path, target)
        self.assertEqual(self.w.simple_recipient()['iban'], OTHER)

    def test_existing_database_picker_opens_selected_file(self):
        target, _ = self.create_other_database()
        with patch('sepa_qr.QFileDialog.getOpenFileName', return_value=(str(target), '')):
            self.w.choose_existing_database()
        self.assertEqual(self.w.store.path, target)

    def test_unrelated_or_corrupt_database_is_not_modified(self):
        for name, content in [('text.db', b'not SQLite'), ('empty.db', b'')]:
            target = Path(self.tmp.name)/name
            target.write_bytes(content)
            with self.assertRaises((ValueError, sqlite3.Error)):
                self.w.use_existing_database(target)
            self.assertEqual(target.read_bytes(), content)
            self.assertEqual(self.w.store.path, self.path)
        target = Path(self.tmp.name)/'unrelated.sqlite3'
        with sqlite3.connect(target) as db:
            db.execute('CREATE TABLE other (value TEXT)')
        original = target.read_bytes()
        with self.assertRaises(ValueError):
            self.w.use_existing_database(target)
        self.assertEqual(target.read_bytes(), original)
        self.assertFalse(self.config.exists())

    def test_existing_switch_pointer_failure_retains_current_database(self):
        target, _ = self.create_other_database()
        with patch('sepa_qr.os.replace', side_effect=OSError('Simulated failure')):
            with self.assertRaises(OSError):
                self.w.use_existing_database(target)
        self.assertEqual(self.w.store.path, self.path)
        self.assertEqual(self.w.store.recipients(), [])
        self.assertFalse(self.config.exists())

    def test_old_lookup_response_cannot_update_new_database(self):
        self.w.store.set_settings({'online_bic': True})
        self.w.store.save('Old account', IBAN)
        self.w.inputs['iban'].setText(IBAN)
        reply = FakeReply({'valid': True, 'iban': IBAN,
                           'bankData': {'bic': BIC, 'name': 'Old bank'}})
        with patch.object(self.w.net, 'get', return_value=reply):
            self.w.lookup('detail', True)
        target, _ = self.create_other_database()
        self.w.use_existing_database(target)
        self.assertEqual(self.w.store.default()['bic'], '')
        self.assertEqual(self.w.cache, {})
        self.assertFalse(self.w.pending)

    def test_window_geometry_persists_and_can_be_disabled(self):
        self.w.resize(620, 560)
        self.w.move(80, 90)
        self.w.show()
        app.processEvents()
        size = self.w.size()
        position = self.w.pos()
        self.w.close()
        config = json.loads(self.config.read_text())
        self.assertTrue(config['remember_window'])
        self.assertTrue(config['window_geometry'])
        self.w = Window(self.path, config_path=self.config)
        self.w.show()
        app.processEvents()
        self.assertEqual(self.w.size(), size)
        self.assertLessEqual((self.w.pos() - position).manhattanLength(), 4)
        self.w.remember_window.setChecked(False)
        self.w.save_settings()
        self.w.resize(700, 600)
        self.w.close()
        config = json.loads(self.config.read_text())
        self.assertFalse(config['remember_window'])
        self.assertIsNone(config['window_geometry'])
        self.w = Window(self.path, config_path=self.config)
        self.assertFalse(self.w.remember_window.isChecked())
        self.assertEqual((self.w.width(), self.w.height()), (460, 880))

    def test_close_cancels_pending_lookup_callbacks(self):
        import sys
        other = Window(Path(self.tmp.name)/'closing.sqlite3', config_path=self.config)
        other.inputs['iban'].setText(IBAN)
        other.book['iban'].setText(OTHER)
        other.close()
        with patch.object(sys, 'excepthook') as exception_hook:
            QTest.qWait(1000)
        exception_hook.assert_not_called()

    def test_missing_remembered_database_fails_and_explicit_path_overrides(self):
        config = Path(self.tmp.name)/'storage.json'
        missing = Path(self.tmp.name)/'unmounted'/'missing.sqlite3'
        config.write_text(json.dumps({'database': str(missing)}))
        with self.assertRaises(FileNotFoundError):
            Window(config_path=config)
        self.assertFalse(missing.exists())
        other = Window(self.path, config_path=config)
        self.assertEqual(other.store.path, self.path)
        other.close()

    def test_relocation_refuses_overwrite_and_rolls_back_pointer_failure(self):
        destination = Path(self.tmp.name)/'existing.sqlite3'
        destination.write_bytes(b'preserve me')
        with self.assertRaises(ValueError):
            self.w.relocate_database(destination)
        self.assertEqual(destination.read_bytes(), b'preserve me')
        self.w.config_path = Path(self.tmp.name)/'config.json'
        destination = Path(self.tmp.name)/'new.sqlite3'
        with patch('sepa_qr.os.replace', side_effect=OSError('Simulated failure')):
            with self.assertRaises(OSError):
                self.w.relocate_database(destination)
        self.assertEqual(self.w.store.path, self.path)
        self.assertFalse(destination.exists())
        self.assertFalse(self.w.config_path.exists())
        self.assertEqual(self.w.store.recipients(), [])

    def test_no_horizontal_overflow_at_360_pixels(self):
        for language in ('en','de','vi'):
            self.w.language=language
            self.w.build()
            self.w.resize(360,780)
            self.w.show()
            for i in range(4):
                self.w.tabs.setCurrentIndex(i)
                app.processEvents()
                scroll=self.w.tabs.widget(i)
                self.assertLessEqual(scroll.widget().width(),scroll.viewport().width())

    def test_qr_roundtrip_exports_invalid_input_clears(self):
        rid=self.w.store.save('Nhà hàng Việt',IBAN,BIC,favorite=0)
        self.w.reload_recipients()
        self.w.select_simple(rid)
        self.w.simple_amount.setText('49,90')
        self.w.simple_remittance.setText('Bàn 12 – Cảm ơn')
        self.w.refresh()
        self.assertTrue(self.w.simple_display.payload)
        for kind in ('png','svg','txt'):
            path=Path(self.tmp.name)/('qr.'+kind)
            with patch('sepa_qr.QFileDialog.getSaveFileName',return_value=(str(path),'')):
                self.w.simple_display.export(kind)
            self.assertTrue(path.is_file())
            if kind=='png':
                self.assertEqual(zxingcpp.read_barcode(Image.open(path)).bytes,self.w.simple_display.payload.encode('utf-8'))
            if kind=='txt':
                self.assertEqual(path.read_bytes(),self.w.simple_display.payload.encode('utf-8'))
            if kind=='svg':
                from xml.etree import ElementTree
                self.assertTrue(any(n.attrib.get('fill')=='white' for n in ElementTree.parse(path).getroot().iter()))
        self.w.simple_amount.setText('0')
        self.w.refresh()
        self.assertIsNone(self.w.simple_display.qr)
        self.assertFalse(any(b.isEnabled() for b in self.w.simple_display.buttons))

    def test_offline_never_sends_requests(self):
        self.w.inputs['iban'].setText(IBAN)
        with patch.object(self.w.net,'get') as get:
            self.w.lookup('detail',True)
            get.assert_not_called()
        self.assertEqual(self.w.detail_lookup_status.text(),tr('Online BIC lookup is disabled in Settings.',self.w.language))

    def test_lookup_rejects_stale_form_and_manual_overwrite(self):
        self.w.inputs['iban'].setText(IBAN)
        self.w.apply_lookup('detail',OTHER,'',(BIC,'Bank'))
        self.assertEqual(self.w.inputs['bic'].text(),'')
        self.w.inputs['bic'].setText('BHBLDEHHXXX')
        self.w.apply_lookup('detail',IBAN,'',(BIC,'Bank'))
        self.assertEqual(self.w.inputs['bic'].text(),'BHBLDEHHXXX')
        self.w.inputs['bic'].clear()
        self.w.apply_lookup('detail',IBAN,'',(BIC,'Bank'))
        self.assertEqual(self.w.inputs['bic'].text(),BIC)

    def test_async_lookup_caches_correct_recipient_and_ignores_stale_response(self):
        self.w.store.set_settings({'online_bic':True})
        self.w.store.save('Restaurant', IBAN)
        data={'valid':True,'iban':IBAN,'bankData':{'bic':BIC,'name':'Bank'}}
        self.w.inputs['iban'].setText(IBAN)
        reply=FakeReply(data)
        with patch.object(self.w.net,'get',return_value=reply):
            self.w.lookup('detail', True)
        self.assertIn(reply,self.w.pending)
        # A late result belongs to the old IBAN, not the new form.
        self.w.inputs['iban'].setText(OTHER)
        reply.finished.emit()
        self.assertEqual(self.w.inputs['bic'].text(),'')
        self.assertEqual(self.w.store.by_iban(IBAN)['bic'],BIC)
        self.w.inputs['iban'].setText(IBAN)
        self.w.lookup('detail')
        self.assertEqual(self.w.inputs['bic'].text(),BIC)

    def test_async_failure_leaves_offline_qr_usable(self):
        self.w.store.set_settings({'online_bic':True})
        self.w.inputs['name'].setText('Restaurant')
        self.w.inputs['iban'].setText(IBAN)
        reply=FakeReply({},failure=True)
        with patch.object(self.w.net,'get',return_value=reply):
            self.w.lookup('detail',True)
        reply.finished.emit()
        self.w.refresh()
        self.assertIsNotNone(self.w.detail_display.qr)
        self.assertEqual(self.w.detail_lookup_status.text(),tr('Lookup failed. Offline use is still available.',self.w.language))


class ProtocolTests(unittest.TestCase):
    def test_service_url_and_response(self):
        self.assertTrue(valid_service_url('https://openiban.com/validate/{iban}?getBIC=true'))
        for url in ('http://example.com/{iban}','https://example.com/no','https://u:p@example.com/{iban}','https://example.com/{iban}/{iban}'):
            self.assertFalse(valid_service_url(url))
        data={'valid':True,'iban':IBAN,'bankData':{'bic':BIC,'name':'Bank'}}
        self.assertEqual(parse_bic_response(json.dumps(data),IBAN),(BIC,'Bank'))
        self.assertIsNone(parse_bic_response(json.dumps(data),OTHER))
        data['bankData']['bic']='<BAD>'
        self.assertIsNone(parse_bic_response(json.dumps(data),IBAN))

    def test_original_payload_rules(self):
        base=dict(name='Test',iban=IBAN)
        for extra in [dict(amount='0'),dict(amount='1000000000'),dict(amount='1,000.00'),
                      dict(remittance='Invoice',reference='RF18539007547034'),dict(reference='RF00539007547034'),
                      dict(name='a\nb'),dict(name='ä'*70,remittance='ö'*140,information='i'*70)]:
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                Payment(**(base|extra)).payload()
        payload=Payment(**base,amount='12,50').payload()
        self.assertFalse(payload.endswith('\n'))
        self.assertEqual(payload.split('\n')[7],'EUR12.50')
        self.assertLessEqual(make_qr(payload).version,13)

    def test_translations(self):
        for source,values in TEXT.items():
            self.assertEqual(len(values),2,source)
            self.assertTrue(all(values),source)


if __name__=='__main__':
    unittest.main()
