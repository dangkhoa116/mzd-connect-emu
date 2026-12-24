"""Publish selected lab observations; never copy raw GPS, auth or updater logs."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def collect(run):
    observations = []
    for path in sorted(Path(run).glob('*-lab-private.log')):
        raw = path.read_bytes()
        text = raw.decode(errors='replace')
        sections, active = {}, None
        for line in text.splitlines():
            if line.startswith('FILE '):
                active = line[5:]; sections[active] = []
            elif active: sections[active].append(line)
        row = {'snapshot':path.name,'private_snapshot_sha256':hashlib.sha256(raw).hexdigest()}
        for name,label in [('/tmp/speedmap/data.json','data'),('/tmp/speedmap/update.json','update')]:
            if not sections.get(name): continue
            value = json.loads(sections[name][0])
            if label == 'data':
                safe = {key:value[key] for key in ('seq','db','nodb','over') if key in value}
                for obj,keys in [('gps',('ok','kmh','hdg','src')),('road',('limit',)),('cam',('dist','kind','limit','type'))]:
                    if obj in value:
                        safe[obj] = {key:value[obj][key] for key in keys if key in value[obj]}
                if value.get('road',{}).get('name') == 'EMU TEST ROAD': safe['road']['name'] = 'EMU TEST ROAD'
                row[label] = safe
            else:
                row[label] = {key:value[key] for key in ('t','state','msg','installed','server') if key in value}
        carrier = sections.get('/sys/class/net/eth0/carrier',[])
        if carrier: row['carrier'] = carrier[0] == '1'
        route = sections.get('/proc/net/route',[])
        row['default_route_present'] = any(len(line.split()) > 1 and line.split()[1] == '00000000' for line in route[1:])
        match = re.search(r'^SHA256\([^\n]*\)= ([0-9a-f]{64})$',text,re.M)
        if match: row['map_sha256'] = match[1]
        version = sections.get('/data_persist/speedmap/version',[])
        if version and version[0].isdigit(): row['installed_version'] = int(version[0])
        log = '\n'.join(sections.get('/tmp/speedmap/update.log',[]))
        row['tls_clock_fix_observed'] = 'curl runs on the head unit' in log
        row['mbedtls_future_certificate_rejected'] = 'mbedTLS: The certificate validity starts in the future' in log
        observations.append(row)
    return {'scope':'Selected synthetic LDS/network/updater observations; UI requires separate visual inspection',
            'observations':observations}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    args = parser.parse_args()
    result = collect(args.run)
    if not result['observations']: raise SystemExit('No lab snapshots')
    with args.out.open('x') as stream: json.dump(result,stream,indent=2);stream.write('\n')
    print('Collected',len(result['observations']),'sanitized observations')
