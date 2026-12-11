"""Bounded line assembly and formatting for live text output."""

import re
from datetime import datetime


MAX_LINE_CHARS = 65_536
COLOR_TAG = re.compile(r'BDSCOL\(([0-9]{1,8})\)', re.IGNORECASE)
PARTIAL_COLOR_TAG = re.compile(
    r'(?:B|BD|BDS|BDSC|BDSCO|BDSCOL|BDSCOL\([0-9]{0,8})\Z', re.IGNORECASE
)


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
        self._color = None
        self._tag_tail = ''

    def feed(self, text, terms=(), keep_matches=False, timestamps=False, final=False):
        """Yield text and color pairs for the terminal and its text capture."""
        stamp = datetime.now().strftime('[%Y-%m-%d %H:%M:%S.%f')[:-3] + '] ' if timestamps else ''
        if not terms:
            yield from self._format(self._lines.take_pending() + text, stamp, final)
            return

        if self._line_open or self._tag_tail or self._color is not None:
            # Finish any line that was already streaming when the filter was enabled.
            fragment, newline, text = text.partition('\n')
            yield from self._format(fragment + newline, stamp, final)

        for line in self._lines.feed(text):
            if line is None:
                yield f'[Skipped an input line over {self._lines.limit:,} characters.]\n', None
            elif any(term in line for term in terms) == keep_matches:
                yield from self._format(line, stamp, final=True)
        if final:
            self._lines.take_pending()

    def _format(self, text, stamp, final):
        parts = (self._tag_tail + text).split('\n')
        self._tag_tail = ''
        for index, part in enumerate(parts):
            terminated = index < len(parts) - 1
            if not terminated and not final:
                # Only a short suffix can become a color marker in the next chunk.
                pending = PARTIAL_COLOR_TAG.search(part, max(0, len(part) - 15))
                if pending:
                    self._tag_tail = pending.group()
                    part = part[:pending.start()]
            mark = COLOR_TAG.search(part)
            if mark and self._color is None:
                self._color = f'#{int(mark.group(1)) & 0xFFFFFF:06X}'
            if mark:
                part = COLOR_TAG.sub('', part)
            if terminated:
                part += '\n'
            if part:
                yield (part if self._line_open else stamp + part), self._color
                self._line_open = not terminated
            if terminated:
                self._color = None
