# Development

Use PowerShell from the repository root and run the commands below to install the application in editable mode.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[build]'
.\.venv\Scripts\python.exe -m elsa_segger_rtt
```

`app.py` owns the terminal and settings dialogs. `stream.py` assembles and formats terminal output. `transport.py` handles receive decoding, queues, and waveform packet dispatch. `jlink.py` and `serial_port.py` implement the respective connections. `waveform.py` runs the plot in a child process.

The Tk GUI appends output in batches, trims scrollback, and follows incoming text when scrolled to the bottom. The waveform viewer observes mouse press and release with a Qt scene event filter. Install the declared PySimpleGUI and pyqtgraph dependencies directly from PyPI.

## Build for Windows

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm packaging\ELSA_SEGGER_RTT.spec
```

Start `dist\ELSA_SEGGER_RTT\ELSA_SEGGER_RTT.exe` to check the build. Keep the executable with the other files in its distribution directory. The J-Link software is installed separately on PCs that use RTT.

## Verify changes

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q src tests
.\.venv\Scripts\python.exe -m pip check
```

The tests use a simulated probe and pySerial loopback with no connected hardware. Launch the terminal and open **Settings** as a desktop smoke test. Check physical I/O with a known serial port and with RTT-enabled firmware that exposes the selected up and down channels. To verify plotting, open **Waveforms** and send the example packet repeatedly. See [Usage](usage.md#plot-telemetry).
