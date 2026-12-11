"""Thread ownership, partial sends, recording, and cancellation regressions."""

import logging
import unittest
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic, sleep
from unittest.mock import patch

from elsa_segger_rtt.session import SessionWorker
from elsa_segger_rtt.settings import default_settings
from elsa_segger_rtt.transport import Transport


class FakeTransport(Transport):
    def __init__(self, err_cb, warn_cb, **options):
        super().__init__(err_cb, warn_cb, **options)
        self.rx = Queue()
        self.accepted = bytearray()
        self.writes = []
        self.limit = 3
        self.owner = None
        self.closed = Event()
        self.fail_after = None

    def hw_open(self):
        self.owner = get_ident()

    def _check_owner(self):
        if self.owner != get_ident():
            raise RuntimeError('Hardware accessed outside its owning thread.')

    def hw_close(self):
        self._check_owner()
        self.closed.set()

    def hw_write(self, data):
        self._check_owner()
        self.writes.append(bytes(data))
        if self.fail_after is not None and len(self.accepted) >= self.fail_after:
            raise RuntimeError('Write timeout with unknown progress.')
        chunk = data[:self.limit]
        self.accepted.extend(chunk)
        return len(chunk)

    def _read_bytes(self):
        self._check_owner()
        try:
            data = self.rx.get_nowait()
        except Empty:
            return b''
        if isinstance(data, Exception):
            raise data
        return data


class SessionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.settings = default_settings()
        self.settings.update(hw_sel='2', char_format='utf-8')
        self.transport = None
        self.worker = None
        self.messages = []
        self.segments = []
        self.samples = []
        self.addCleanup(self.stop)

    def factory(self, settings, err_cb, warn_cb, cancelled):
        self.transport = FakeTransport(err_cb, warn_cb, char_format=settings['char_format'])
        return self.transport, {}

    def start(self, factory=None, directory=None):
        self.worker = SessionWorker(self.settings, directory or self.directory, factory or self.factory)
        self.worker.start()
        self.wait_for(lambda update: update.phase == 'connected')

    def wait_for(self, predicate, timeout=3):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            update = self.worker.drain()
            self.messages.extend(update.messages)
            self.segments.extend(update.segments)
            self.samples.extend(update.samples)
            if predicate(update):
                return update
            sleep(0.005)
        self.fail('Worker did not reach the expected state.')

    def stop(self):
        if self.worker is not None:
            self.worker.request_stop()
            self.worker.join(4)
            self.assertFalse(self.worker.is_alive())
            self.wait_for(lambda update: update.phase in ('failed', 'disconnected'))

    def test_partial_writes_advance_only_the_accepted_bytes(self):
        self.start()
        payload = b'0123456789'
        self.worker.enqueue(payload)
        self.worker.enqueue(b'next')
        update = self.wait_for(lambda update: update.tx_bytes == 14 and update.pending_jobs == 0)
        self.assertEqual(bytes(self.transport.accepted), payload + b'next')
        self.assertEqual(self.transport.writes, [b'0123456789', b'3456789', b'6789', b'9', b'next', b't'])
        self.assertEqual(update.phase, 'connected')
        self.stop()
        self.assertTrue(self.transport.closed.is_set())

    def test_repeat_has_no_backlog_and_stops(self):
        self.start()
        self.worker.start_repeat(b'abc', 50)
        self.wait_for(lambda update: update.tx_bytes >= 9)
        self.worker.stop_repeat()
        stopped = self.wait_for(lambda update: not update.repeat_active and update.pending_jobs == 0)
        sleep(0.13)
        self.assertEqual(self.worker.drain().tx_bytes, stopped.tx_bytes)
        self.assertEqual(bytes(self.transport.accepted), b'abc' * (stopped.tx_bytes // 3))

    def test_stalled_send_stops_repetition_without_disconnecting(self):
        with patch('elsa_segger_rtt.session.SEND_STALL_S', 0.04), self.assertLogs(level=logging.ERROR):
            self.start()
            self.transport.limit = 0
            self.worker.start_repeat(b'blocked', 50)
            update = self.wait_for(lambda update: any('send stalled' in message for _, message in update.messages))
            self.assertFalse(update.repeat_active)
            self.assertEqual(update.pending_jobs, 0)
            self.assertEqual(update.tx_bytes, 0)
            self.assertEqual(update.phase, 'connected')

    def test_cancel_pending_sends_clears_queue(self):
        self.start()
        self.transport.limit = 0
        self.worker.enqueue(b'blocked')
        self.worker.enqueue(b'queued')
        self.wait_for(lambda update: update.pending_jobs == 2)
        self.worker.cancel_sends()
        self.wait_for(lambda update: update.pending_jobs == 0)
        self.transport.limit = 3
        self.worker.enqueue(b'new')
        self.wait_for(lambda update: update.tx_bytes == 3)
        self.assertEqual(bytes(self.transport.accepted), b'new')

    def test_unknown_progress_is_never_retried(self):
        self.start()
        self.transport.fail_after = 3
        with self.assertLogs(level=logging.ERROR):
            self.worker.enqueue(b'abcdef')
            update = self.wait_for(lambda update: update.phase == 'failed')
        self.assertEqual(update.tx_bytes, 3)
        self.assertEqual(update.pending_jobs, 0)
        self.assertEqual(self.transport.writes, [b'abcdef', b'def'])
        self.assertTrue(self.transport.closed.is_set())

    def test_capture_keeps_exact_bytes_and_ignores_display_filter(self):
        self.settings.update(filter='hidden', filter_en=True, filter_inverse=False)
        self.start()
        self.worker.set_recording(True)
        update = self.wait_for(lambda update: update.recording)
        raw_path = update.capture_path
        chunks = [b'\x1b[31mhidden\x1b[0m\r', b'\nvisible caf\xc3', b'\xa9\n', b'last \xe2']
        for chunk in chunks:
            self.transport.rx.put(chunk)
        self.wait_for(lambda update: update.rx_bytes == sum(map(len, chunks)))
        self.stop()
        self.assertEqual(raw_path.read_bytes(), b''.join(chunks))
        self.assertEqual(raw_path.with_suffix('.txt').read_text(encoding='utf-8'), 'hidden\nvisible caf\u00e9\nlast \ufffd')
        display = ''.join(text for text, _ in self.segments)
        self.assertNotIn('hidden', display)
        self.assertIn('visible caf\u00e9', display)

    def test_recording_failure_keeps_connection_open(self):
        invalid = self.directory / 'not-a-directory'
        invalid.write_text('test', encoding='utf-8')
        self.start(directory=invalid)
        with self.assertLogs(level=logging.ERROR):
            self.worker.set_recording(True)
            update = self.wait_for(lambda update: any('Recording failed' in text for _, text in update.messages))
        self.assertEqual(update.phase, 'connected')
        self.assertFalse(update.recording)
        self.assertFalse(update.recording_requested)

    def test_receive_failure_preserves_pending_output(self):
        self.start()
        self.transport.rx.put(b'last BDS')
        with self.assertLogs(level=logging.ERROR):
            self.transport.rx.put(OSError('Device removed.'))
            self.wait_for(lambda update: update.phase == 'failed')
        self.assertEqual(''.join(text for text, _ in self.segments), 'last BDS')
        self.assertTrue(self.transport.closed.is_set())

    def test_connect_cancellation_closes_transport(self):
        entered = Event()

        def factory(settings, err_cb, warn_cb, cancelled):
            transport = FakeTransport(err_cb, warn_cb)
            self.transport = transport

            def open_until_cancelled():
                transport.owner = get_ident()
                entered.set()
                while not cancelled():
                    sleep(0.005)
                raise RuntimeError('Connection cancelled.')

            transport.hw_open = open_until_cancelled
            return transport, {}

        self.worker = SessionWorker(self.settings, self.directory, factory)
        self.worker.start()
        self.assertTrue(entered.wait(1))
        self.stop()
        self.assertTrue(self.transport.closed.is_set())
        self.assertEqual(self.worker.drain().phase, 'disconnected')

    def test_output_and_sample_mailboxes_are_bounded(self):
        with patch('elsa_segger_rtt.session.MAX_PENDING_CHARS', 10), \
                patch('elsa_segger_rtt.session.MAX_PENDING_SAMPLES', 2):
            worker = SessionWorker(self.settings, self.directory)
            worker._publish((('a' * 10, None),))
            worker._publish((('latest', '#FFFFFF'),))
            for value in range(4):
                worker._on_sample([value])
            update = worker.drain()
        self.assertEqual(update.segments, (('latest', '#FFFFFF'),))
        self.assertEqual(update.dropped_chars, 10)
        self.assertEqual([sample[1] for sample in update.samples], [(2,), (3,)])
        self.assertEqual(update.dropped_samples, 2)
