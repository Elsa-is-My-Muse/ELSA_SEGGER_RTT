"""Integrated Qt telemetry plots with bounded history, statistics, and CSV export."""

import csv
import os
from datetime import datetime
from pathlib import Path
from time import monotonic

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

os.environ['PYQTGRAPH_QT_LIB'] = 'PySide6'
import pyqtgraph as pg

from .commands import trace_names


MAX_TRACES = 8
MAX_SAMPLES = 100_000
MAX_HISTORY_S = 360
TRACE_COLORS = ('#68D5E8', '#F2BD6B', '#AC93F5', '#6DD6A1', '#F18C8C', '#89ACFF', '#F3A7DC', '#C6D5DE')


class SampleBuffer:
    """A chronological ring of timestamps and up to eight numeric values."""

    def __init__(self, capacity=MAX_SAMPLES, history_s=MAX_HISTORY_S):
        self.capacity = capacity
        self.history_s = history_s
        self._data = np.empty((capacity, MAX_TRACES + 1), dtype=np.float64)
        self.clear()

    def clear(self):
        self._start = 0
        self._count = 0

    def __len__(self):
        return self._count

    def extend(self, rows):
        for timestamp, values in rows:
            end = (self._start + self._count) % self.capacity
            row = self._data[end]
            row.fill(np.nan)
            row[0] = timestamp
            count = min(len(values), MAX_TRACES)
            row[1:count + 1] = values[:count]
            if self._count == self.capacity:
                self._start = (self._start + 1) % self.capacity
            else:
                self._count += 1
            while self._count and self._data[self._start, 0] < timestamp - self.history_s:
                self._start = (self._start + 1) % self.capacity
                self._count -= 1

    def snapshot(self):
        if not self._count:
            return np.empty((0, MAX_TRACES + 1), dtype=np.float64)
        end = self._start + self._count
        if end <= self.capacity:
            return self._data[self._start:end].copy()
        return np.concatenate((self._data[self._start:], self._data[:end - self.capacity]))


def region_data(data, lower, upper):
    start = np.searchsorted(data[:, 0], min(lower, upper), side='left')
    end = np.searchsorted(data[:, 0], max(lower, upper), side='right')
    return data[start:end]


def trace_statistics(values):
    finite = values[np.isfinite(values)]
    if not len(finite):
        return None
    low, high = float(np.min(finite)), float(np.max(finite))
    return len(finite), low, high, float(np.mean(finite)), high - low, float(np.sqrt(np.mean(finite ** 2)))


def write_waveform_csv(path, names, data):
    with path.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(('time_s', *names))
        for row in data:
            writer.writerow((f'{row[0]:.6f}', *(f'{value:.12g}' if np.isfinite(value) else ''
                                               for value in row[1:len(names) + 1])))


