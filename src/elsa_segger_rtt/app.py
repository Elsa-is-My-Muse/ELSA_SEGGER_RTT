"""Desktop terminal and settings dialog."""

import logging
import math
import multiprocessing
import os
import re
import threading
from datetime import datetime
from itertools import groupby
from queue import Empty, Queue

import PySimpleGUI as sg

from . import waveform
from .jlink import JLinkTransport
from .serial_port import (
    SERIAL_DATA_BITS, SERIAL_FLOW_CONTROL, SERIAL_PARITIES, SERIAL_STOP_BITS, SerialTransport, port_names,
)
from .settings import data_dir, load_settings, save_settings
from .stream import TerminalStream


TITLE = 'ELSA_SEGGER_RTT'
OUTPUT = 'output' + sg.WRITE_ONLY_KEY
RX_MODES = {'ASCII': 'asc', 'UTF-8': 'utf-8', 'Hex': 'hex'}
LINE_ENDINGS = {'None': '', 'LF': '\n', 'CRLF': '\r\n', 'CR': '\r'}
MAX_DISPLAY_CHARS = 500_000
COLOR_STYLE_PREFIX = 'rtt-color-'
ANNOTATION = re.compile(r'\([^)]*\)|\uFF08[^\uFF09]*\uFF09')
LOGGER = logging.getLogger(__name__)


def selected_label(mapping, value):
    return next((label for label, setting in mapping.items() if setting == value), next(iter(mapping)))


def parse_rtt_range(value):
    text = value.strip()
    if not text:
        return None, 0
    match = re.fullmatch(r'(0[xX][0-9a-fA-F]+)\s+(0[xX][0-9a-fA-F]+)', text)
    if match is None:
        raise ValueError('Enter the RTT start address and size in hexadecimal, such as 0x20000000 0x1000.')
    start, size = (int(part, 16) for part in match.groups())
    if start % 4 or size < 4 or size % 4:
        raise ValueError('Align the RTT start and search size to 4 bytes.')
    if start + size > 2**32:
        raise ValueError('Keep the RTT search range within the 32-bit address space.')
    return start, size


def parse_rtt_channel(value, direction, optional=False):
    value = str(value).strip() if value is not None else ''
    if optional and not value:
        return None
    if re.fullmatch(r'[0-9]{1,10}', value) is None or int(value) > 2**31 - 1:
        raise ValueError(f'Enter a nonnegative RTT {direction} channel number.')
    return int(value)


def parse_tx(text, mode, line_ending):
    if mode == 'Hex':
        fields = text.split()
        if any(re.fullmatch(r'[0-9a-fA-F]{1,2}', field) is None for field in fields):
            raise ValueError('Enter space-separated hex bytes such as 01 0A FF.')
        return bytes(int(field, 16) for field in fields)
    return (ANNOTATION.sub('', text).strip() + line_ending).encode('utf-8')


def trace_names(text):
    return [name.strip() for name in text.split('&&') if name.strip()]


