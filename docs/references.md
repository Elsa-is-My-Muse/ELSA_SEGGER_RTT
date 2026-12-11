# Design references

The console's transport, terminal, sending, and visualization features draw on the workflows documented by these related projects. The implementation uses the project's Python modules and Qt for Python. Each upstream project publishes its own license terms.

| Reference | Related features represented in ELSA_SEGGER_RTT |
| --- | --- |
| RTTView | RTT connection settings, terminal output, chart view, and comma-terminated numeric groups. [Gitee](https://gitee.com/XIVN1987/RTTView) / [GitHub](https://github.com/XIVN1987/RTTView) |
| xTools | Qt-based device configuration, terminal communication, and chart-based data inspection. [Gitee](https://gitee.com/x-tools-author/x-tools) / [GitHub](https://github.com/x-tools-author/x-tools) |
| segger-rtt-gui | Desktop RTT connection workflows and a dedicated terminal view. [GitHub](https://github.com/SaturnIC/segger-rtt-gui) |
| COMTool | Command reuse, automatic sending, configurable serial communication, and receive inspection. [GitHub](https://github.com/Neutree/COMTool) |
| Serial Studio | Numeric telemetry visualization, data recording, and CSV-oriented analysis. [GitHub](https://github.com/Serial-Studio/Serial-Studio) |
| SEGGER RTT Viewer | RTT terminology, channel directions, and terminal color behavior. [SEGGER documentation](https://www.segger.com/products/debug-probes/j-link/tools/rtt-viewer/) |

The supported packet formats and connection behavior are described in the [usage guide](usage.md).
