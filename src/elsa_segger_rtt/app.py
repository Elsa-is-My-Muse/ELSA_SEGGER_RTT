"""Desktop terminal and settings dialog."""

import logging
import math
import multiprocessing
import os
import re
import threading
from datetime import datetime
from queue import Empty, Queue

import PySimpleGUI as sg

from . import waveform
from .jlink import JLinkTransport
from .serial_port import SerialTransport, port_names
from .settings import data_dir, load_settings, save_settings


TITLE = 'ELSA_SEGGER_RTT'
OUTPUT = 'output' + sg.WRITE_ONLY_KEY
RX_MODES = {'ASCII': 'asc', 'UTF-8': 'utf-8', 'Hex': 'hex'}
LINE_ENDINGS = {'None': '', 'LF': '\n', 'CRLF': '\r\n'}
COLOR_TAG = re.compile(r'BDSCOL\((\d{1,8})\)', re.IGNORECASE)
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
    return start, size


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
    layout = [
        [sg.Radio('J-Link', 'transport', key='jlink', default=settings['hw_sel'] == '1'),
         sg.Radio('Serial', 'transport', key='serial', default=settings['hw_sel'] == '2')],
        [sg.Frame('J-Link', [
            [sg.Text('Device'), sg.Combo(settings['jk_chip'], settings['jk_chip'][0], key='chip', size=(25, 1)),
             sg.Text('SWD speed (kHz)'), sg.Input(settings['jk_speed'], key='speed', size=(8, 1))],
            [sg.Checkbox('Reset on connect', default=settings['jk_con_reset'], key='reset')],
            [sg.Text('RTT address and search size'), sg.Input(rtt_range, key='rtt_range', size=(25, 1))],
        ])],
        [sg.Frame('Serial', [[
            sg.Text('Port'), sg.Combo(ports, port, key='port', readonly=True, size=(12, 1)),
            sg.Text('Baud rate'), sg.Combo(settings['ser_baud'], settings['ser_baud'][0], key='baud', size=(12, 1)),
        ]])],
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
                limits = [float(values['min_y']), float(values['max_y'])]
                if not all(map(math.isfinite, limits)) or limits[0] >= limits[1]:
                    raise ValueError('Enter an increasing Y-axis range.')
                names = trace_names(values['traces'])
                if len(names) > 3 or len(names) != len(set(names)):
                    raise ValueError('Use up to three distinct trace names separated by &&.')
                updated = dict(settings, hw_sel='1' if values['jlink'] else '2',
                               jk_chip=[chip] + [name for name in settings['jk_chip'] if name != chip],
                               jk_speed=speed, jk_con_reset=values['reset'],
                               ser_baud=([baud] + [rate for rate in settings['ser_baud'] if rate != baud])[:10],
                               ser_com=values['port'], y_range=limits, y_label_text=values['y_label'],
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
                      right_click_menu=['', ['Clear output', 'Follow output']])],
        [sg.Multiline(key='input', size=(80, 3), expand_x=True, font=font),
         sg.Column([[sg.Button('Send', key='send', size=(8, 1))],
                    [sg.Combo(['Text', 'Hex'], 'Text', key='tx_mode', size=(7, 1), readonly=True)]])],
        [sg.Text('History'), sg.Combo(settings['user_input_data'], key='history', readonly=True,
                                     enable_events=True, expand_x=True)],
    ]


def filter_lines(text, remainder, terms, keep_matches):
    complete, separator, remainder = (remainder + text).rpartition('\n')
    if not separator:
        return [], remainder
    lines = [line + "\n" for line in complete.split("\n")]
    if not terms:
        return lines, remainder
    return [line for line in lines if any(term in line for term in terms) == keep_matches], remainder