def open_settings(settings, path):
    ports = port_names()
    port = settings['ser_com'] if settings['ser_com'] in ports else next(iter(ports), '')
    rtt_range = ' '.join(settings['rtt_block_address']).strip()
    tx_channel = settings['rtt_tx_channel']
    layout = [
        [sg.Radio('J-Link', 'transport', key='jlink', default=settings['hw_sel'] == '1'),
         sg.Radio('Serial', 'transport', key='serial', default=settings['hw_sel'] == '2')],
        [sg.Frame('J-Link', [
            [sg.Text('Device'), sg.Combo(settings['jk_chip'], settings['jk_chip'][0], key='chip', size=(25, 1)),
             sg.Text('SWD speed (kHz)'), sg.Input(settings['jk_speed'], key='speed', size=(8, 1))],
            [sg.Checkbox('Reset on connect', default=settings['jk_con_reset'], key='reset')],
            [sg.Text('RTT address and search size'), sg.Input(rtt_range, key='rtt_range', size=(25, 1))],
            [sg.Text('RX channel (up)'), sg.Input(settings['rtt_rx_channel'], key='rtt_rx_channel', size=(6, 1)),
             sg.Text('TX channel (down)'),
             sg.Input('' if tx_channel is None else tx_channel, key='rtt_tx_channel', size=(6, 1),
                      tooltip='Leave blank for receive-only mode.')],
        ])],
        [sg.Frame('Serial', [
            [sg.Text('Port'), sg.Combo(ports, port, key='port', readonly=True, size=(12, 1)),
             sg.Text('Baud rate'), sg.Combo(settings['ser_baud'], settings['ser_baud'][0], key='baud', size=(12, 1))],
            [sg.Text('Data bits'), sg.Combo(list(SERIAL_DATA_BITS), selected_label(SERIAL_DATA_BITS,
                     settings['ser_data_bits']), key='data_bits', readonly=True, size=(3, 1)),
             sg.Text('Parity'), sg.Combo(list(SERIAL_PARITIES), selected_label(SERIAL_PARITIES,
                     settings['ser_parity']), key='parity', readonly=True, size=(6, 1)),
             sg.Text('Stop bits'), sg.Combo(list(SERIAL_STOP_BITS), selected_label(SERIAL_STOP_BITS,
                     settings['ser_stop_bits']), key='stop_bits', readonly=True, size=(4, 1))],
            [sg.Text('Flow control'), sg.Combo(list(SERIAL_FLOW_CONTROL), selected_label(SERIAL_FLOW_CONTROL,
                     settings['ser_flow_control']), key='flow_control', readonly=True, size=(10, 1))],
        ])],
        [sg.Frame('Waveforms', [
            [sg.Text('Y-axis min'), sg.Input(settings['y_range'][0], key='min_y', size=(10, 1)),
             sg.Text('Y-axis max'), sg.Input(settings['y_range'][1], key='max_y', size=(10, 1))],
            [sg.Text('Y-axis label'), sg.Input(settings['y_label_text'], key='y_label', size=(14, 1)),
             sg.Text('Trace names'), sg.Input(settings['curves_name'], key='traces', size=(19, 1))],
        ])],
        [sg.Text('Receive format'),
         sg.Combo(list(RX_MODES), selected_label(RX_MODES, settings['char_format']), key='rx_mode', readonly=True),
         sg.Text('Send line ending'),
         sg.Combo(list(LINE_ENDINGS), selected_label(LINE_ENDINGS, settings['line_break']), key='line_ending',
                  readonly=True)],
        [sg.Push(), sg.Button('Save'), sg.Button('Cancel')],
    ]
    dialog = sg.Window('Settings', layout, modal=True, finalize=True)
    try:
        while True:
            event, values = dialog.read(timeout=1000)
            if event in (sg.WIN_CLOSED, 'Cancel'):
                return settings
            if event == sg.TIMEOUT_EVENT:
                updated_ports = port_names()
                if updated_ports != ports:
                    port = values['port'] if values['port'] in updated_ports else next(iter(updated_ports), '')
                    dialog['port'].update(value=port, values=updated_ports)
                    ports = updated_ports
                continue
            if event != 'Save':
                continue
            try:
                chip = values['chip'].strip()
                speed, baud = int(values['speed']), int(values['baud'])
                if not chip or speed < 1 or baud < 1:
                    raise ValueError('Enter a device name and positive speed and baud rate values.')
                start, size = parse_rtt_range(values['rtt_range'])
                rx_channel = parse_rtt_channel(values['rtt_rx_channel'], 'RX')
                tx_channel = parse_rtt_channel(values['rtt_tx_channel'], 'TX', optional=True)
                limits = [float(values['min_y']), float(values['max_y'])]
                if not all(map(math.isfinite, limits)) or limits[0] >= limits[1]:
                    raise ValueError('Enter an increasing Y-axis range.')
                names = trace_names(values['traces'])
                if len(names) > 3 or len(names) != len(set(names)):
                    raise ValueError('Use up to three distinct trace names separated by &&.')
                updated = dict(settings, hw_sel='1' if values['jlink'] else '2',
                               jk_chip=[chip] + [name for name in settings['jk_chip'] if name != chip],
                               jk_speed=speed, jk_con_reset=values['reset'],
                               rtt_rx_channel=rx_channel, rtt_tx_channel=tx_channel,
                               ser_baud=([baud] + [rate for rate in settings['ser_baud'] if rate != baud])[:10],
                               ser_com=values['port'], ser_data_bits=SERIAL_DATA_BITS[values['data_bits']],
                               ser_parity=SERIAL_PARITIES[values['parity']],
                               ser_stop_bits=SERIAL_STOP_BITS[values['stop_bits']],
                               ser_flow_control=SERIAL_FLOW_CONTROL[values['flow_control']],
                               y_range=limits, y_label_text=values['y_label'],
                               curves_name='&&'.join(names), char_format=RX_MODES[values['rx_mode']],
                               line_break=LINE_ENDINGS[values['line_ending']],
                               rtt_block_address=[hex(start), hex(size)] if start is not None else ['', ''])
                save_settings(path, updated)
            except (ValueError, OSError) as error:
                sg.popup_error(str(error), title='Settings')
                continue
            return updated
    finally:
        dialog.close()


