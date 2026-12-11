# Usage

## Connect with J-Link RTT

1. Connect the probe to the target over SWD. Confirm that the target is powered and running firmware with RTT enabled.
2. Open **Settings**, select **J-Link**, and enter a device name recognized by the installed J-Link software. Set the SWD speed in kHz. Enable **Reset on connect** if you intend to reset the target.
3. Leave **RTT address and search size** empty to use the J-Link RTT discovery mechanism. For a manual search, enter a 4-byte-aligned start address and a size in bytes as two hexadecimal values separated by a space, such as `0x20000000 0x1000`. Use a readable RAM range for your target. A marker found in the range takes precedence over the supplied start address.
4. Save the settings and select **Connect J-Link**. The terminal uses RTT channel 0.

## Connect to a serial port

1. Open **Settings** and select **Serial**.
2. Select the port and enter or choose the baud rate. The connection uses 8 data bits, no parity, and one stop bit.
3. Save the settings and select **Connect serial**.

## Read, filter, and capture output

- Choose **ASCII**, **UTF-8**, or **Hex** in **Settings**. Text filters operate on complete lines.
- Open **Filters**, enter one or more literal strings separated by `&&`, and enable **Filter output**. For example, `DEBUG&&TRACE` matches lines that contain either word. **Keep matches** switches from excluding matching lines to keeping them.
- Select **Enable timestamps** to add local time to text output. **Start capture** saves incoming display output as it arrives. **Save output** saves the current terminal contents. **Open logs** shows the capture folder in Explorer.
- A text line can include the color marker `BDSCOL(decimal_rgb)`. For example, `BDSCOL(16711680)Example output` displays the line in red. The marker is removed from the formatted output.

## Send data

- Use **Text** to send UTF-8. A single line ending can be configured in **Settings**. Parenthesized annotations are removed from text before sending.
- Use **Hex** to send space-separated byte values such as `01 0A FF`. Hex sends use the supplied bytes directly.
- Use **History** or the Up and Down keys while the input field has focus. History is stored in the local settings file.

## Plot telemetry

Configure one to three trace names separated by `&&`, set a Y-axis range, and select **Waveforms** while connected. The viewer reads line-terminated packets in the existing `TAG=DLOG` format. For example, `TAG=DLOG M*2(125,-50,300)` followed by a newline yields `1.25`, `-0.50`, and `3.00`. The number after `*` sets the decimal scale. Use a text receive mode for plotting.

The viewer keeps approximately six minutes of recent data for review. Right-click the plot to pause, choose a visible time span, hide individual traces, or inspect statistics over a selected region. Use **Return to live data** after reviewing earlier samples.

## Local data

The application saves settings and send history in `%LOCALAPPDATA%\ELSA_SEGGER_RTT\config.json`. Captures and the diagnostic log live in the `logs` subdirectory. Review captures before sharing them because they may contain raw device output. Delete the configuration file with the app closed to restore the packaged defaults.
