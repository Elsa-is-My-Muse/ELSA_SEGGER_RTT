"""Own each connection, receive pipeline, send queue, and capture in one worker."""

import logging
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic

from .capture import CaptureWriter
from .commands import MAX_SEND_BYTES, parse_rtt_range
from .demo import DemoTransport
from .jlink import JLinkTransport
from .serial_port import SerialTransport
from .stream import TerminalStream


LOGGER = logging.getLogger(__name__)
MAX_PENDING_CHARS = 500_000
MAX_PENDING_SEGMENTS = 4096
MAX_PENDING_SAMPLES = 32_768
MAX_PENDING_JOBS = 32
MAX_PENDING_BYTES = 2 * MAX_SEND_BYTES
WRITE_CHUNK_BYTES = 4096
SEND_STALL_S = 3.0


@dataclass(frozen=True)
class DisplayOptions:
    terms: tuple = ()
    keep_matches: bool = False
    timestamps: bool = False
    tx_echo: bool = False

    @classmethod
    def from_settings(cls, settings):
        terms = tuple(term for term in settings['filter'].split('&&') if term) if settings['filter_en'] else ()
        return cls(terms, settings['filter_inverse'], settings['timestamps'], settings['tx_echo'])


@dataclass
class SendJob:
    payload: bytes
    label: str
    offset: int = 0
    deadline: float = 0.0


@dataclass
class RepeatCommand:
    payload: bytes
    label: str
    interval: float
    next_due: float


@dataclass(frozen=True)
class SessionUpdate:
    phase: str
    rx_bytes: int
    tx_bytes: int
    pending_jobs: int
    repeat_active: bool
    recording: bool
    recording_requested: bool
    capture_path: Path | None
    writable: bool
    channels: tuple
    segments: tuple
    samples: tuple
    messages: tuple
    dropped_chars: int
    dropped_samples: int


def make_transport(settings, err_cb, warn_cb, cancelled):
    options = dict(char_format=settings['char_format'], telemetry_format=settings['telemetry_format'],
                   escaped_newlines=settings['rx_escaped_newlines'])
    if settings['hw_sel'] == '1':
        address, size = parse_rtt_range(' '.join(settings['rtt_block_address']))
        transport = JLinkTransport(err_cb, warn_cb, **options)
        return transport, dict(speed=settings['jk_speed'], chip=settings['jk_chip'][0],
                               reset_flag=settings['jk_con_reset'], start_address=address, range_size=size,
                               rx_channel=settings['rtt_rx_channel'], tx_channel=settings['rtt_tx_channel'],
                               probe_serial=int(settings['jk_probe_serial']) if settings['jk_probe_serial'] else None,
                               interface=settings['jk_interface'], cancelled=cancelled)
    if settings['hw_sel'] == '2':
        transport = SerialTransport(err_cb, warn_cb, **options)
        return transport, dict(port=settings['ser_com'], baud=settings['ser_baud'][0],
                               data_bits=settings['ser_data_bits'], parity=settings['ser_parity'],
                               stop_bits=settings['ser_stop_bits'], flow_control=settings['ser_flow_control'],
                               dtr=settings['ser_dtr'], rts=settings['ser_rts'])
    return DemoTransport(err_cb, warn_cb, **options), {}