def terminal_layout(settings):
    font = (settings['font'][0], int(settings['font_size']))
    filters = [[
        sg.Input(settings['filter'], key='filter', size=(36, 1)),
        sg.Checkbox('Filter output', default=settings['filter_en'], key='filter_en', enable_events=True),
        sg.Checkbox('Keep matches', default=settings['filter_inverse'], key='filter_inverse', enable_events=True),
    ]]
    return [
        [sg.Button('Connect J-Link', key='connect', size=(17, 1)),
         sg.Button('Enable timestamps', key='timestamp', size=(18, 1)),
         sg.Button('Start capture', key='capture', size=(13, 1)), sg.Button('Save output', key='save'),
         sg.Button('Open logs', key='open_logs'), sg.Push(),
         sg.Button('Settings', key='settings'), sg.Button('Waveforms', key='waveforms')],
        [sg.Button('Filters', key='filters'), sg.pin(sg.Column(filters, key='filter_options', visible=False))],
        [sg.Multiline(key=OUTPUT, size=(106, 24), expand_x=True, expand_y=True, font=font,
                      disabled=True, right_click_menu=['', ['Clear output', 'Follow output']])],
        [sg.Multiline(key='input', size=(80, 3), expand_x=True, font=font),
         sg.Column([[sg.Button('Send', key='send', size=(8, 1), disabled=True)],
                    [sg.Combo(['Text', 'Hex'], 'Text', key='tx_mode', size=(7, 1), readonly=True)]])],
        [sg.Text('History'), sg.Combo(settings['user_input_data'], key='history', readonly=True,
                                     enable_events=True, expand_x=True)],
    ]


def render_output(terminal, segments):
    widget = terminal.Widget
    output = []
    insert_args = []
    known_styles = set(widget.tag_names())
    for color, group in groupby(segments, key=lambda segment: segment[1]):
        text = ''.join(part for part, _ in group)
        if not text:
            continue
        tags = ()
        if color:
            tag = COLOR_STYLE_PREFIX + color
            if tag not in known_styles:
                widget.tag_configure(tag, foreground=color)
                known_styles.add(tag)
            tags = (tag,)
        insert_args.extend((text, tags))
        output.append(text)
    if insert_args:
        follow = widget.yview()[1] >= 0.999
        widget.configure(state='normal')
        try:
            widget.insert('end-1c', *insert_args)
            size, = widget.count('1.0', 'end-1c', 'chars') or (0,)
            if size > MAX_DISPLAY_CHARS:
                widget.delete('1.0', f'1.0 + {size - MAX_DISPLAY_CHARS} chars')
                for tag in known_styles:
                    if tag.startswith(COLOR_STYLE_PREFIX) and not widget.tag_nextrange(tag, '1.0'):
                        widget.tag_delete(tag)
            if follow:
                widget.see('end')
        finally:
            widget.configure(state='disabled')
    return ''.join(output)


