#!/usr/bin/env python3
"""Install the Linux menu entry for the current user without root privileges."""
import os
from pathlib import Path
import shlex
import sys


def desktop_exec_argument(value):
    """Quote an Exec argument at both desktop-entry escaping layers."""
    value = str(value)
    if any(ord(char) < 32 for char in value):
        raise ValueError('Control characters in installation paths are not supported.')
    for char in ('\\', '"', '`', '$'):
        value = value.replace(char, '\\' + char)
    return '"' + value.replace('\\', '\\\\').replace('%', '%%') + '"'


def install_menu(app_directory, data_directory, bin_directory):
    app_directory = Path(app_directory).resolve()
    starter = app_directory / 'Sepa-QR-Desk_Start_Linux.sh'
    if not starter.is_file() or not (app_directory / 'sepa_qr.py').is_file():
        raise FileNotFoundError('Keep this installer in the Sepa-QR-Desk application folder.')
    command = Path(bin_directory) / 'sepa-qr-desk'
    exec_line = '/bin/sh ' + desktop_exec_argument(command)
    template = (app_directory / 'Sepa-QR-Desk.desktop').read_text(encoding='utf-8')
    entry = template.replace('Exec=sepa-qr-desk\n', 'Exec=' + exec_line + '\n')
    if entry == template:
        raise ValueError('Invalid desktop entry template.')
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text('#!/bin/sh\nexec /bin/sh ' + shlex.quote(str(starter)) + ' "$@"\n', encoding='utf-8')
    command.chmod(0o755)
    destination = Path(data_directory) / 'applications' / 'Sepa-QR-Desk.desktop'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(entry, encoding='utf-8')
    return destination


def main():
    if not sys.platform.startswith('linux'):
        print('This menu installer is for Linux only.', file=sys.stderr)
        return 1
    data_home = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    if not data_home.is_absolute():
        print('XDG_DATA_HOME must be an absolute path.', file=sys.stderr)
        return 1
    try:
        destination = install_menu(Path(__file__).parent, data_home, Path.home() / '.local' / 'bin')
    except (OSError, ValueError) as exc:
        print(f'Could not install the menu entry: {exc}', file=sys.stderr)
        return 1
    print(f'Installed Sepa-QR-Desk menu entry: {destination}')
    print('Keep the application folder at its current location. Run this installer again after moving it.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