class WaveformPanel(QWidget):
    def __init__(self, settings, directory, notify, dirty, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._directory = directory
        self._notify = notify
        self._dirty = dirty
        self._buffer = SampleBuffer()
        self._frozen = None
        self._shown = self._buffer.snapshot()
        self._last_update = 0.0
        self._needs_render = True
        self._names = []
        self._curves = []
        self._visibility = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        tools = QHBoxLayout()
        self.pause = QPushButton('Pause')
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self._set_paused)
        self.span = QComboBox()
        for seconds in (2, 5, 10, 30, 60, 360):
            self.span.addItem(f'{seconds} s' if seconds < 60 else f'{seconds // 60} min', seconds)
        self.span.setCurrentIndex(self.span.findData(settings['wave_span_s']))
        self.span.currentIndexChanged.connect(self._set_span)
        self.auto_y = QCheckBox('Auto Y')
        self.auto_y.setChecked(settings['wave_auto_y'])
        self.auto_y.toggled.connect(self._set_auto_y)
        self.region_toggle = QCheckBox('Measure region')
        self.region_toggle.toggled.connect(self._set_region)
        export = QPushButton('Export CSV')
        export.clicked.connect(self.export_csv)
        clear = QPushButton('Clear')
        clear.clicked.connect(self.clear)
        tools.addWidget(self.pause)
        tools.addWidget(QLabel('Span'))
        tools.addWidget(self.span)
        tools.addWidget(self.auto_y)
        tools.addWidget(self.region_toggle)
        tools.addStretch()
        tools.addWidget(export)
        tools.addWidget(clear)
        root.addLayout(tools)

        self._trace_bar = QGridLayout()
        self._trace_bar.setHorizontalSpacing(12)
        self._trace_bar.setVerticalSpacing(4)
        root.addLayout(self._trace_bar)
        self.plot = pg.PlotWidget(background='#101720')
        plot_item = self.plot.getPlotItem()
        plot_item.setLabel('bottom', 'Time', units='s')
        plot_item.showGrid(x=True, y=True, alpha=0.18)
        plot_item.setMenuEnabled(False)
        plot_item.setClipToView(True)
        plot_item.setDownsampling(auto=True, mode='peak')
        plot_item.getAxis('bottom').setTextPen('#91A4BB')
        plot_item.getAxis('left').setTextPen('#91A4BB')
        self.plot.setMouseEnabled(x=True, y=True)
        root.addWidget(self.plot, 1)
        self.region = pg.LinearRegionItem(brush=pg.mkBrush(86, 150, 236, 38),
                                          pen=pg.mkPen('#7AA9F9'), movable=True)
        self.region.setZValue(10)
        self.plot.addItem(self.region, ignoreBounds=True)
        self.region.hide()
        self.region.sigRegionChangeFinished.connect(self._update_statistics)
        self.info = QLabel('Waiting for telemetry')
        self.info.setObjectName('muted')
        root.addWidget(self.info)
        self.stats = QTableWidget(0, 7)
        self.stats.setHorizontalHeaderLabels(('Trace', 'Samples', 'Min', 'Max', 'Mean', 'P-P', 'RMS'))
        self.stats.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.stats.verticalHeader().hide()
        self.stats.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.stats.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.stats.setAlternatingRowColors(True)
        self.stats.setVisible(False)
        root.addWidget(self.stats)
        self.apply_settings(settings)

    def apply_settings(self, settings):
        names = trace_names(settings['curves_name'])
        if names != self._names:
            for curve in self._curves:
                self.plot.removeItem(curve)
            while self._trace_bar.count():
                item = self._trace_bar.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self._names = names
            self._curves = []
            self._visibility = []
            for index, (name, color) in enumerate(zip(names, TRACE_COLORS)):
                curve = self.plot.plot(pen=pg.mkPen(color, width=1.5), connect='finite', antialias=True)
                checkbox = QCheckBox(name if len(name) <= 16 else name[:13] + '...')
                checkbox.setToolTip(name)
                checkbox.setChecked(True)
                checkbox.setStyleSheet(f'QCheckBox {{ color: {color}; font-weight: 600; }}')
                checkbox.toggled.connect(curve.setVisible)
                self._trace_bar.addWidget(checkbox, index // 4, index % 4)
                self._curves.append(curve)
                self._visibility.append(checkbox)
            self._trace_bar.setColumnStretch(4, 1)
        self.plot.setLabel('left', settings['y_label_text'])
        self.stats.setRowCount(len(names))
        self.stats.setFixedHeight(29 + 29 * min(len(names), 5))
        self._apply_y_range()
        self._needs_render = True

    def append_samples(self, rows):
        if rows:
            self._buffer.extend(rows)
            self._needs_render = True

    def render(self, force=False):
        if not force and (not self.isVisible() or not self._needs_render or monotonic() - self._last_update < 0.1):
            return
        self._last_update = monotonic()
        self._needs_render = False
        if self._frozen is not None and not force:
            self.info.setText(f'Paused  |  {len(self._frozen):,} samples in view  |  {len(self._buffer):,} retained live')
            return
        self._shown = self._buffer.snapshot() if self._frozen is None else self._frozen
        for index, curve in enumerate(self._curves):
            curve.setData(self._shown[:, 0], self._shown[:, index + 1])
        if self._frozen is None:
            end = float(self._shown[-1, 0]) if len(self._shown) else 0
            span = self.span.currentData()
            self.plot.setXRange(max(0, end - span), max(span, end), padding=0)
        text = f'{len(self._buffer):,} retained samples' if len(self._shown) else 'Waiting for telemetry'
        if self._frozen is not None:
            text = f'Paused  |  {len(self._frozen):,} samples in view'
        self.info.setText(text)
        if self.region_toggle.isChecked():
            self._update_statistics()

    def _set_paused(self, paused):
        if paused:
            self._frozen = self._buffer.snapshot()
        else:
            self._frozen = None
            self.region_toggle.setChecked(False)
        self.pause.setText('Resume live' if paused else 'Pause')
        self.render(force=True)

    def _set_span(self):
        self._settings['wave_span_s'] = self.span.currentData()
        self._dirty()
        if self._frozen is not None and len(self._frozen):
            end = self._frozen[-1, 0]
            self.plot.setXRange(max(0, end - self.span.currentData()), max(self.span.currentData(), end), padding=0)
        self.render(force=True)

    def _apply_y_range(self):
        self.plot.enableAutoRange(axis='y', enable=self.auto_y.isChecked())
        if not self.auto_y.isChecked():
            self.plot.setYRange(*self._settings['y_range'], padding=0)

    def _set_auto_y(self, enabled):
        self._settings['wave_auto_y'] = enabled
        self._apply_y_range()
        self._dirty()

    def _set_region(self, enabled):
        self.stats.setVisible(enabled)
        self.region.setVisible(enabled)
        if enabled:
            self.pause.setChecked(True)
            lower, upper = self.plot.viewRange()[0]
            width = upper - lower
            self.region.setRegion((lower + width * 0.25, upper - width * 0.25))
            self._update_statistics()

    def _selected_data(self):
        data = self._frozen if self._frozen is not None else self._buffer.snapshot()
        if self.region_toggle.isChecked() and len(data):
            data = region_data(data, *self.region.getRegion())
        return data

    def _update_statistics(self):
        data = self._selected_data()
        for index, name in enumerate(self._names):
            values = trace_statistics(data[:, index + 1])
            cells = [name] + ([str(values[0])] + [f'{value:.6g}' for value in values[1:]] if values else ['-'] * 6)
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.stats.setItem(index, column, item)

    def export_csv(self):
        data = self._selected_data()
        if not len(data):
            self._notify('No waveform samples to export.', True)
            return
        default = self._directory / datetime.now().strftime('waveform-%Y%m%d-%H%M%S.csv')
        filename, _ = QFileDialog.getSaveFileName(self, 'Export waveform CSV', str(default), 'CSV files (*.csv)',
                                                   options=QFileDialog.Option.DontUseNativeDialog)
        if filename:
            try:
                write_waveform_csv(Path(filename), self._names, data)
                self._notify(f'Exported {len(data):,} waveform samples.', False)
            except OSError as error:
                self._notify(str(error), True)

    def clear(self):
        self.region_toggle.setChecked(False)
        self._buffer.clear()
        self._frozen = None
        self.pause.setChecked(False)
        self.render(force=True)
