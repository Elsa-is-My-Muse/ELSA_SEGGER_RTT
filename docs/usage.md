# Usage

## Connect to a device

The connection bar contains the transport, its main device fields, RX format, device refresh, advanced settings, and connect/disconnect controls. Connection settings take effect on the next connection.

### J-Link RTT

1. Install the SEGGER J-Link Software and Documentation Pack and connect a probe to an RTT-enabled target.
2. Select **J-Link RTT** and click **Refresh**. Choose a probe serial number or **Automatic**.
3. Enter the target device name recognized by the installed J-Link software and the interface speed in kHz.
4. Open **Settings > J-Link** to select SWD or JTAG and configure the RTT channels. The reset-on-connect option defaults to off.
5. Select **Connect**. The status bar reports the connection state, byte counts, and receive rate.

An empty RTT address enables automatic discovery. An exact hexadecimal address, such as `0x20000000`, selects a known control block. An address followed by a hexadecimal size, such as `0x20000000 0x1000`, searches the specified range for the RTT identifier. The address and size must be aligned to four bytes.

The RX channel selects an RTT up buffer (target to host). The TX channel selects a down buffer (host to target). Set TX to **Receive only** using the minimum value of its spin box to connect to firmware without a down buffer. While connected, **RTT channels** lists the configured buffer names, indices, directions, and capacities. The console uses one selected channel in each direction per connection.

### Serial port

1. Connect the device or USB-to-serial adapter and install its driver if needed.
2. Select **Serial port** and click **Refresh**. Choose or enter the port name and baud rate.
3. Open **Settings > Serial** to configure data bits, parity, stop bits, and flow control.
4. Configure initial DTR and RTS levels as needed by the target.
5. Select **Connect**.

Flow-control choices include RTS/CTS, XON/XOFF, DSR/DTR, and no flow control. Driver-controlled signal levels follow the selected flow-control mode.

### Demo source

Select **Demo source** and connect to a synthetic telemetry generator with local byte echo. Its packet format follows the telemetry setting. The demo supports the same terminal, send, recording, and waveform controls as a hardware connection.

## Read and search the terminal

Choose **ASCII**, **UTF-8**, or **Hex** in the connection bar before connecting.

- ASCII mode maps bytes directly using Latin-1, preserving all eight-bit values as characters.
- UTF-8 mode decodes split multibyte sequences incrementally. An optional setting converts literal `\n` sequences to newlines.
- Hex mode shows space-separated byte values in rows of up to 32 bytes. Telemetry parsing requires a text receive mode.
- Text modes normalize CR, LF, and CRLF line endings. ANSI SGR foreground colors and legacy `BDSCOL` markers appear as colored text.
- **Timestamps** adds host timestamps at the start of displayed lines.
- **Hide matches** and **Keep matches** apply case-sensitive filters to incoming lines. Separate multiple terms with `&&` to match any term.
- **Follow** follows new data when the terminal is scrolled to the end. Scroll upward or disable Follow to inspect earlier output.
- Enter text in the search field and use **Prev**, **Next**, or Enter to find matches. **Aa** enables case-sensitive search.

The visible terminal retains up to 500,000 characters and 10,000 lines. Extremely long lines wrap at 4,096 characters for display. When the display backlog reaches its limits, the console removes the oldest pending output and reports the trimming in the notice area. Recording preserves the bytes received by the transport independently of these display limits.

## Send commands and files

The Commands panel supports both text and hexadecimal payloads.

- **Text** encodes the editor contents as UTF-8 and appends the selected line ending (None, LF, CRLF, or CR). Disable **Strip annotations** to preserve parenthesized text and surrounding whitespace exactly.
- **Hex** accepts space-separated hexadecimal bytes such as `00 01 A5 FF` or a continuous string such as `0001A5FF`. It sends the resulting bytes without a line ending.
- **Send file** reads a nonempty file of up to 1 MiB and transmits its bytes directly.
- **Show TX** displays a short preview after the driver has accepted a complete payload.

The worker maintains a bounded queue of up to 32 jobs and 2 MiB of pending bytes. Each payload is limited to 1 MiB. Short writes advance by the confirmed byte count, so the remaining suffix can be sent in subsequent writes. A send that makes no progress for three seconds stops pending sends and repetition. If a driver reports a timeout with unknown progress, the connection closes and the payload requires manual review before another send.

Set a repeat interval between 50 and 600,000 ms and choose **Start repeat** to transmit a fixed snapshot of the current command. The worker schedules the next repeat when the send queue is available, without accumulating missed repetitions. **Stop repeat** prevents further repetitions and lets the active payload finish. **Cancel pending sends** also discards unsent bytes when the current driver call returns.