def render_lines(terminal, lines):
    output = []
    at_bottom = terminal.Widget.yview()[1] >= 0.999
    for line in lines:
        color = COLOR_TAG.search(line)
        text = COLOR_TAG.sub('', line)
        display_color = f'#{int(color.group(1)) & 0xFFFFFF:06X}' if color else None
        terminal.print(text, end='', text_color=display_color, autoscroll=at_bottom)
        output.append(text)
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
    remainder = ''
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

    def disconnect():
        nonlocal active, timestamps, remainder
        with io_lock:
            if active is not None:
                active.hw_close()
                active = None
        remainder = ''
        timestamps = False
        window['timestamp'].update('Enable timestamps')
        window['connect'].update('Connect J-Link' if settings['hw_sel'] == '1' else 'Connect serial')

    def connect():
        nonlocal active
        def err_cb(message):
            messages.put(('error', message))

        def warn_cb(message):
            messages.put(('warning', message))

        if settings['hw_sel'] == '1':
            transport = JLinkTransport(err_cb, warn_cb, char_format=settings['char_format'])
            start, size = parse_rtt_range(' '.join(settings['rtt_block_address']))
            transport.hw_open(speed=int(settings['jk_speed']), chip=settings['jk_chip'][0],
                              reset_flag=settings['jk_con_reset'], start_address=start, range_size=size)
        else:
            if not settings['ser_com']:
                raise ValueError('Select a serial port in Settings.')
            transport = SerialTransport(err_cb, warn_cb, char_format=settings['char_format'])
            transport.hw_open(port=settings['ser_com'], baud=int(settings['ser_baud'][0]))
        if not transport.hw_is_open():
            transport.hw_close()
            raise RuntimeError('The connection could not be opened.')
        if timestamps:
            transport.open_timestamp()
        transport.reg_dlog_M_callback(waveform.wave_data)
        with io_lock:
            active = transport
        waveform.wave_cmd('wave reset')
        window['connect'].update('Disconnect')
        terminal.print('Connected.')

    disconnect()
    receiver = threading.Thread(target=receive_loop, daemon=True)
    receiver.start()
    try:
        while True:
            event, values = window.read(timeout=75)
            if event == sg.WIN_CLOSED:
                break
            try:
                if event == 'connect':
                    if active is None:
                        connect()
                    else:
                        disconnect()
                        terminal.print('Disconnected.')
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
                    with io_lock:
                        if active is not None:
                            if timestamps:
                                active.open_timestamp()
                            else:
                                active.close_timestamp()
                    window['timestamp'].update('Disable timestamps' if timestamps else 'Enable timestamps')
                elif event == 'capture':
                    if capture_path is None:
                        capture_path = datetime.now().strftime('capture-%Y%m%d-%H%M%S-%f.txt')
                        window['capture'].update('Stop capture')
                    else:
                        capture_path = None
                        window['capture'].update('Start capture')
                elif event == 'save':
                    text = terminal.get().strip('\n')
                    if not text:
                        sg.popup('There is no output to save.', title=TITLE)
                    else:
                        path = log_dir / datetime.now().strftime('output-%Y%m%d-%H%M%S-%f.txt')
                        path.write_text(text + '\n', encoding='utf-8')
                        os.startfile(path)
                elif event == 'open_logs':
                    os.startfile(log_dir)
                elif event == 'Clear output':
                    terminal.update('')
                elif event == 'Follow output':
                    terminal.Widget.see('end')
                elif event == 'send':
                    if active is None:
                        raise ValueError('Connect to a device before sending data.')
                    text = values['input']
                    payload = parse_tx(text, values['tx_mode'], settings['line_break'])
                    if payload:
                        with io_lock:
                            active.hw_write(list(payload))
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
                    waveform.startup_wave(settings['y_range'], settings['y_label_text'], names)

                while True:
                    try:
                        level, message = messages.get_nowait()
                    except Empty:
                        break
                    terminal.print(message.rstrip())
                    if level == 'error' and active is not None:
                        disconnect()

                if active is not None:
                    received = []
                    active.read_data_queue(received)
                    if not received:
                        continue
                    if settings['char_format'] == 'hex':
                        lines = received
                    else:
                        terms = [term for term in values['filter'].split('&&') if term] if values['filter_en'] else []
                        lines, remainder = filter_lines(''.join(received), remainder, terms, values['filter_inverse'])
                    display = render_lines(terminal, lines)
                    if capture_path and display:
                        with (log_dir / capture_path).open('a', encoding='utf-8') as stream:
                            stream.write(display)
            except (OSError, ValueError, RuntimeError) as error:
                LOGGER.info('Terminal operation failed: %s', type(error).__name__)
                sg.popup_error(str(error), title=TITLE)
    finally:
        stopped.set()
        receiver.join()
        if active is not None:
            active.hw_close()
        window.close()
