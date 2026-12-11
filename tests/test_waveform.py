"""Waveform ring ordering, retention, selected-region statistics, and CSV data."""

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from elsa_segger_rtt.waveform import SampleBuffer, region_data, trace_statistics, write_waveform_csv


class WaveformTests(unittest.TestCase):
    def test_ring_wraps_and_discards_old_time_ranges(self):
        buffer = SampleBuffer(capacity=3, history_s=5)
        buffer.extend([(0, [0]), (1, [1]), (2, [2]), (3, [3])])
        np.testing.assert_array_equal(buffer.snapshot()[:, 0], [1, 2, 3])
        buffer.extend([(10, [10, -3])])
        data = buffer.snapshot()
        self.assertEqual(len(buffer), 1)
        np.testing.assert_array_equal(data[0, :3], [10, 10, -3])
        self.assertTrue(np.isnan(data[0, 3:]).all())
        buffer.clear()
        self.assertEqual(len(buffer), 0)

    def test_region_statistics_and_missing_values(self):
        buffer = SampleBuffer(capacity=8)
        buffer.extend([(0, [2, 5]), (1, [-3]), (2, [3, 7]), (3, [10])])
        data = region_data(buffer.snapshot(), 1, 2)
        self.assertEqual(trace_statistics(data[:, 1]), (2, -3.0, 3.0, 0.0, 6.0, 3.0))
        self.assertEqual(trace_statistics(data[:, 2]), (1, 7.0, 7.0, 7.0, 0.0, 7.0))
        self.assertIsNone(trace_statistics(data[:, 3]))

    def test_csv_preserves_trace_order_and_blank_missing_values(self):
        buffer = SampleBuffer(capacity=2)
        buffer.extend([(0, [1.5, -2]), (0.25, [3])])
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'samples.csv'
            write_waveform_csv(path, ['A', 'B'], buffer.snapshot())
            with path.open(encoding='utf-8', newline='') as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(rows, [['time_s', 'A', 'B'], ['0.000000', '1.5', '-2'], ['0.250000', '3', '']])
