"""Strict live OEM D-Bus request preview, distinct from VIM/VIP output proof."""
from collections import OrderedDict
import json
import re
import subprocess
import sys
import time
from native_mcp.hud import PATH, MSG1, MSG2, INTERFACES, FIELDS, guidance
MSG1_MEMBER,MSG2_MEMBER=MSG1,MSG2
MSG1_IFACE,MSG2_IFACE=INTERFACES[MSG1],INTERFACES[MSG2]
MATCH_RULES=[f"type='method_call',path='{PATH}',interface='{iface}',member='{member}'" for member,iface in INTERFACES.items()]
MERGE_WINDOW_S=2.0


def parse_blocks(lines):
    """Emit when the outer struct closes; never await another message/EOF."""
    meta=None;body=[];opened=False
    for line in lines:
        if len(line)>65536:raise ValueError('HUD monitor line exceeds limit')
        text=line.strip()
        if text.startswith(('method call ','method return ','signal ','error ')):
            if meta:raise ValueError('Incomplete HUD struct before next message')
            opened=False;body=[]
            fields={key:re.search(r'\b'+key+r'=([^;\s]+)',line) for key in ('member','interface','path','sender','destination','serial')}
            fields={key:match.group(1) if match else '' for key,match in fields.items()}
            member=fields['member']
            meta=fields if text.startswith('method call ') and member in INTERFACES and fields['interface']==INTERFACES[member] and fields['path']==PATH else None
            if meta and not meta['sender']:raise ValueError('HUD call has no source identity')
        elif meta:
            if text=='struct {':
                if opened:raise ValueError('Nested HUD struct')
                opened=True
            elif text=='}':
                if not opened:raise ValueError('HUD struct was not opened')
                yield meta,body
                meta=None;body=[];opened=False
            elif text:
                if not opened or len(body)>=6:raise ValueError('Unexpected HUD body shape')
                body.append(text)
    if meta:raise ValueError('Truncated HUD struct')


def values(body, types):
    if len(body)!=len(types):raise ValueError('Unexpected HUD field count')
    result=[]
    for line,kind in zip(body,types):
        prefix=kind+' '
        if not line.startswith(prefix):raise ValueError('Unexpected HUD field type')
        text=line[len(prefix):].strip()
        if kind=='string':
            value=json.loads(text)
            if not isinstance(value,str) or len(value)>4096:raise ValueError('Invalid HUD text')
        else:
            if not re.fullmatch(r'(?:[0-9]+|0x[0-9a-fA-F]+)',text):raise ValueError('Invalid HUD unsigned value')
            value=int(text,16 if text.startswith('0x') else 10)
            if value>dict(byte=255,uint16=65535,uint32=4294967295)[kind]:raise ValueError('HUD integer overflow')
        result.append(value)
    return result


def merge_pairs(events, clock=time.monotonic):
    """Bounded request preview policy; source/path/destination/sync plus age."""
    pending=OrderedDict();current={}
    for meta,body in events:
        now=clock();origin=(meta['sender'],meta['destination'],meta['path'])
        for key in list(pending):
            if now-pending[key][1]>=MERGE_WINDOW_S:
                del pending[key]
                yield {'type':'diagnostic','reason':'expired_pair','source':'dbus-request-preview'}
        if meta['member']==MSG1:
            wire=dict(zip(FIELDS,values(body,('uint32','uint16','byte','uint16','byte','byte'))))
            pending[origin]=(wire,now);pending.move_to_end(origin)
            if len(pending)>64:
                old,_=pending.popitem(last=False);current.pop(old,None)
                yield {'type':'diagnostic','reason':'source_capacity','source':'dbus-request-preview'}
        else:
            road,sync=values(body,('string','byte'))
            pair=pending.pop(origin,None)
            if pair and pair[0]['sync']!=sync:
                yield {'type':'diagnostic','reason':'sync_mismatch','source':'dbus-request-preview'}
                continue
            if pair:wire=pair[0]
            elif origin in current and current[origin]['sync']==sync:wire=current[origin]
            else:
                yield {'type':'diagnostic','reason':'orphan_text','source':'dbus-request-preview'}
                continue
            current[origin]=wire
            if len(current)>64:current.pop(next(iter(current)))
            event=guidance(wire,road)
            event.update(source='dbus-request-preview',sender=meta['sender'],ts_monotonic=now,
                         forwarded_verified=False,physical_hud_verified=False)
            yield event


def monitor_command(address=None):
    return ['dbus-monitor']+([f'--address={address}'] if address else [])+MATCH_RULES


def main():
    proc=subprocess.Popen(monitor_command(sys.argv[1] if len(sys.argv)>1 else None),stdout=subprocess.PIPE,text=True,errors='strict')
    try:
        for event in merge_pairs(parse_blocks(proc.stdout)):
            print(json.dumps(event,ensure_ascii=False),flush=True)
    except KeyboardInterrupt:pass
    finally:
        proc.terminate()
        try:proc.wait(timeout=2)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
