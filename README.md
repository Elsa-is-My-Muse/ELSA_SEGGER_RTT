# ELSA_SEGGER_RTT

A Qt desktop workbench for SEGGER RTT and serial communication. Receive firmware logs, send commands, record traffic, and visualize telemetry in a single window.

![Terminal workbench running synthetic telemetry](docs/images/terminal.png)

## Features

| Area | Capabilities |
| --- | --- |
| J-Link RTT | Probe discovery and selection, SWD/JTAG, target and speed selection, automatic or explicit control-block discovery, independent RX/TX channels, receive-only mode, and channel descriptors |
| Serial | Port discovery, editable baud rates, configurable framing and flow control, initial DTR/RTS levels |
| Terminal | ASCII, UTF-8, and hex views, ANSI foreground colors, legacy color markers, include/exclude filters, timestamps, search, and bounded scrollback |
| Sending | Text and hex commands, selectable line endings, optional annotation removal, typed history, named presets, repeated sends, raw file sending, partial-write handling, and cancellation |
| Recording | Paired raw-byte and unfiltered UTF-8 text captures, traffic counters, displayed-output export, and local diagnostic logs |
| Telemetry | Legacy DLOG, numeric CSV, and comma-terminated numeric groups, up to eight traces, live/paused views, region statistics, and CSV export |
| Demo | Synthetic telemetry and byte echo for exploring the application without hardware |

Communication and capture run in a dedicated connection worker. The interface uses bounded buffers and batched updates to remain responsive during continuous data reception.

## Quick start

Install Python 3.10 or newer on Windows and open PowerShell in the repository directory.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m elsa_segger_rtt
```

Choose **Demo source** and select **Connect** to explore the console. You can also launch the demo directly.

```powershell
.\.venv\Scripts\python.exe -m elsa_segger_rtt --demo
```

For hardware connections, select **J-Link RTT** or **Serial port**, configure the device, and open **Settings** for advanced options.

- RTT requires the SEGGER J-Link Software and Documentation Pack, a compatible probe, and firmware that initializes RTT.
- Serial communication requires the appropriate device driver and a connected serial interface.

See the [usage guide](docs/usage.md) for connection settings, command formats, recording behavior, and telemetry examples.

## Live waveforms

![Waveform view with a measured region and trace statistics](docs/images/waveforms.png)

Choose a telemetry format in Settings, configure up to eight trace names, and open **Waveforms**. The viewer supports live plotting, trace visibility, pause/resume, adjustable time spans, region measurements, and CSV export.

## Build a Windows executable

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[build]'
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm packaging\ELSA_SEGGER_RTT.spec
```

Launch `dist\ELSA_SEGGER_RTT\ELSA_SEGGER_RTT.exe`. Keep the executable with the other files in its distribution directory. Install the J-Link software separately for RTT use.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/elsa_segger_rtt/` | Qt application, connection worker, communication transports, terminal processing, telemetry, and settings |
| `docs/` | Usage, development, design references, and example screenshots |
| `packaging/` | Windows PyInstaller specification |
| `tests/` | Transport, parser, worker, waveform, and Qt integration regression tests |

Settings, command history, captures, and diagnostic logs live under `%LOCALAPPDATA%\ELSA_SEGGER_RTT`.

See the [development guide](docs/development.md) for architecture, automated tests, and hardware verification. The [design references](docs/references.md) describe related open-source tools and the features that informed this implementation.

## License

[MIT](LICENSE). The original copyright notice is retained in the license.
