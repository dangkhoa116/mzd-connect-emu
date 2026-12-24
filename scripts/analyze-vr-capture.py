#!/usr/bin/env python3
"""Decode a bounded generic-FE page prefix; recognition never proves execution.

Only LOAD_STATE, NOP and STALL are advanced. No links are followed and no data
after the stopped instruction is decoded. A short packet or control-flow
boundary is an explicit partial result, not a successful execution claim.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct

PAGE_WORDS = 1024
KERNEL_WORDS = 77


def _uint32(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f'{label} must be a uint32 integer or integer string')
    try:
        number = int(value, 0) if isinstance(value, str) else value
    except ValueError as error:
        raise ValueError(f'{label} is not an integer') from error
    if not 0 <= number <= 0xffffffff:
        raise ValueError(f'{label} outside uint32 range')
    return number


def _hex(value):
    return None if value is None else f'0x{value:08x}'


def _kernel_snapshot(table):
    missing = [index for index, value in enumerate(table) if value is None]
    result = {'complete': not missing, 'missing_word_indices': missing,
              'words': [_hex(value) for value in table],
              'coefficient_format': 'signed 1.14', 'rows': None,
              'row_sums': None, 'all_rows_normalized_16384': None,
              'first_306_bytes_sha256': None,
              'padding_halfword_raw': None if table[76] is None else table[76] >> 16,
              'execution_proven': False}
    if missing:
        return result
    raw = struct.pack('<77I', *table)
    coefficients = struct.unpack('<153h', raw[:306])
    rows = [list(coefficients[index:index+9]) for index in range(0, 153, 9)]
    result.update(rows=rows, row_sums=[sum(row) for row in rows],
                  first_306_bytes_sha256=hashlib.sha256(raw[:306]).hexdigest(),
                  all_rows_normalized_16384=all(sum(row) == 16384 for row in rows))
    return result


def _geometry(state, kick):
    def point(address):
        value = state.get(address)
        return {'raw': _hex(value),
                'x': None if value is None else value & 0xffff,
                'y': None if value is None else value >> 16}
    start = None if kick is None else kick & 3
    return {'kick_raw': _hex(kick), 'start_masked': None if kick is None else bool(kick & 8),
            'kick_axis': None if kick is None or kick & 8 else {0: 'horizontal', 1: 'vertical',
                                              2: 'one-pass'}.get(start, 'unknown'),
            'source_bbox_tl': point(0x1298), 'source_bbox_br': point(0x129c),
            'source_origin_16_16_raw': {'x': _hex(state.get(0x12a0)),
                                        'y': _hex(state.get(0x12a4))},
            'target_window_tl': point(0x12a8), 'target_window_br': point(0x12ac),
            'stretch_15_16_raw': {'x': _hex(state.get(0x1220)),
                                   'y': _hex(state.get(0x1224))},
            'vr_config_ex_raw': _hex(state.get(0x12e4))}


def analyze_capture(report):
    """Return JSON-ready evidence, raising ValueError only for malformed input.

    A capture may have 1..1024 words, but must contain the stated stop header.
    Missing payload, WAIT/LINK/END or unknown opcodes return a partial result.
    The page need not be the true command-buffer start: prefix execution and
    predecessor state are consequently never claimed, even for complete decode.
    """
    if not isinstance(report, dict) or not isinstance(report.get('gpu_stop'), dict):
        raise ValueError('report.gpu_stop must be an object')
    stop = report['gpu_stop']
    for field in ('command_page_base', 'command_page_words', 'pc', 'header', 'result'):
        if field not in stop:
            raise ValueError(f'gpu_stop.{field} is required')
    base = _uint32(stop['command_page_base'], 'command_page_base')
    pc = _uint32(stop['pc'], 'pc')
    header = _uint32(stop['header'], 'header')
    status = _uint32(stop['result'], 'result')
    words = stop['command_page_words']
    if not isinstance(words, list) or not 1 <= len(words) <= PAGE_WORDS:
        raise ValueError('command_page_words must contain 1..1024 words')
    words = [_uint32(value, f'command_page_words[{index}]')
             for index, value in enumerate(words)]
    if base & 0xfff or base + 4096 > 0x100000000:
        raise ValueError('command_page_base must describe a uint32-aligned 4KiB page')
    if pc & 7 or not base <= pc <= base + 4096 - 8:
        raise ValueError('stop pc must be 64-bit aligned inside the page')
    stop_index = (pc-base)//4
    if stop_index >= len(words):
        raise ValueError('capture does not contain stop header')
    if words[stop_index] != header:
        raise ValueError('stop header does not match captured page')

    output = {'schema': 'cmu-vr-capture-v1', 'recognition_only': True,
              'execution_supported': False, 'execution_proven': False,
              'rendering_validated': False,
              'execution_unknown_reason': 'snapshot decoding is not execution evidence',
              'prefix_execution_proven': False, 'predecessor_state_known': False,
              'command_page_base': _hex(base), 'captured_words': len(words),
              'stopped_pc': _hex(pc), 'stopped_header': _hex(header),
              'stopped_result': status, 'stop_header_matches': True,
              'stop_reached': False, 'prefix_decode_complete': False,
              'partial_reason': None, 'packets': [], 'state_by_byte_address': {},
              'kernel_snapshots': [], 'vr_writes': []}
    state, table = {}, [None] * KERNEL_WORDS
    index = 0
    while index <= stop_index:
        address = base + index*4
        command = words[index]
        opcode = command >> 27
        at_stop = index == stop_index
        packet = {'pc': _hex(address), 'header': _hex(command), 'opcode': opcode,
                  'at_stop': at_stop, 'execution_proven': False}
        output['packets'].append(packet)
        if at_stop:
            output['stop_reached'] = True
        if opcode == 1:
            count = (command >> 16) & 0x3ff
            if count == 0:
                raise ValueError(f'zero LOAD_STATE count at {_hex(address)}')
            first = (command & 0xffff)*4
            if first//4 + count > 0x10000:
                raise ValueError(f'LOAD_STATE register range overflow at {_hex(address)}')
            length = (1 + count + 1) & ~1
            packet.update(kind='LOAD_STATE', first_byte_address=f'0x{first:04x}',
                          count=count, fixed_point=bool(command & (1 << 26)))
        elif opcode in (3, 9):
            length = 2
            packet['kind'] = {3: 'NOP', 9: 'STALL'}[opcode]
            if command & 0x07ffffff:
                raise ValueError(f'reserved {packet["kind"]} header bits at {_hex(address)}')
        else:
            kind = {2: 'END', 7: 'WAIT', 8: 'LINK'}.get(opcode, 'UNKNOWN')
            packet['kind'] = kind
            output['partial_reason'] = f'{kind.lower()}-boundary'
            break
        if index < stop_index < index + length:
            raise ValueError('stop pc lies inside an earlier packet')
        if index + length > len(words):
            packet['complete'] = False
            output['partial_reason'] = f'truncated-{packet["kind"].lower()}'
            break
        packet['complete'] = True
        if opcode == 1:
            touched_kernel = False
            for offset in range(count):
                register = first + offset*4
                value = words[index + 1 + offset]
                state[register] = value
                if 0x1800 <= register <= 0x1930:
                    table[(register-0x1800)//4] = value
                    touched_kernel = True
                if register == 0x1294:
                    output['vr_writes'].append({
                        'packet_pc': _hex(address), 'at_stop': at_stop,
                        'execution_proven': False, 'execution_supported': False,
                        'unknown_reason': 'VR pixel, edge and rounding semantics unsupported',
                        'geometry': _geometry(state, value),
                        'active_kernel': _kernel_snapshot(table)})
            if touched_kernel:
                output['kernel_snapshots'].append({
                    'packet_pc': _hex(address), 'at_stop': at_stop,
                    'table': _kernel_snapshot(table)})
        elif opcode == 9:
            packet['argument'] = _hex(words[index+1])
        if at_stop:
            output['prefix_decode_complete'] = True
            break
        index += length
    output['state_by_byte_address'] = {f'0x{address:04x}': _hex(value)
                                       for address, value in sorted(state.items())}
    output['active_kernel'] = _kernel_snapshot(table)
    output['geometry'] = _geometry(state, state.get(0x1294))
    output['decoded_packet_count'] = len(output['packets'])
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path,
                        help='new output file; existing paths are never overwritten')
    args = parser.parse_args()
    try:
        result = analyze_capture(json.loads(args.trace.read_text(encoding='utf-8')))
        with args.out.open('x', encoding='utf-8') as destination:
            json.dump(result, destination, indent=2, sort_keys=True)
            destination.write('\n')
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
