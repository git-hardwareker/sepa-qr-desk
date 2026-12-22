# Sepa-QR-Desk 2.3.0 · hardwareker.de

A Python / Qt 6 application for creating and displaying SEPA payment QR codes.

Use cases:
- Displaying a QR code that restaurant customers can scan with their banking app to initiate a bank transfer.
- Preparing payment details on a computer and scanning the QR code with a smartphone to complete the transfer in a banking app.

The interface has four narrow, vertically scrollable tabs and supports English, German and Vietnamese.

The application was originally developed for a Vietnamese restaurant using a **SEPA EUR account**.
It does not generate QR codes for Vietnamese domestic bank transfers or VietQR payments.


## Start files

| File | Purpose |
| --- | --- |
| `Sepa-QR-Desk_Start_Linux.sh` | Start on Linux |
| `Sepa-QR-Desk_Start_Windows.bat` | Start on Windows |
| `Sepa-QR-Desk_Start_macOS.command` | Start on macOS, including from Finder |
| `Sepa-QR-Desk_Install-Menu_Linux.py` | Install the Linux menu entry for the current user |
| `Sepa-QR-Desk.desktop` | Linux menu metadata, configured by the installer |

Hyphens connect the product name; underscores separate product, action and
platform. Existing internal Python filenames and the legacy `run.sh` are kept.
The visible application name is **Sepa-QR-Desk**, by **hardwareker.de**.

## Install on Linux / Kubuntu

Extract the archive into a permanent folder such as `~/Applications/sepa-qr-desk`,
then open a terminal in that folder:

```bash
sudo apt install python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh Sepa-QR-Desk_Start_Linux.sh
```

Subsequent starts need only the last command. For a normal application-menu
entry named **Sepa-QR-Desk**, run once:

```bash
python3 Sepa-QR-Desk_Install-Menu_Linux.py
```

The installer writes `~/.local/share/applications/Sepa-QR-Desk.desktop` (or the
corresponding location under `XDG_DATA_HOME`) and a small command in
`~/.local/bin/sepa-qr-desk`. It records the absolute application path, including
paths containing spaces. No root privileges are needed. Keep the application
folder in place; rerun the installer after moving it. The supplied `.desktop`
file is the metadata template; use the installer to configure it before menu
use. The installed menu entry starts the GUI without a terminal window.
To remove menu integration, delete those two installed files; application data
and configuration remain untouched.

## Install on Windows

Install Python 3, then open a terminal in the extracted folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Sepa-QR-Desk_Start_Windows.bat
```

For later starts, double-click `Sepa-QR-Desk_Start_Windows.bat`. You can create a
Windows shortcut to this file and name the shortcut **Sepa-QR-Desk**. The batch
file uses `.venv\Scripts\python.exe` first, then `py -3`, then `python`. Startup
errors stay visible in its terminal. This is a Python application, not a
standalone Windows `.exe` installer.

## Install on macOS

Install Python 3 and open Terminal in the extracted folder:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
chmod +x Sepa-QR-Desk_Start_macOS.command
./Sepa-QR-Desk_Start_macOS.command
```

For later starts, open `Sepa-QR-Desk_Start_macOS.command` from Finder. It launches
through Terminal. This distribution is not a signed/notarized `.app` bundle.

Python 3.10+ and a platform supported by the installed PySide6 version are
required. Initial dependency installation needs internet. Offline recipients
and QR generation need no internet. Windows and macOS launchers are provided;
native execution has not yet been verified on those systems. The application
is not an Android APK or a mobile browser application.

## Initial restaurant setup

1. Open **Settings / Einstellungen / Cài đặt**, select the UI language and
   default remittance text (for example restaurant name). Save settings.
2. Open **Address book / Adressbuch / Danh bạ**. Enter restaurant account name,
   IBAN and, if known, BIC. Assign **00** and save.
3. Open **Simple / Einfach / Đơn giản**. Choose the beneficiary if necessary,
   enter the bill amount and adjust the remittance text, for example a table
   or invoice number. The QR and readable payment details appear at the top.
4. For the next bill, **New payment** clears the amount, restores the selected recipient’s saved text (or the configured
   default when the saved text is empty) and selects favorite 00 if present.

Only favorite **00** is preselected on startup, in both payment tabs. Without
00, both tabs start without a beneficiary. Favorites 00–09 appear before other
recipients; each slot belongs to one recipient. Removing a favorite does not
remove its recipient. A duplicate favorite is rejected rather than reassigned.

**Important for the payment workflow:** an EPC/GiroCode only prefills payment
details. It does not force the banking app to use an instant transfer and does
not report whether money arrived. The customer must choose instant execution
if needed; staff must verify receipt in the restaurant's bank account. There is
no payment-status or automatic reconciliation integration in this application.

## Four tabs

- **Simple:** QR first, readable payment details, searchable beneficiary selector
  from the address book, EUR amount and remittance text. Only a recognized
  address-book entry is used; an unfinished search never uses a hidden old
  account. The remittance comes from the selected recipient; only an empty recipient
  remittance falls back to Settings. Amount may be left blank
  for the payer to choose it, as permitted by the EPC format.
