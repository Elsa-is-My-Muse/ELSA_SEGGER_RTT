# ELSA_SEGGER_RTT

ELSA_SEGGER_RTT is a Windows desktop console for receiving and sending data over SEGGER RTT or a serial port. It supports independent RTT receive and send channels, configurable serial framing and flow control, live text and hex output, local captures, and waveform plots.

## Requirements

- Windows and Python 3.10 or newer. The source build was checked on 64-bit Windows with Python 3.13.
- For RTT, install the SEGGER J-Link Software and Documentation Pack and connect a J-Link probe to the target over SWD. The target firmware must initialize SEGGER RTT.
- For serial, install any driver required by your USB-to-serial adapter and connect it to the target.

## Run from source

Open PowerShell in the repository directory.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m elsa_segger_rtt
```

Open **Settings**, choose **J-Link** or **Serial**, and configure the target. Save the settings, then select **Connect J-Link** or **Connect serial**. See the [usage guide](docs/usage.md) for channel selection, serial settings, filtering, and waveform packets.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/elsa_segger_rtt/` | Desktop UI, transports, waveform viewer, and default settings |
| `docs/` | Usage, local storage, and build instructions |
| `packaging/` | PyInstaller specification for Windows |
| `tests/` | Transport and terminal regression tests |

Settings and captures are stored under `%LOCALAPPDATA%\ELSA_SEGGER_RTT`. The application uses a local J-Link or serial connection. See the [development guide](docs/development.md) to build a Windows executable.

## License

[MIT](LICENSE). The original copyright notice is retained in the license.