def main():
    multiprocessing.freeze_support()
    settings_path = data_dir() / 'config.json'
    log_dir = settings_path.parent / 'logs'
    sg.theme('DarkBlue11')
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=log_dir / 'application.log', level=logging.INFO, encoding='utf-8')
        settings = load_settings(settings_path)
    except (OSError, ValueError) as error:
        sg.popup_error(str(error), title=TITLE)
        return

    messages = Queue()
    active = None
    capture_path = None
    timestamps = False
    filters_open = False
    stream = TerminalStream()
    history_index = -1
    io_lock = threading.Lock()
    stopped = threading.Event()
    waveform.wave_init()
    window = sg.Window(TITLE, terminal_layout(settings), finalize=True, resizable=True)
    window.set_min_size(window.size)
    window['input'].bind('<Up>', '_previous')
    window['input'].bind('<Down>', '_next')
    terminal = window[OUTPUT]

    def receive_loop():
        while not stopped.wait(0.002):
            with io_lock:
                if active is not None and active.hw_is_open():
                    active.hw_read()

    def show_status(message):
        separator = '' if terminal.Widget.index('end-1c').endswith('.0') else '\n'
        render_output(terminal, [(separator + message.rstrip() + '\n', None)])

    def show_received(transport, values, final=False, render=True):
        received = transport.read_output(final=final)
        if settings['char_format'] == 'hex':
            segments = [(received, None)]
        else:
            terms = [term for term in values['filter'].split('&&') if term] if values['filter_en'] else []
            segments = stream.feed(received, terms, values['filter_inverse'], timestamps, final=final)
        display = render_output(terminal, segments) if render else ''.join(text for text, _ in segments)
        if capture_path and display:
            with (log_dir / capture_path).open('a', encoding='utf-8', newline='') as capture:
                capture.write(display)

    def disconnect(values=None):
        nonlocal active, stream, timestamps
        with io_lock:
            transport, active = active, None
        try:
            if transport is not None:
                try:
                    transport.hw_close()
                finally:
                    show_received(transport, values, final=True)
        finally:
            stream = TerminalStream()
            timestamps = False
            window['timestamp'].update('Enable timestamps')
            window['connect'].update('Connect J-Link' if settings['hw_sel'] == '1' else 'Connect serial')
            window['send'].update(disabled=True)

    def connect():
        nonlocal active

        def err_cb(message):
            messages.put(('error', message))

        def warn_cb(message):
            messages.put(('warning', message))

        can_send = True
        if settings['hw_sel'] == '1':
            transport = JLinkTransport(err_cb, warn_cb, char_format=settings['char_format'])
            start, size = parse_rtt_range(' '.join(settings['rtt_block_address']))
            rx_channel = parse_rtt_channel(settings['rtt_rx_channel'], 'RX')
            tx_channel = parse_rtt_channel(settings['rtt_tx_channel'], 'TX', optional=True)
            transport.hw_open(speed=int(settings['jk_speed']), chip=settings['jk_chip'][0],
                              reset_flag=settings['jk_con_reset'], start_address=start, range_size=size,
                              rx_channel=rx_channel, tx_channel=tx_channel)
            can_send = tx_channel is not None
            tx_status = f'TX channel {tx_channel}' if can_send else 'receive-only mode'
            status = f'Connected to J-Link RTT on RX channel {rx_channel} with {tx_status}.'
        else:
            if not settings['ser_com']:
                raise ValueError('Select a serial port in Settings.')
            baud = int(settings['ser_baud'][0])
            transport = SerialTransport(err_cb, warn_cb, char_format=settings['char_format'])
            transport.hw_open(port=settings['ser_com'], baud=baud, data_bits=settings['ser_data_bits'],
                              parity=settings['ser_parity'], stop_bits=settings['ser_stop_bits'],
                              flow_control=settings['ser_flow_control'])
            status = f'Connected to {settings["ser_com"]} at {baud} baud.'
        transport.reg_dlog_M_callback(waveform.wave_data)
        waveform.wave_cmd('wave reset')
        with io_lock:
            active = transport
        window['connect'].update('Disconnect')
        window['send'].update(disabled=not can_send)
        show_status(status)

    disconnect()
    receiver = threading.Thread(target=receive_loop, daemon=True)
    receiver.start()
    last_values = settings
    try:
        while True:
            event, values = window.read(timeout=75)
            if event == sg.WIN_CLOSED:
                break
            last_values = values
            try:
                if event == 'connect':
                    if active is None:
                        connect()
                    else:
                        disconnect(values)
                        show_status('Disconnected.')
                elif event == 'settings':
                    if active is None:
                        settings = open_settings(settings, settings_path)
                        disconnect()
                    else:
                        sg.popup_error('Disconnect before changing connection settings.', title=TITLE)
                elif event == 'filters':
                    filters_open = not filters_open
                    window['filter_options'].update(visible=filters_open)
                elif event in ('filter_en', 'filter_inverse'):
                    for key in ('filter', 'filter_en', 'filter_inverse'):
                        settings[key] = values[key]
                    save_settings(settings_path, settings)
                elif event == 'timestamp':
                    timestamps = not timestamps
                    window['timestamp'].update('Disable timestamps' if timestamps else 'Enable timestamps')
                elif event == 'capture':
                    if capture_path is None:
                        capture_path = datetime.now().strftime('capture-%Y%m%d-%H%M%S-%f.txt')
                        window['capture'].update('Stop capture')
                    else:
                        capture_path = None
                        window['capture'].update('Start capture')
                elif event == 'save':
                    text = terminal.Widget.get('1.0', 'end-1c')
                    if not text:
                        sg.popup('There is no output to save.', title=TITLE)
                    else:
                        path = log_dir / datetime.now().strftime('output-%Y%m%d-%H%M%S-%f.txt')
                        path.write_text(text, encoding='utf-8', newline='')
                        os.startfile(path)
                elif event == 'open_logs':
                    os.startfile(log_dir)
                elif event == 'Clear output':
                    terminal.update('')
                    for tag in terminal.Widget.tag_names():
                        if tag.startswith(COLOR_STYLE_PREFIX):
                            terminal.Widget.tag_delete(tag)
                elif event == 'Follow output':
                    terminal.Widget.see('end')
                elif event == 'send':
                    if active is None:
                        raise ValueError('Connect to a device before sending data.')
                    text = values['input']
                    payload = parse_tx(text, values['tx_mode'], settings['line_break'])
                    if payload:
                        with io_lock:
                            sent = active.hw_write(payload)
                        if sent != len(payload):
                            raise RuntimeError(f'The connection accepted {sent} of {len(payload)} bytes.')
                        history = [text] + [item for item in settings['user_input_data'] if item and item != text]
                        settings['user_input_data'] = history[:30]
                        save_settings(settings_path, settings)
                        window['history'].update(text, values=settings['user_input_data'])
                        history_index = -1
                elif event == 'history':
                    window['input'].update(values['history'])
                elif event in ('input_previous', 'input_next'):
                    history = settings['user_input_data']
                    if history:
                        delta = 1 if event == 'input_previous' else -1
                        history_index = (history_index + delta) % len(history)
                        window['input'].update(history[history_index])
                elif event == 'waveforms':
                    names = trace_names(settings['curves_name'])
                    if active is None or not names:
                        raise ValueError('Connect a device and configure at least one trace name in Settings.')
                    if settings['char_format'] == 'hex':
                        raise ValueError('Select a text receive format in Settings to plot telemetry.')
                    waveform.startup_wave(settings['y_range'], settings['y_label_text'], names)

                while True:
                    try:
                        level, message = messages.get_nowait()
                    except Empty:
                        break
                    if level == 'error' and active is not None:
                        disconnect(values)
                    show_status(message)

                if active is not None:
                    show_received(active, values)
            except (OSError, ValueError, RuntimeError) as error:
                LOGGER.info('Terminal operation failed: %s', type(error).__name__)
                sg.popup_error(str(error), title=TITLE)
    finally:
        stopped.set()
        receiver.join()
        try:
            if active is not None:
                try:
                    active.hw_close()
                finally:
                    if capture_path:
                        show_received(active, last_values, final=True, render=False)
        except (OSError, RuntimeError) as error:
            LOGGER.info('Terminal shutdown failed: %s', type(error).__name__)
        finally:
            window.close()
