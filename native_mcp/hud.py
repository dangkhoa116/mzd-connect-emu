"""Bounded HUD receiver at the observed OEM VIP output, not a physical ECU."""
from collections import deque
import copy

PATH = '/com/jci/vbs/navi'
MSG1 = 'SetHUDDisplayMsgReq'
MSG2 = 'SetHUD_Display_Msg2'
INTERFACES = {MSG1:'com.jci.vbs.navi', MSG2:'com.jci.vbs.navi.tmc'}
FIELDS = ('icon','distance_raw','unit','speed_limit','speed_unit','sync')


def guidance(wire, road=''):
    # Explicit sender profile, matching this checkout's VN CarPlay sender.
    # OEM setters forward raw values; that alone does not prove ECU scaling.
    return {'type':'guidance','schema':2,'distance_encoding':'display',
            'icon':wire['icon'],'distance':wire['distance_raw']/10,
            'unit':wire['unit'],'speed_limit':wire['speed_limit'],
            'speed_unit':wire['speed_unit'],'sync':wire['sync'],'road':road,
            'clear':not (wire['icon'] or wire['distance_raw'] or wire['speed_limit'] or road.strip()),
            'sign_only':wire['icon']==0 and (wire['speed_limit']>0 or bool(road.strip())),
            'wire':dict(wire),
            'profile':'cmu150-vn-sender-tenths','physical_scaling_verified':False}


