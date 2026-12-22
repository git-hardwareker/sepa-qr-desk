# Changes in 2.3.0

- Use Sepa-QR-Desk as the visible product name, by hardwareker.de.
- Keep internal Python filenames, run.sh and the previous Qt storage identifier.
- Add Sepa-QR-Desk_Start_Linux.sh, Sepa-QR-Desk_Start_Windows.bat and
  Sepa-QR-Desk_Start_macOS.command. Resolve paths from each starter's folder
  and use the local virtual environment first.
- Add a Linux desktop entry and current-user menu installer with explicit paths.
- Add platform startup instructions and Git ignore/line-ending configuration.
- Retain all payment, address-book and configuration behavior from 2.2.0.

# Changes in 2.2.0

- Open an existing SEPA QR database from Settings, including its own recipients
  and preferences. Reset old payment forms and ignore old network replies.
- Validate selected databases before schema changes. Keep the active database
  if validation or remembering the new path fails.
- Keep copying to new files as a separate action; a typed existing path opens
  the existing database when applying settings.
- Use bold headings with colons, thin separators and spacing in Settings.
- Show the exact local storage.json filename that remembers the database path.
- Save and restore window geometry on normal exit/startup. Add a local setting
  to disable this behavior and clear the stored geometry. Placement depends on
  the window manager, especially under Wayland.
- Extend regression coverage to 30 automated tests.

# Changes in 2.1.0

- Configure the combined SQLite address book and settings path in Settings.
  Copy the current database to a new filename; remember the path on restart.
  Keep the original file and reject existing targets. Abort cleanly if the
  database copy or startup-pointer update fails.
- Detect unavailable remembered database paths instead of creating empty files.
  The existing --db argument continues to override the remembered path.
- Store a remittance text per recipient, with automatic migration from 2.0.
- Load recipient text before falling back to the global default in both forms.
- Optionally update recipient remittance when editing a valid payment QR.
  This preference starts disabled. Transfer execution is not detectable.
- Preserve English, German and Vietnamese UI support and narrow layouts.
- Add migration, persistence, remittance and path-change regression tests.
