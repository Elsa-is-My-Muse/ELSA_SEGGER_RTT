"""Packaged defaults and per-user application settings."""

import json
import os
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile


def data_dir():
    root = os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local'
    return Path(root) / 'ELSA_SEGGER_RTT'


def load_settings(path):
    defaults = json.loads(files(__package__).joinpath('defaults.json').read_text(encoding='utf-8'))
    try:
        values = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return defaults
    if not isinstance(values, dict):
        raise ValueError('The settings file must contain a JSON object.')
    for key in defaults.keys() & values.keys():
        defaults[key] = values[key]
    return defaults


def save_settings(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=path.parent,
                            delete=False) as stream:
        temporary_path = Path(stream.name)
        try:
            json.dump(settings, stream, indent=4)
            stream.write('\n')
            stream.close()
            temporary_path.replace(path)
        finally:
            if not stream.closed:
                stream.close()
            temporary_path.unlink(missing_ok=True)