class HudReceiver:
    """Decode DE5E/DE5F packets observed after OEM VBS/VIM serialization.

    Text grouping/expiry is declared receiver policy, not recovered ECU code.
    Five UTF-16 code units per chunk; length and sequence share the third byte.
    """
    def __init__(self, generation='unselected'):
        self.generation=generation;self.cursor=0
        self.events=deque(maxlen=128);self.current=None;self.pending=None
        self.text=None;self.last_ms=None;self.observed_ms=None;self.current_ms=None
        self.counters={key:0 for key in ('display','text_chunks','committed','invalid','mismatch','expired','wire_gap','disconnects')}

    def _event(self, kind, **values):
        self.events.append({'cursor':self.cursor,'kind':kind,**values})

    @staticmethod
    def validate(row):
        if not isinstance(row,dict):raise ValueError('Invalid HUD wire row')
        seq=row.get('sequence');ms=row.get('ms');payload=row.get('payload')
        if type(seq) is not int or seq<1 or type(ms) is not int or ms<0:
            raise ValueError('Invalid HUD wire sequence/time')
        if row.get('id')!=0x145:raise ValueError('Unexpected HUD VIP identifier')
        if not isinstance(payload,list) or len(payload)>14 or any(type(v) is not int or not 0<=v<=255 for v in payload):
            raise ValueError('Invalid HUD bytes')

    def advance(self, ms):
        if type(ms) is not int or ms<0 or (self.last_ms is not None and ms<self.last_ms):
            raise ValueError('Invalid HUD observation time')
        self.observed_ms=max(ms,self.observed_ms or 0)
        if ((self.pending and ms-self.pending[1]>2000) or
                (self.text and ms-self.text['ms']>2000)):
            self.pending=self.text=None;self.counters['expired']+=1

    def disconnect(self):
        if self.current is not None or self.pending is not None or self.text is not None:
            self.counters['disconnects']+=1
        self.current=self.pending=self.text=self.current_ms=None

    def feed(self, row):
        self.validate(row)
        seq=row['sequence'];ms=row['ms'];payload=row['payload']
        if seq<=self.cursor:return
        if self.last_ms is not None and ms<self.last_ms:raise ValueError('HUD time moved backwards within a generation')
        if seq!=self.cursor+1:
            self.counters['wire_gap']+=1;self.pending=self.text=self.current=self.current_ms=None
        self.cursor=seq
        self.last_ms=ms
        self.advance(ms)
        p=bytes(payload)
        if len(p)==10 and p[:2]==b'\xde\x5e':
            wire=dict(zip(FIELDS,(p[2],int.from_bytes(p[3:5],'little'),p[5],int.from_bytes(p[6:8],'little'),p[8],p[9])))
            if wire['sync']>7:
                self.counters['invalid']+=1;self.pending=self.text=None
                self._event('invalid_display_sync');return
            self.counters['display']+=1;self.pending=(wire,ms);self.text=None
            if self.current and self.current['sync']==wire['sync'] and self.current['icon']==wire['icon']:
                self.current=guidance(wire,self.current['road']);self.current_ms=ms
                self.pending=None;self.counters['committed']+=1
                self._event('guidance',cause='display_refresh',guidance=copy.deepcopy(self.current));return
            self._event('display_received',wire=wire)
        elif len(p)==14 and p[:2]==b'\xde\x5f':
            self.counters['text_chunks']+=1
            length,index,sync=p[2]>>3,p[2]&7,p[3]
            count=(length+4)//5
            if not 1<=length<=21 or not 1<=index<=count or sync>7:
                self.counters['invalid']+=1;self.text=None;self._event('invalid_text_chunk');return
            if index==1:self.text={'length':length,'sync':sync,'next':1,'bytes':bytearray(),'ms':ms}
            t=self.text
            if not t or t['length']!=length or t['sync']!=sync or t['next']!=index or ms-t['ms']>2000:
                self.counters['mismatch']+=1;self.text=None;self._event('text_order_mismatch');return
            t['bytes'].extend(p[4:14]);t['next']+=1
            if index==count:
                self.text=None
                try:road=bytes(t['bytes'][:length*2]).decode('utf-16-le').rstrip('\0')
                except UnicodeDecodeError:
                    self.counters['invalid']+=1;self._event('invalid_utf16');return
                wire=self.pending[0] if self.pending else (self.current or {}).get('wire')
                if not wire or wire['sync']!=sync:
                    self.counters['mismatch']+=1;self._event('text_sync_mismatch');return
                self.pending=None
                self.current=guidance(wire,road);self.current_ms=ms;self.counters['committed']+=1
                self._event('guidance',guidance=copy.deepcopy(self.current))
        else:
            self.counters['invalid']+=1;self._event('unsupported_packet')

    def ingest(self, snapshot):
        if not isinstance(snapshot,dict) or snapshot.get('schema')!=1 or snapshot.get('source')!='original-vim-vip':
            raise ValueError('Not an original VIM/VIP HUD snapshot')
        rows=snapshot.get('events')
        if not isinstance(rows,list) or len(rows)>128:raise ValueError('HUD wire buffer exceeds limit')
        # Validate the complete bounded snapshot before mutating the receiver.
        previous_seq=0;previous_ms=-1
        for row in rows:
            self.validate(row)
            if row['sequence']<=previous_seq or row['ms']<previous_ms:
                raise ValueError('Unordered HUD snapshot')
            if row['sequence']>self.cursor and self.last_ms is not None and row['ms']<self.last_ms:
                raise ValueError('HUD time moved backwards within a generation')
            previous_seq=row['sequence'];previous_ms=row['ms']
        for row in rows:self.feed(row)

    def status(self):
        return {'generation':self.generation,'cursor':self.cursor,'guidance':copy.deepcopy(self.current),
                'counters':dict(self.counters),'retained_events':len(self.events),
                'source':'original-vim-vip','scope':'Modeled receiver of OEM-serialized packets; ECU font/physics/timing unverified',
                'pairing_policy':'same sync, ordered text chunks, 2 s gap bound; modeled, not ECU code',
                'last_wire_ms':self.last_ms,'pair_pending':self.pending is not None,
                'guidance_age_ms':None if self.current_ms is None else max(0,(self.observed_ms or self.current_ms)-self.current_ms),
                'physical_hud_verified':False}

    def read_events(self, since=0, limit=64):
        if type(since) is not int or since<0 or type(limit) is not int or not 1<=limit<=128:raise ValueError('Invalid HUD cursor/limit')
        if since>self.cursor:
            return {'generation':self.generation,'events':[],'next_cursor':0,'history_lost':False,'cursor_reset_required':True}
        rows=[copy.deepcopy(x) for x in self.events if x['cursor']>since]
        return {'generation':self.generation,'events':rows[:limit],
                'next_cursor':rows[min(limit,len(rows))-1]['cursor'] if rows else since,
                'history_lost':bool(self.events and since<self.events[0]['cursor']-1),'cursor_reset_required':False}
