"""Packaged defaults and per-user application settings."""

import json
import math
import os
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile

from .commands import LINE_ENDINGS, parse_rtt_range, trace_names


def data_dir():
    root = os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local'
    return Path(root) / 'ELSA_SEGGER_RTT'


def default_settings():
    return json.loads(files(__package__).joinpath('defaults.json').read_text(encoding='utf-8'))


def normalize_settings(values):
    """Accept older settings and fall back to defaults for invalid fields."""
    if not isinstance(values, dict):
        raise ValueError('The settings file must contain a JSON object.')
    defaults = default_settings()
    result = defaults.copy()
    for key, default in defaults.items():
        value = values.get(key, default)
        if type(value) is type(default):
            result[key] = value
    enums = {
        'hw_sel': ('1', '2', '3'), 'jk_interface': ('SWD', 'JTAG'),
        'char_format': ('asc', 'utf-8', 'hex'), 'tx_mode': ('Text', 'Hex'),
        'line_break': tuple(LINE_ENDINGS.values()),
        'ser_data_bits': (5, 6, 7, 8), 'ser_parity': ('N', 'E', 'O', 'M', 'S'),
        'ser_flow_control': ('none', 'rtscts', 'xonxoff', 'dsrdtr'),
        'telemetry_format': ('dlog', 'csv', 'groups', 'off'), 'wave_span_s': (2, 5, 10, 30, 60, 360),
    }
    for key, choices in enums.items():
        if result[key] not in choices:
            result[key] = defaults[key]
    stop_bits = values.get('ser_stop_bits', defaults['ser_stop_bits'])
    result['ser_stop_bits'] = stop_bits if type(stop_bits) in (int, float) and stop_bits in (1, 1.5, 2) else 1
    tx_channel = values.get('rtt_tx_channel', 0)
    if tx_channel is None or type(tx_channel) is int and 0 <= tx_channel <= 2**31 - 1:
        result['rtt_tx_channel'] = tx_channel
    for key, low, high in (
        ('jk_speed', 5, 12000), ('rtt_rx_channel', 0, 2**31 - 1),
        ('font_size', 8, 32), ('repeat_interval_ms', 50, 600_000),
    ):
        if not low <= result[key] <= high:
            result[key] = defaults[key]
    for key in ('jk_chip', 'font', 'user_input_data'):
        result[key] = [value for value in result[key] if isinstance(value, str) and value][:30]
        if not result[key]:
            result[key] = defaults[key]
    result['ser_baud'] = [value for value in result['ser_baud'] if type(value) is int and 0 < value <= 20_000_000][:10]
    if not result['ser_baud']:
        result['ser_baud'] = defaults['ser_baud']
    address = result['rtt_block_address']
    try:
        if not all(isinstance(part, str) for part in address):
            raise ValueError('Invalid address')
        parse_rtt_range(' '.join(address))
    except ValueError:
        result['rtt_block_address'] = defaults['rtt_block_address']
    limits = result['y_range']
    if (len(limits) != 2 or any(type(value) not in (int, float) or abs(value) > 1e100 for value in limits)
            or not all(map(math.isfinite, limits)) or limits[0] >= limits[1]):
        result['y_range'] = defaults['y_range']
    names = trace_names(result['curves_name'])
    if not 1 <= len(names) <= 8 or len(names) != len(set(names)) or any(len(name) > 32 for name in names):
        result['curves_name'] = defaults['curves_name']
    presets = []
    for preset in result['command_presets']:
        command = normalize_command(preset, result)
        name = preset.get('name') if isinstance(preset, dict) else None
        if (command and isinstance(name, str) and 0 < len(name) <= 100
                and all(item['name'] != name for item in presets)):
            presets.append({'name': name, **command})
        if len(presets) >= 32:
            break
    result['command_presets'] = presets
    history = result['command_history']
    if 'command_history' not in values:
        history = [{'text': text} for text in result['user_input_data']]
    result['command_history'] = [command for item in history[:30]
                                 if (command := normalize_command(item, result)) is not None]
    result['user_input_data'] = []
    serial_number = result['jk_probe_serial']
    if serial_number and (not serial_number.isascii() or not serial_number.isdecimal() or len(serial_number) > 10
                          or not 0 < int(serial_number) < 2**32):
        result['jk_probe_serial'] = ''
    return result


def normalize_command(item, settings):
    if not isinstance(item, dict):
        return None
    text = item.get('text')
    mode = item.get('mode', settings['tx_mode'])
    ending = item.get('ending', settings['line_break'])
    strip = item.get('strip_annotations', settings['strip_annotations'])
    if (isinstance(text, str) and len(text) <= 65_536 and mode in ('Text', 'Hex')
            and ending in LINE_ENDINGS.values() and type(strip) is bool):
        return {'text': text, 'mode': mode, 'ending': ending, 'strip_annotations': strip}
    return None


def load_settings(path):
    try:
        values = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return default_settings()
    return normalize_settings(values)


def save_settings(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=path.parent,
                            delete=False) as stream:
        temporary_path = Path(stream.name)
        try:
            json.dump(settings, stream, indent=4, allow_nan=False)
            stream.write('\n')
            stream.close()
            temporary_path.replace(path)
        finally:
            if not stream.closed:
                stream.close()
            temporary_path.unlink(missing_ok=True)