- **Details:** all EPC fields from version 1.0 in a single column; the QR block
  follows the fields and precedes explanatory text. Beneficiary autocomplete
  loads the stored IBAN/BIC. **Save beneficiary** stores or updates the account
  by its IBAN, keeping its existing favorite. The current remittance is saved with the beneficiary; bill amounts are not
  stored in the address book.
- **Address book:** searchable recipient list, create/edit/delete controls and
  favorite 00–09 and a remittance text per recipient. Leave the text empty to
  use the global default in new payments. The IBAN is unique. Recipients with identical names are
  distinguished in suggestions by their account suffix and favorite number.
- **Settings:** language, default remittance, automatic remittance updates,
  database location, BIC-service URL and online lookup toggle. Settings persist in SQLite. Switching language takes effect after
  saving and preserves current form inputs. A changed default text replaces
  the current text only if the recipient has no saved text and the form still
  equals the previous default; manually customized bill text is preserved.

IBAN input is uppercased, grouped in fours while typing and validated locally.
A green check means country/format/length/checksum are valid. It does not prove
that the account exists or belongs to the entered name. Backspace/Delete work
across formatting spaces. Changing the IBAN clears its previous BIC/bank data.

Exports: PNG, white-background SVG, exact UTF-8 payload text and clipboard.
Invalid input removes the QR and disables export. There is no trailing newline
in the QR payload; empty intermediate fields remain empty lines.

## Recipient remittance and automatic updates

Recipient-specific remittance text takes precedence over the global default in
both Simple and Details, on startup, recipient selection/autocomplete and when
starting a new payment. Whitespace-only recipient text counts as empty.

**Update address book remittance for each payment** is off by default. When on,
editing the amount or remittance in either payment tab stores the current
remittance for that saved recipient as soon as the payment fields form a valid
QR payload (after the short input pause or when leaving the field). Invalid
payment data is not saved until corrected. Switching recipients or restoring a
form does not itself overwrite stored remittance. A cleared payment remittance
can be saved as empty; the next payment then uses the global default. No amount
or individual payment history is stored.

This update is tied to QR preparation: the app cannot detect whether a transfer
was submitted or completed. With the option off, payment text changes remain in
the form; **Save beneficiary** and the address book's **Save** still explicitly
save the remittance with the recipient.

## BIC lookup

The default configurable URL is:

```text
https://openiban.com/validate/{iban}?getBIC=true&validateBankCode=true
```

Enable **Allow online BIC lookup** and save settings to use it. When enabled,
a valid IBAN in Details or Address book is looked up after a 900 ms pause if
no BIC is already populated. The lookup button can explicitly retry. No
connectivity probe is sent: the request itself succeeds or fails with a short
timeout, without freezing the interface. When disabled, no requests are sent.

The complete beneficiary IBAN is sent to the configured endpoint. Name, amount
and remittance are not sent. HTTPS and exactly one `{iban}` placeholder are
required. Custom services must accept GET and return OpenIBAN-compatible JSON:

```json
{
  "valid": true,
  "iban": "DE89370400440532013000",
  "bankData": { "bic": "COBADEFFXXX", "name": "Example bank" }
}
```

The response IBAN must match the request. BIC syntax is checked before use.
Existing manually entered BICs are kept. Late responses cannot fill fields
for another IBAN. Successful results are cached for the current session and,
for an already saved recipient with an empty BIC, stored against the matching
IBAN in the address book. For a new unsaved recipient, save the form after the
lookup to retain it. Stored/cached BICs are reused before an automatic request.

OpenIBAN documents BIC lookup for DE, BE, NL, LU, CH, AT and LI; coverage and
availability are not guaranteed. A BIC cannot generally be calculated from the
IBAN alone. Enter it manually if the service has no result. Service results
are suggestions, not a verification of account ownership or bank reachability.
Custom APIs requiring authentication headers or a different response schema
need an adapter; changing only the URL does not add that capability.

## SQLite file and backups

The program creates `recipients.sqlite3` automatically. On a normal Linux
installation its default location is:

```text
~/.local/share/hardwareker/sepa-qr/recipients.sqlite3
```

The path is editable in **Settings → Database and settings file**:

- **Use existing database** opens a file picker and loads the selected SEPA QR
  database immediately, including its own recipients, favorites, remittance
  texts, language and payment preferences. Current payment/address-book forms
  are reset so recipient IDs from different files cannot be mixed. It does not
  merge databases or overwrite the selected file with the old data.
- **Copy current database to a new file** selects a destination filename. Apply
  it with **Save settings** to copy every recipient and setting consistently.
  The original remains as a backup and is not synchronized with later edits.
- You can also type a full path and select **Save settings**. An existing file
  is opened with its own preferences (unsaved preferences from the previous
  database are not applied); a new file receives a copy of the current data.

