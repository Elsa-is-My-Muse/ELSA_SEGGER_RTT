# Development

## Setup

Run the following commands from the repository root using PowerShell.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[build]'
.\.venv\Scripts\python.exe -m elsa_segger_rtt
```

The application uses PySide6 Essentials, pyqtgraph, NumPy, pySerial, and pylink-square. The Qt UI uses one binding throughout the application.

## Architecture

| Module | Responsibility |
| --- | --- |
| `app.py` | Main window, menus, connection state, settings persistence, and batched UI updates |
| `connection_panel.py` | Connection fields, asynchronous device enumeration, and advanced settings |
| `command_panel.py`, `commands.py` | Command editor, history, presets, payload parsing, and input validation |
| `session.py` | Exclusive ownership of the active hardware connection, send scheduling, partial writes, cancellation, counters, and bounded output mailboxes |
| `jlink.py`, `serial_port.py`, `demo.py` | J-Link RTT, serial, and synthetic transports |
| `transport.py`, `stream.py` | Incremental decoding, line assembly, terminal color and filter processing, and telemetry parsing |
| `capture.py` | Raw and text capture files written by the connection worker |
| `terminal_view.py` | Bounded Qt scrollback, colored insertion, and search |
| `waveform.py` | Bounded sample ring, Qt/pyqtgraph rendering, region statistics, and CSV export |
| `settings.py`, `defaults.json` | Validated local settings, migration, and atomic configuration writes |
| `ui_common.py` | Shared Qt styling and control helpers |

The connection worker owns all hardware operations from open through close. The Qt event loop reads bounded snapshots of connection state, terminal segments, and telemetry samples. It can update filters and enqueue send requests without waiting for an active hardware operation. A separate discovery thread refreshes the device list while disconnected.

The raw recorder receives bytes before display filtering and scrollback trimming. The send scheduler accounts for confirmed partial writes and avoids retrying bytes with unknown transmission progress. Closing the main window requests cooperative disconnection and waits for resource cleanup.

## Automated verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q src tests
.\.venv\Scripts\python.exe -m pip check
```

The regression tests exercise simulated J-Link probes, pySerial loopback, incremental ANSI and UTF-8 parsing, saved-setting migration, confirmed partial sends, cancellation, recording fidelity, waveform limits, CSV export, and the normal Qt window. The GUI tests default to the Qt offscreen platform for automated runs.

For a desktop smoke test, choose Demo source and connect. Exercise search, manual and repeated sends, recording, the waveform view, pause/resume, statistics, and CSV export. Disconnect and verify that the recording files close.

## Windows packaging

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm packaging\ELSA_SEGGER_RTT.spec
```

Launch `dist\ELSA_SEGGER_RTT\ELSA_SEGGER_RTT.exe` and exercise the demo. The build uses a directory distribution with dynamically loaded Qt libraries. Keep the distribution directory intact when moving the executable. Source distributions and packaged releases should include the applicable dependency license notices.

The Windows build can use the locally installed J-Link software for physical RTT connections. Hardware validation requires an RTT-enabled target and a serial device or a physical loopback adapter. Exercise the selected channels, probe selection, serial framing, receive-only mode, long-duration data reception, and disconnect/reconnect behavior on the intended hardware.

## Repository hygiene

Keep local configuration, captured device data, diagnostic logs, and build outputs outside tracked source files. Use synthetic telemetry for screenshots and documentation examples. The documented default settings contain generic device choices and empty command history and presets.
