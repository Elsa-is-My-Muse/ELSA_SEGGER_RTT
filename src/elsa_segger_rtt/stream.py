"""Bounded line assembly and formatting for live text output."""

import re
from datetime import datetime


MAX_LINE_CHARS = 65_536
STYLE_TAG = re.compile(r'BDSCOL\(([0-9]{1,8})\)|\x1b\[([0-9;]{0,64})m', re.IGNORECASE)
PARTIAL_STYLE_TAG = re.compile(
    r'(?:B|BD|BDS|BDSC|BDSCO|BDSCOL|BDSCOL\([0-9]{0,8}|\x1b(?:\[[0-9;]{0,64})?)\Z', re.IGNORECASE
)
ANSI_COLORS = (
    '#222831', '#EF7070', '#70C99C', '#E5BB65', '#729CF5', '#C393ED', '#62C9D9', '#D9DEE6',
    '#8793A4', '#FF9696', '#94E9B8', '#FFE09B', '#9AB8FF', '#DBB8FF', '#8DE9F0', '#FFFFFF',
)


def ansi_palette(index):
    if index < 16:
        return ANSI_COLORS[index]
    if index < 232:
        red, rem = divmod(index - 16, 36)
        green, blue = divmod(rem, 6)
        values = (0, 95, 135, 175, 215, 255)
        return '#{:02X}{:02X}{:02X}'.format(values[red], values[green], values[blue])
    gray = 8 + 10 * (index - 232)
    return f'#{gray:02X}{gray:02X}{gray:02X}'


class LineBuffer:
    def __init__(self, limit=MAX_LINE_CHARS):
        self.limit = limit
        self.pending = ''
        self.discarding = False

    def take_pending(self):
        pending = self.pending
        self.pending = ''
        self.discarding = False
        return pending

    def feed(self, text):
        """Yield complete lines, with None marking the start of an oversized line."""
        parts = text.split('\n')
        for index, part in enumerate(parts):
            terminated = index < len(parts) - 1
            if not self.discarding:
                if len(self.pending) + len(part) > self.limit:
                    self.pending = ''
                    self.discarding = True
                    yield None
                else:
                    self.pending += part
                    if terminated:
                        yield self.pending + '\n'
            if terminated:
                self.take_pending()


class TerminalStream:
    def __init__(self, line_limit=MAX_LINE_CHARS):
        self._lines = LineBuffer(line_limit)
        self._line_open = False
        self._line_color = None
        self._ansi_color = None
        self._tag_tail = ''

    def feed(self, text, terms=(), keep_matches=False, timestamps=False, final=False):
        """Yield text and color pairs for the terminal and its text capture."""
        stamp = datetime.now().strftime('[%Y-%m-%d %H:%M:%S.%f')[:-3] + '] ' if timestamps else ''
        if not terms:
            yield from self._format(self._lines.take_pending() + text, stamp, final)
            return

        if self._line_open or self._tag_tail or self._line_color is not None:
            # Finish any line that was already streaming when the filter was enabled.
            fragment, newline, text = text.partition('\n')
            yield from self._format(fragment + newline, stamp, final)

        for line in self._lines.feed(text):
            if line is None:
                yield f'[Skipped an input line over {self._lines.limit:,} characters.]\n', None
                continue
            visible_text = STYLE_TAG.sub('', line)
            matched = any(term in visible_text for term in terms)
            for segment in self._format(line, stamp, final=True):
                if matched == keep_matches:
                    yield segment
        if final:
            tail = self._lines.take_pending()
            if tail and any(term in STYLE_TAG.sub('', tail) for term in terms) == keep_matches:
                yield from self._format(tail, stamp, final=True)

    def _sgr(self, parameters):
        codes = [int(value or '0') for value in parameters.split(';')]
        index = 0
        while index < len(codes):
            code = codes[index]
            index += 1
            if code in (0, 39):
                self._ansi_color = None
            elif 30 <= code <= 37:
                self._ansi_color = ANSI_COLORS[code - 30]
            elif 90 <= code <= 97:
                self._ansi_color = ANSI_COLORS[code - 90 + 8]
            elif code in (38, 48):
                if index < len(codes) and codes[index] == 5:
                    if index + 1 < len(codes) and 0 <= codes[index + 1] <= 255 and code == 38:
                        self._ansi_color = ansi_palette(codes[index + 1])
                    index += 2
                elif index < len(codes) and codes[index] == 2:
                    rgb = codes[index + 1:index + 4]
                    if len(rgb) == 3 and all(0 <= part <= 255 for part in rgb) and code == 38:
                        self._ansi_color = '#{:02X}{:02X}{:02X}'.format(*rgb)
                    index += 4

    def _segment(self, text, stamp):
        if text:
            color = self._line_color or self._ansi_color
            yield (text if self._line_open else stamp + text), color
            self._line_open = not text.endswith('\n')

    def _format(self, text, stamp, final):
        parts = (self._tag_tail + text).split('\n')
        self._tag_tail = ''
        for index, part in enumerate(parts):
            terminated = index < len(parts) - 1
            if not terminated and not final:
                pending = PARTIAL_STYLE_TAG.search(part, max(0, len(part) - 66))
                if pending:
                    self._tag_tail = pending.group()
                    part = part[:pending.start()]
            position = 0
            for marker in STYLE_TAG.finditer(part):
                yield from self._segment(part[position:marker.start()], stamp)
                if marker.group(1) is not None and self._line_color is None:
                    self._line_color = f'#{int(marker.group(1)) & 0xFFFFFF:06X}'
                if marker.group(2) is not None:
                    self._sgr(marker.group(2))
                position = marker.end()
            remainder = part[position:] + ('\n' if terminated else '')
            yield from self._segment(remainder, stamp)
            if terminated:
                self._line_color = None
