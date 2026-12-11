# Usage

## Connect with J-Link RTT

1. Connect the probe to the target over SWD. Confirm that the target is powered and running firmware with RTT enabled.
2. Open **Settings**, select **J-Link**, and enter a device name recognized by the installed J-Link software. Set the SWD speed in kHz. Enable **Reset on connect** if you intend to reset the target.
3. Leave **RTT address and search size** empty to use the J-Link RTT discovery mechanism. For a manual search, enter a 4-byte-aligned start address and a size in bytes as two hexadecimal values separated by a space, such as `0x20000000 0x1000`. Use a readable RAM range for your target. A marker found in the range takes precedence over the supplied start address.
4. Set **RX channel (up)** to the firmware buffer that sends data to the PC and **TX channel (down)** to the buffer that receives data from the PC. Both default to `0`. Leave TX blank for receive-only operation.
5. Save the settings and select **Connect J-Link**. Check that the firmware initializes RTT and configures the selected channels if the connection reports a missing control block or channel.

## Connect to a serial port

1. Open **Settings** and select **Serial**.
2. Select the port and match the baud rate, data bits, parity, stop bits, and flow control to the device. The defaults are 115200 baud, 8 data bits, no parity, one stop bit, and no flow control. Select RTS/CTS for hardware flow control or XON/XOFF for software flow control if your device uses it.
3. Save the settings and select **Connect serial**.

## Read, filter, and capture output

- Choose **ASCII**, **UTF-8**, or **Hex** in **Settings**. Unfiltered text appears as it arrives, including prompts without a newline. Active text filters wait for a line feed and skip lines longer than 65,536 characters.
- Open **Filters**, enter one or more literal strings separated by `&&`, and enable **Filter output**. `DEBUG&&TRACE` matches lines that contain either word. **Keep matches** switches from excluding matching lines to keeping them.
- Select **Enable timestamps** to prefix text lines with local time. **Start capture** records incoming display output after filtering. The terminal keeps the most recent 500,000 characters in its scrollback. **Save output** saves that scrollback. **Open logs** shows the capture folder in Explorer.
- Prefix a text line with `BDSCOL(decimal_rgb)` to set its color. `BDSCOL(16711680)Example output` displays the line in red with the marker removed.

## Send data

- Use **Text** to send UTF-8. Choose **None**, **LF**, **CR**, or **CRLF** in **Settings**. Parenthesized annotations are removed from text before sending.
- Use **Hex** to send space-separated byte values such as `01 0A FF`. Hex sends use the supplied bytes directly.
- If the selected connection accepts only part of a send, the terminal reports the accepted byte count. Check the target state before resending.
- Use **History** or the Up and Down keys while the input field has focus. History is stored in the local settings file.

## Plot telemetry

Configure one to three trace names separated by `&&`, set a Y-axis range, and select **Waveforms** while connected. The viewer reads line-terminated packets in the existing `TAG=DLOG` format. For example, `TAG=DLOG M*2(125,-50,300)` followed by a newline yields `1.25`, `-0.50`, and `3.00`. The number after `*` sets the decimal scale. Use a text receive mode for plotting.

The viewer keeps approximately six minutes of recent data for review. Right-click the plot to pause, choose a visible time span, hide individual traces, or inspect statistics over a selected region. Use **Return to live data** after reviewing earlier samples.

## Local data

The application saves settings and send history in `%LOCALAPPDATA%\ELSA_SEGGER_RTT\config.json`. Captures and the diagnostic log live in the `logs` subdirectory. Review captures before sharing them because they may contain raw device output. Delete the configuration file with the app closed to restore the packaged defaults.