class SessionWorker(Thread):
    def __init__(self, settings, capture_directory, factory=make_transport):
        super().__init__(name='connection-worker')
        self._settings = settings.copy()
        self._directory = capture_directory
        self._factory = factory
        self._lock = Lock()
        self._stop_requested = Event()
        self._wake = Event()
        self._phase = 'connecting'
        self._display = DisplayOptions.from_settings(settings)
        self._formatter = TerminalStream()
        self._transport = None
        self._read_error = None
        self._session_start = monotonic()
        self._writable = settings['hw_sel'] != '1' or settings['rtt_tx_channel'] is not None
        self._channels = ()
        self._rx_bytes = self._tx_bytes = 0
        self._jobs = deque()
        self._active = None
        self._queued_bytes = 0
        self._repeat = None
        self._cancel_sends = False
        self._record_requested = False
        self._capture = None
        self._capture_path = None
        self._segments = deque()
        self._pending_chars = 0
        self._samples = deque(maxlen=MAX_PENDING_SAMPLES)
        self._messages = deque(maxlen=128)
        self._dropped_chars = self._dropped_samples = 0

    def request_stop(self):
        self._stop_requested.set()
        with self._lock:
            if self._phase in ('connecting', 'connected'):
                self._phase = 'stopping'
        self._wake.set()

    def set_display(self, options):
        with self._lock:
            self._display = options

    def _check_send(self, payload):
        if self._phase != 'connected' or not self._writable:
            raise RuntimeError('Connect a device with a TX channel before sending.')
        if not 0 < len(payload) <= MAX_SEND_BYTES:
            raise ValueError('Send between 1 byte and 1 MiB.')

    def enqueue(self, payload, label='Command'):
        payload = bytes(payload)
        with self._lock:
            self._check_send(payload)
            if (len(self._jobs) + bool(self._active) >= MAX_PENDING_JOBS
                    or self._queued_bytes + len(payload) > MAX_PENDING_BYTES):
                raise RuntimeError('The send queue is full. Wait or cancel pending sends.')
            self._jobs.append(SendJob(payload, label))
            self._queued_bytes += len(payload)
        self._wake.set()

    def start_repeat(self, payload, interval_ms, label='Repeated command'):
        payload = bytes(payload)
        with self._lock:
            self._check_send(payload)
            if not 50 <= interval_ms <= 600_000:
                raise ValueError('Select a repeat interval between 50 and 600000 ms.')
            self._repeat = RepeatCommand(payload, label, interval_ms / 1000, monotonic())
        self._wake.set()

    def stop_repeat(self):
        with self._lock:
            self._repeat = None
        self._wake.set()

    def cancel_sends(self):
        with self._lock:
            self._repeat = None
            self._cancel_sends = True
        self._wake.set()

    def set_recording(self, enabled):
        with self._lock:
            if enabled and self._phase != 'connected':
                raise RuntimeError('Connect a device before recording.')
            self._record_requested = enabled
        self._wake.set()

    def drain(self):
        """Return a bounded snapshot without making the UI wait for hardware I/O."""
        with self._lock:
            result = SessionUpdate(
                self._phase, self._rx_bytes, self._tx_bytes, len(self._jobs) + bool(self._active),
                self._repeat is not None, self._capture_path is not None, self._record_requested,
                self._capture_path, self._writable, self._channels, tuple(self._segments),
                tuple(self._samples), tuple(self._messages), self._dropped_chars,
                self._dropped_samples,
            )
            self._segments.clear()
            self._samples.clear()
            self._messages.clear()
            self._pending_chars = 0
            self._dropped_chars = self._dropped_samples = 0
            return result

    def _message(self, level, message):
        with self._lock:
            self._messages.append((level, message))
        getattr(LOGGER, level)(message)

    def _on_read_error(self, message):
        self._read_error = message

    def _on_sample(self, values):
        sample = (monotonic() - self._session_start, tuple(values))
        with self._lock:
            if len(self._samples) == self._samples.maxlen:
                self._dropped_samples += 1
            self._samples.append(sample)

    def _publish(self, segments):
        runs = []
        parts = []
        color = None
        for text, next_color in segments:
            if text == '\n' and parts:
                next_color = color
            if parts and color != next_color:
                runs.append((''.join(parts), color))
                parts = []
            color = next_color
            parts.append(text)
        if parts:
            runs.append((''.join(parts), color))
        with self._lock:
            for text, color in runs:
                if len(text) > MAX_PENDING_CHARS:
                    self._dropped_chars += len(text) - MAX_PENDING_CHARS
                    text = text[-MAX_PENDING_CHARS:]
                if self._segments and self._segments[-1][1] == color:
                    previous, _ = self._segments[-1]
                    if len(previous) + len(text) <= 65_536:
                        self._segments.pop()
                        self._pending_chars -= len(previous)
                        text = previous + text
                self._segments.append((text, color))
                self._pending_chars += len(text)
                while self._pending_chars > MAX_PENDING_CHARS or len(self._segments) > MAX_PENDING_SEGMENTS:
                    removed, _ = self._segments.popleft()
                    self._pending_chars -= len(removed)
                    self._dropped_chars += len(removed)

    def _receive(self, final=False):
        raw = b'' if final else self._transport.hw_read()
        text = self._transport.read_output(final=final)
        with self._lock:
            self._rx_bytes += len(raw)
            options = self._display
        if self._capture is not None:
            try:
                self._capture.write(raw, text, options.timestamps)
            except OSError as error:
                self._recording_error(error)
        if text or final:
            self._publish(self._formatter.feed(text, options.terms, options.keep_matches,
                                                options.timestamps, final=final))
        return bool(raw)

    def _recording_error(self, error):
        self._message('error', f'Recording failed: {error}')
        with self._lock:
            self._record_requested = False
        self._close_capture()

    def _close_capture(self):
        capture, self._capture = self._capture, None
        if capture is not None:
            try:
                capture.close()
            except OSError as error:
                self._message('error', f'Could not finish recording: {error}')
        with self._lock:
            self._capture_path = None

    def _sync_capture(self):
        with self._lock:
            requested = self._record_requested
        if requested and self._capture is None:
            try:
                self._capture = CaptureWriter(self._directory)
                with self._lock:
                    self._capture_path = self._capture.raw_path
                self._message('info', f'Recording started: {self._capture.raw_path.name}')
            except OSError as error:
                self._recording_error(error)
        elif not requested and self._capture is not None:
            self._close_capture()
            self._message('info', 'Recording stopped.')

    def _discard_sends(self):
        """Called with the lock held after any in-flight driver call has returned."""
        self._active = None
        self._jobs.clear()
        self._queued_bytes = 0
        self._repeat = None
        self._cancel_sends = False

    def _send_step(self):
        now = monotonic()
        cancelled = False
        with self._lock:
            if self._cancel_sends:
                self._discard_sends()
                cancelled = True
            if self._repeat and now >= self._repeat.next_due:
                if not self._jobs and self._active is None:
                    self._jobs.append(SendJob(self._repeat.payload, self._repeat.label))
                    self._queued_bytes += len(self._repeat.payload)
                    self._repeat.next_due = now + self._repeat.interval
            if self._active is None and self._jobs:
                self._active = self._jobs.popleft()
                self._active.deadline = now + SEND_STALL_S
            job = self._active
        if cancelled:
            self._message('info', 'Pending sends cancelled. Bytes already accepted remain transmitted.')
        if job is None or self._stop_requested.is_set():
            return False
        chunk = job.payload[job.offset:job.offset + WRITE_CHUNK_BYTES]
        try:
            written = self._transport.hw_write(chunk)
            if type(written) is not int or not 0 <= written <= len(chunk):
                raise RuntimeError('The driver returned an invalid write count.')
        except (OSError, RuntimeError, ValueError) as error:
            with self._lock:
                self._discard_sends()
            raise RuntimeError(f'{job.label}: send failed after {job.offset:,} confirmed bytes. {error}') from error
        with self._lock:
            job.offset += written
            self._tx_bytes += written
            self._queued_bytes -= written
            if written:
                job.deadline = monotonic() + SEND_STALL_S
            completed = job.offset == len(job.payload)
            echo = self._display.tx_echo
            if completed:
                self._active = None
            stalled = not written and monotonic() >= job.deadline
            if stalled:
                self._discard_sends()
        if completed and echo:
            preview = repr(job.payload[:160])[2:-1]
            suffix = '...' if len(job.payload) > 160 else ''
            self._publish(((f'\n[TX {len(job.payload):,} B] {preview}{suffix}\n', '#80A9FC'),))
        if stalled:
            self._message('error', f'{job.label}: send stalled after {job.offset:,}/{len(job.payload):,} bytes. '
                          'Pending sends and repeat stopped.')
        return bool(written)

    def run(self):
        failed = False
        try:
            self._transport, options = self._factory(self._settings, self._on_read_error,
                                                     lambda message: self._message('warning', message),
                                                     self._stop_requested.is_set)
            self._transport.reg_dlog_M_callback(self._on_sample)
            self._transport.hw_open(**options)
            if self._stop_requested.is_set():
                return
            channels = self._transport.channel_info() if hasattr(self._transport, 'channel_info') else ()
            with self._lock:
                if self._stop_requested.is_set():
                    return
                self._channels = channels
                self._session_start = monotonic()
                self._phase = 'connected'
            self._message('info', 'Connected.')
            while not self._stop_requested.is_set():
                self._sync_capture()
                received = self._receive()
                if self._read_error is not None:
                    raise RuntimeError(self._read_error)
                sent = self._send_step()
                self._wake.wait(0.001 if received or sent else 0.01)
                self._wake.clear()
        except Exception as error:
            if not self._stop_requested.is_set():
                failed = True
                self._message('error', str(error))
                LOGGER.debug('Connection worker failed.', exc_info=True)
        finally:
            if self._transport is not None:
                try:
                    try:
                        self._receive(final=True)
                    finally:
                        self._transport.hw_close()
                except Exception as error:
                    failed = True
                    self._message('error', f'Connection cleanup failed: {error}')
            self._close_capture()
            with self._lock:
                self._discard_sends()
                self._record_requested = False
                self._phase = 'failed' if failed else 'disconnected'
            if not failed:
                self._message('info', 'Disconnected.')