Unrelated SQLite databases, invalid files and unsupported schemas are rejected
before creating or changing tables. Version 2.0 address books are upgraded when
opened. If validation or saving the startup path fails, the current address book
stays active. Use a local disk for the active database; back up the closed file
before copying it to network/cloud storage.

The chosen path is remembered in `storage.json` in Qt's application configuration
directory (normally `~/.config/hardwareker/sepa-qr/storage.json` on Linux, or under
`$XDG_CONFIG_HOME` if configured). The exact local configuration filename is
shown in Settings. This file holds the database path plus local window
preferences; recipient and payment preferences remain in SQLite. If a configured
file is missing, the app reports an error instead of silently creating an empty
replacement. Restore the file or use `--db` to select an available database.
An explicit `--db` overrides the remembered location for that launch; selecting
**Save settings** remembers its path for future normal starts.

The exact active path is also shown in Settings. It is intentionally outside the extracted
application directory, so replacing application code retains the address book.
For a portable file or a different location:

```bash
.venv/bin/python sepa_qr.py --db ./restaurant.sqlite3
```

Back up/copy the SQLite file while the application is closed. It contains
recipient names, IBANs, BICs, bank names, favorites, remittance texts and settings, without
individual payment history. The SQLite file is not encrypted. Version 1.0 had
no persistent address book. Version 2.0 databases are upgraded automatically by
adding an empty remittance field; existing recipients, IDs, favorites and settings
are preserved. Make a backup before updating the application. No recipient
or sample account is preloaded in the delivered program.

## Window size and position

**Settings → Window size and position → Remember on exit** is on by default.
The window geometry, including maximized state, is saved at normal exit and
restored on the next launch using Qt's geometry handling. This is stored locally
in `storage.json`, so switching or sharing address books does not transfer
window placement to another computer.

Uncheck the option and select **Save settings** to disable saving/restoring and
remove the saved geometry. The next launch uses the default window size. The
window manager controls placement; Wayland compositors may ignore a restored
absolute position even when restoring the size succeeds. Qt also adjusts restored
geometry for the available screens.

## QR specification and practical limits

- EPC069-12 v3.1; payload 002 by default, 001 selectable in Details.
- Character set 1 / UTF-8, SCT transfer data, EUR amounts.
- Maximum 331 UTF-8 bytes, QR version 13, error correction M.
- Four-module white quiet zone; export retains it.
- Structured reference and free-text remittance are mutually exclusive.
- IBAN validation uses python-stdnum. BIC syntax is checked, not a bank directory.
- RF references have ISO 11649 format and checksum checks; other structured
  references are length-checked. Purpose codes are syntax-checked only.
- BIC is required in version 001 and for transactions involving participants
  outside the EEA. The tool requires it for non-EEA beneficiary country prefixes;
  supply it also if the payer's participant is outside the EEA. Country prefix
  cannot settle every territory/participant edge case.
- Banking-app support varies. Test with the specific apps customers use.
- The displayed readable data is provided alongside the code, consistent with
  EPC069-12's data-capture use case. EPC recommends its MSCT specifications for
  QR-only point-of-interaction implementations; this is not a certified payment
  terminal or an MSCT payment acceptance integration.

Official references:

- EPC QR guidance: https://www.europeanpaymentscouncil.eu/document-library/guidance-documents/quick-response-code-guidelines-enable-data-capture-initiation
- MSCT QR guidance: https://www.europeanpaymentscouncil.eu/document-library/guidance-documents/standardisation-qr-codes-mscts
- OpenIBAN API: https://openiban.com/

## GitHub repository

The repository name is `sepa-qr-desk`; the application name is **Sepa-QR-Desk**.
This source distribution includes `.gitignore` and `.gitattributes`. Do not add
local virtual environments, databases, configuration, customer data or payment
exports to Git. Keep your local data outside the application folder.

The existing Qt application identifier `sepa-qr` is retained to keep earlier
configuration and address books available after the display-name change.

## Verification

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest -v
```

30 application regression tests cover SQLite persistence, favorite uniqueness/default rules,
recipient editing/deletion and autocomplete, IBAN typing and deletion, language
switching, 360 px layouts, independent QR decoding, exports, original payload
validation and asynchronous BIC success/failure/stale-result handling. Additional
checks cover version 2.0 database migration, recipient-specific remittance
precedence, optional updates in both forms, invalid-payment isolation, database
relocation, restart persistence, overwrite protection and failure rollback and missing-path handling. Further checks cover opening existing
databases with overlapping recipient IDs, target preference isolation, file
validation without modification, late network callbacks and optional window
geometry persistence. BIC
network responses are simulated for reproducible tests. A live OpenIBAN request
in the build environment timed out; live service availability was not verified.
UI previews were inspected at 360 px and 460 px widths. No real payment was
executed and no compatibility certification with banking apps was performed.

Launcher integration tests (Linux/macOS shell behavior and Linux desktop entry):

```bash
python3 -m unittest -v test_launchers
```

The shell launchers and Linux menu integration are verified locally on Linux.
There has been no native Windows or macOS execution test.
