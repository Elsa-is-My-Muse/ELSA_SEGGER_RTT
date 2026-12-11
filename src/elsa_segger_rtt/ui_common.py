"""Qt presentation helpers for a consistent desktop workbench."""

from PySide6.QtCore import QLocale
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget


STYLE = """
QWidget { color: #DCE5F1; }
QMainWindow, QDialog { background: #171F2A; }
QFrame#card { background: #202B39; border: 1px solid #354356; border-radius: 8px; }
QLabel#fieldLabel { color: #9DAFC4; font-size: 11px; font-weight: 600; }
QLabel#heading { font-size: 16px; font-weight: 600; }
QLabel#muted { color: #9DAFC4; font-size: 12px; }
QLabel#notice { color: #C4D2E3; padding: 4px 0px; }
QLabel#notice[error="true"] { color: #FFAAAA; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {
    background: #121B26; border: 1px solid #415268; border-radius: 5px;
    color: #E3EBF7; selection-background-color: #3565A5; padding: 5px 8px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border: 1px solid #7AABF8;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QPlainTextEdit:disabled {
    color: #74859A; background: #1B2532; border-color: #354356;
}
QComboBox { min-height: 20px; }
QComboBox QAbstractItemView { background: #263346; border: 1px solid #415268; }
QPlainTextEdit#terminal { background: #0F1720; padding: 0px; border-color: #344456; }
QPushButton { background: #2D3C50; border: 1px solid #455873; border-radius: 5px;
    padding: 6px 12px; min-height: 19px; }
QPushButton:hover { background: #3A4D65; border-color: #6B88AD; }
QPushButton:pressed, QPushButton:checked { background: #263448; border-color: #7AABF8; }
QPushButton:focus { border-color: #8BB6FC; }
QPushButton:disabled { color: #74859A; background: #222E3C; border-color: #344456; }
QPushButton#primary { background: #3265B1; border-color: #5689D7; color: #FFFFFF; font-weight: 600; }
QPushButton#primary:hover { background: #4079C7; }
QPushButton#primary:disabled { background: #2A3C57; color: #8293AB; border-color: #3B4B61; }
QPushButton#recording { background: #783E44; border-color: #DC757A; color: #FFE9E9; }
QPushButton#recording:hover { background: #92464D; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator:unchecked { width: 12px; height: 12px; background: #121B26;
    border: 1px solid #62748A; border-radius: 3px; }
QCheckBox:disabled { color: #74859A; }
QTabWidget::pane { border: 0px; }
QTabBar::base { border: 0px; }
QTabBar::tab { background: #202C3B; color: #A2B4C9; border: 1px solid #354356;
    border-bottom: 2px solid transparent; padding: 8px 19px; margin-right: 3px;
    border-top-left-radius: 5px; border-top-right-radius: 5px; }
QTabBar::tab:selected { color: #EEF5FF; background: #29384B; border-bottom-color: #82ADF7; }
QTabBar::tab:hover { color: #EEF5FF; }
QMenuBar { background: #171F2A; }
QMenuBar::item { padding: 5px 9px; }
QMenuBar::item:selected, QMenu::item:selected { background: #354D6A; }
QMenu { background: #253244; border: 1px solid #415268; padding: 5px; }
QMenu::item { padding: 6px 24px; }
QSplitter::handle { background: #171F2A; }
QSplitter::handle:hover { background: #455B78; }
QScrollBar:vertical { background: #141E2A; width: 11px; margin: 0px; }
QScrollBar:horizontal { background: #141E2A; height: 11px; margin: 0px; }
QScrollBar::handle { background: #41536B; border-radius: 4px; min-width: 22px; min-height: 22px; }
QScrollBar::handle:hover { background: #5D7798; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: #111923; color: #B7C7DB; border-top: 1px solid #344356; }
QStatusBar QLabel { padding: 3px 9px; font-size: 12px; }
QStatusBar::item { border: 0px; }
QTableWidget { background: #121B26; alternate-background-color: #1B2735; border: 1px solid #344456;
    gridline-color: #28394C; }
QHeaderView::section { background: #29384B; border: 0px; padding: 5px; color: #BECEE1; }
QToolTip { color: #F0F5FF; background: #34465E; border: 1px solid #607A98; padding: 4px; }
"""


def configure_application(application):
    application.setStyle('Fusion')
    application.setFont(QFont('Segoe UI', 10))
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: '#171F2A', QPalette.ColorRole.WindowText: '#DCE5F1',
        QPalette.ColorRole.Base: '#121B26', QPalette.ColorRole.AlternateBase: '#1B2735',
        QPalette.ColorRole.Text: '#DCE5F1', QPalette.ColorRole.Button: '#2D3C50',
        QPalette.ColorRole.ButtonText: '#DCE5F1', QPalette.ColorRole.Highlight: '#3565A5',
        QPalette.ColorRole.HighlightedText: '#FFFFFF', QPalette.ColorRole.PlaceholderText: '#8092A9',
        QPalette.ColorRole.Light: '#70849D', QPalette.ColorRole.Midlight: '#526780',
        QPalette.ColorRole.Mid: '#415268', QPalette.ColorRole.Dark: '#263344',
        QPalette.ColorRole.ToolTipBase: '#34465E', QPalette.ColorRole.ToolTipText: '#F0F5FF',
    }
    for role, color in colors.items():
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor('#74859A'))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor('#74859A'))
    application.setPalette(palette)
    application.setStyleSheet(STYLE)


def choice_box(choices, value):
    box = QComboBox()
    for label, data in choices.items():
        box.addItem(label, data)
    box.setCurrentIndex(max(0, box.findData(value)))
    return box


def editable_box(items, text=None):
    box = QComboBox()
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    box.addItems([str(item) for item in items])
    if text is not None:
        box.setCurrentText(str(text))
    return box


def field(label, control, parent=None):
    widget = QWidget(parent)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    caption = QLabel(label)
    caption.setObjectName('fieldLabel')
    caption.setBuddy(control)
    layout.addWidget(caption)
    layout.addWidget(control)
    return widget
