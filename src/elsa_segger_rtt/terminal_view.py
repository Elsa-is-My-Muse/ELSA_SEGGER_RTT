"""A bounded text console with colored output and forward/backward search."""

from itertools import groupby

from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import QPlainTextEdit


MAX_DISPLAY_CHARS = 500_000
MAX_DISPLAY_LINES = 10_000
MAX_RENDERED_LINE_CHARS = 4096
TEXT_COLOR = '#D9E2EF'


class TerminalView(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('terminal')
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setMaximumBlockCount(MAX_DISPLAY_LINES)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText('Connect to a device to receive terminal output.')
        self.document().setDocumentMargin(12)
        self._terminal_font = self.font()
        self._column = 0

    def set_terminal_font(self, family, size):
        font = QFont(family, size)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self._terminal_font = font
        family = family.replace('"', '')
        self.setStyleSheet(f'QPlainTextEdit {{ font-family: "{family}"; font-size: {size}pt; }}')
        self.setFont(font)
        self.document().setDefaultFont(font)
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        formatting = QTextCharFormat()
        formatting.setFont(font)
        cursor.mergeCharFormat(formatting)

    def clear(self):
        self._column = 0
        super().clear()

    def _wrap_long_lines(self, text):
        # Bound individual Qt text blocks as well as the total scrollback.
        result = []
        parts = text.split('\n')
        for index, part in enumerate(parts):
            while len(part) > MAX_RENDERED_LINE_CHARS - self._column:
                count = MAX_RENDERED_LINE_CHARS - self._column
                result.append(part[:count] + '\n')
                part = part[count:]
                self._column = 0
            result.append(part)
            self._column += len(part)
            if index < len(parts) - 1:
                result.append('\n')
                self._column = 0
        return ''.join(result)

    def append_segments(self, segments, follow=True):
        if not segments:
            return
        scroll = self.verticalScrollBar()
        previous_scroll = scroll.value()
        at_bottom = previous_scroll >= scroll.maximum() - 1
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()
        for color, group in groupby(segments, key=lambda segment: segment[1]):
            text = ''.join(part for part, _ in group)
            style = QTextCharFormat()
            style.setFont(self._terminal_font)
            style.setForeground(QColor(color or TEXT_COLOR))
            cursor.insertText(self._wrap_long_lines(text), style)
        excess = self.document().characterCount() - 1 - MAX_DISPLAY_CHARS
        if excess > 0:
            cursor.setPosition(0)
            cursor.setPosition(excess, QTextCursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()
        cursor.endEditBlock()
        if follow and at_bottom:
            scroll.setValue(scroll.maximum())
        else:
            scroll.setValue(previous_scroll)

    def find_text(self, text, backwards=False, case_sensitive=False, restart=False):
        if not text:
            return False
        flags = QTextDocument.FindFlag(0)
        if backwards:
            flags |= QTextDocument.FindFlag.FindBackward
        if case_sensitive:
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        cursor = self.textCursor()
        if restart:
            cursor.setPosition(cursor.selectionStart())
        found = self.document().find(text, cursor, flags)
        if found.isNull():
            cursor.movePosition(QTextCursor.MoveOperation.End if backwards else QTextCursor.MoveOperation.Start)
            found = self.document().find(text, cursor, flags)
        if found.isNull():
            return False
        self.setTextCursor(found)
        self.ensureCursorVisible()
        return True

    def jump_to_end(self):
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
