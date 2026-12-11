"""Validation for connection fields and terminal input."""

import re


RX_MODES = {'ASCII': 'asc', 'UTF-8': 'utf-8', 'Hex': 'hex'}
LINE_ENDINGS = {'None': '', 'LF': '\n', 'CRLF': '\r\n', 'CR': '\r'}
ANNOTATION = re.compile(r'\([^)]*\)|\uFF08[^\uFF09]*\uFF09')
MAX_SEND_BYTES = 1_048_576


def parse_rtt_range(value):
    text = value.strip()
    if not text:
        return None, 0
    match = re.fullmatch(r'(0[xX][0-9a-fA-F]{1,8})(?:\s+(0[xX][0-9a-fA-F]{1,8}))?', text)
    if match is None:
        raise ValueError('Enter a hexadecimal RTT address with an optional search size.')
    start = int(match.group(1), 16)
    size = int(match.group(2), 16) if match.group(2) else 0
    if start % 4 or size % 4 or (match.group(2) and size == 0):
        raise ValueError('Align the RTT address and search size to 4 bytes.')
    if start + size > 2**32:
        raise ValueError('Keep the RTT search range within the 32-bit address space.')
    return start, size


def parse_tx(text, mode, line_ending, strip_annotations=True):
    if mode == 'Hex':
        fields = text.split()
        if len(fields) == 1 and re.fullmatch(r'[0-9a-fA-F]{4,}', fields[0]):
            try:
                payload = bytes.fromhex(fields[0])
            except ValueError as error:
                raise ValueError('Enter complete hexadecimal byte pairs.') from error
        else:
            if any(re.fullmatch(r'[0-9a-fA-F]{1,2}', field) is None for field in fields):
                raise ValueError('Enter hexadecimal bytes such as 01 0A FF.')
            payload = bytes(int(field, 16) for field in fields)
    else:
        if strip_annotations:
            text = ANNOTATION.sub('', text).strip()
        payload = (text + line_ending).encode('utf-8')
    if len(payload) > MAX_SEND_BYTES:
        raise ValueError('Send up to 1 MiB at a time.')
    return payload


def trace_names(text):
    return [name.strip() for name in text.split('&&') if name.strip()]
