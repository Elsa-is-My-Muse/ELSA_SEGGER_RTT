# Development

Use PowerShell from the repository root and run the commands below to install the application in editable mode.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[build]'
.\.venv\Scripts\python.exe -m elsa_segger_rtt
```

`app.py` owns the terminal and settings dialogs. `transport.py` handles incoming text, receive queues, and waveform packet dispatch. `jlink.py` and `serial_port.py` implement the respective connections. `waveform.py` runs the plot in a child process.

The Tk GUI reads the scroll position through its widget API. The waveform viewer observes mouse press and release with a Qt scene event filter. Install the declared PySimpleGUI and pyqtgraph dependencies directly from PyPI.

## Build for Windows

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm packaging\ELSA_SEGGER_RTT.spec
```

Start `dist\ELSA_SEGGER_RTT\ELSA_SEGGER_RTT.exe` to check the build. Keep the executable with the other files in its distribution directory. The J-Link software is installed separately on PCs that use RTT.

## Verify changes

```powershell
.\.venv\Scripts\python.exe -m compileall -q src
.\.venv\Scripts\python.exe -m pip check
```

Launch the terminal and open **Settings** as a smoke test. To check I/O, connect to a known serial port or to RTT-enabled firmware and send a short test message. To verify plotting, send the example packet in the [usage guide](usage.md) repeatedly and open **Waveforms**.