The last 30 accepted command requests are saved with their text, format, line ending, and annotation setting. Select a recent command or use Ctrl+Up and Ctrl+Down in the editor. **Save preset** stores a named command for later reuse, and **Remove** deletes the selected preset. The application supports up to 32 named presets.

## Record and export terminal data

While connected, choose **Record** to start a pair of timestamped files in the local capture folder.

| Extension | Contents |
| --- | --- |
| `.bin` | Raw RX bytes delivered by the transport while recording |
| `.txt` | Unfiltered decoded RX text with terminal color markers removed and optional timestamps |

The status bar displays the active recording state. **Stop recording** flushes and closes both files. Disconnecting also closes an active recording. A file error stops recording and reports the error while communication continues.

**Save** exports the displayed terminal scrollback. **File > Open capture folder** opens the local folder. Clearing the terminal affects its visible scrollback. The raw capture can be used to inspect the exact received byte stream, including data outside the current filter or scrollback limits.

## Plot telemetry

Select a packet format in **Settings > Telemetry** and enter one to eight distinct trace names separated by `&&`. The default names are `X&&Y&&Z`. Set the Y-axis label and optional manual Y range there. The viewer uses a host elapsed-time axis, measured from the start of the connection.

### Legacy DLOG

Send a newline-terminated packet such as the following.

```text
TAG=DLOG SN(0)M*2(125,-50,300)
```

The three values are `1.25`, `-0.50`, and `3.00`. The number after `*` specifies the decimal scale. Optional legacy color markers can precede the packet.

### Numeric CSV

Send one to eight comma-separated finite numbers per newline-terminated row.

```text
1.25,-0.50,3.00
1.50,-0.25,3.25
```

### Numeric groups

Use comma-terminated groups containing whitespace-separated numeric values. This format is compatible with the numeric-group convention used by RTTView.

```text
1.25 -0.50 3.00, 1.50 -0.25 3.25,
```

In both numeric modes, invalid rows or groups are skipped. Missing trace values remain empty in CSV exports. Configure trace names for the number of values you want to display, up to eight.

### Inspect and export

Open **Waveforms** during or after a connection. Use the trace checkboxes to hide individual series, **Span** to choose the live time window, and **Auto Y** to enable automatic vertical scaling.

**Pause** freezes the review data while incoming samples continue to accumulate in the live buffer. Pan or zoom to inspect the frozen view. **Measure region** pauses the view and creates a draggable interval with sample count, minimum, maximum, mean, peak-to-peak, and RMS values for each trace.

**Export CSV** writes the retained data, or the paused snapshot during review. With a measurement region active, the export includes the samples inside the selected interval. **Resume live** returns to incoming data.

The live buffer retains at most 100,000 sample rows and up to six minutes of recent data. At high sample rates the row limit determines the retained duration. A new connection starts a new time axis and clears the waveform history.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| Ctrl+D | Connect or disconnect |
| F5 | Refresh devices |
| Ctrl+, | Open settings |
| Ctrl+1 / Ctrl+2 | Terminal / Waveforms |
| Ctrl+F | Focus terminal search |
| Ctrl+Enter | Send the command in the editor |
| Ctrl+Up / Ctrl+Down | Recall commands in the editor |
| Ctrl+R | Start or stop recording |
| Ctrl+S | Save terminal output |
| Ctrl+L | Clear terminal scrollback |
| Ctrl+O | Open the capture folder |

## Troubleshooting

| Symptom | Check |
| --- | --- |
| The J-Link device list cannot refresh | Install the matching J-Link software and confirm the probe is connected. |
| RTT control block unavailable | Confirm the firmware initializes RTT, select the correct target and interface, and verify the optional address or range. |
| RTT TX channel unavailable | Select a configured down buffer or choose receive-only mode. |
| Serial connection fails | Refresh the device list and check the selected port, driver, and framing settings. |
| No waveform samples | Select a text receive format and confirm the telemetry packets have the expected format and delimiters. |
| A send stalls | Check the target's receive processing and available buffer space before issuing another command. |

Cancellation and disconnect take effect after the current driver operation returns. Discovery, polling, and recording run outside the Qt event loop.

## Local data

Configuration and command history are saved in `%LOCALAPPDATA%\ELSA_SEGGER_RTT\config.json`. The `logs` directory holds captures, waveform exports, terminal exports, and rotating application logs. Review these local files before sharing because device output and command history may contain confidential information. Delete the configuration file with the application closed to restore the packaged defaults.
