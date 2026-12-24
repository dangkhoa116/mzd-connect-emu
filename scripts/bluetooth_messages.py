"""The message side of the made-up phone (MAP): folders, a list, single messages, sending, and news of a new one.

The phone serves its messages to the car. For news it calls the car's own notification service.
"""
import struct
import time

SERVER = bytes.fromhex('bb582b40420c11dbb0de0800200c9a66')
NEWS = bytes.fromhex('bb582b41420c11dbb0de0800200c9a66')
FOLDERS = {'': ['telecom'], 'telecom': ['msg'], 'telecom/msg': ['inbox', 'outbox', 'sent', 'deleted', 'draft']}
HEAD = '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\r\n'


def escape(value):
    return value.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def fields(data):
    """The application parameters of a request: {tag: bytes}."""
    values, at = {}, 0
    while at + 2 <= len(data):
        values[data[at]] = data[at + 2:at + 2 + data[at + 1]]
        at += 2 + data[at + 1]
    return values


def field(tag, value):
    return bytes([tag, len(value)]) + value


class Messages:
    def __init__(self, phone, contacts):
        self.phone, self.contacts, self.place, self.wanted = phone, contacts, '', False
        self.kept = {name: [] for name in FOLDERS['telecom/msg']}
        self.last = 0x100
        self.add('inbox', contacts[0], 'Meet at the garage at five?', '20261224T080000')
        self.add('inbox', contacts[1], 'The parts are here.', '20261224T083000', read=True)

    def add(self, folder, contact, text, when=None, read=False):
        self.last += 1
        message = {'handle': f'{self.last:016X}', 'contact': contact, 'text': text, 'read': read, 'folder': folder,
                   'when': when or time.strftime('%Y%m%dT%H%M%S')}
        self.kept[folder].insert(0, message)
        return message

    def find(self, name):
        return next((m for box in self.kept.values() for m in box if m['handle'] == name.upper().zfill(16)), None)

    def reply(self):
        """What the car sent last."""
        return self.kept['sent'][0]['text'] if self.kept['sent'] else None

    # --- what the car asks -------------------------------------------------------------------
    def path(self, up, name):
        if up:
            self.place = self.place.rpartition('/')[0]
        elif not name:
            self.place = ''
            return True
        if not name:
            return True
        if name not in FOLDERS.get(self.place, []):
            return False
        self.place = (self.place + '/' + name).strip('/')
        return True

    def get(self, kind, name, values):
        """(body, application parameters), or None to refuse."""
        count = int.from_bytes(values.get(1, b'\4\0'), 'big')
        first = int.from_bytes(values.get(2, b'\0'), 'big')
        if kind == 'x-obex/folder-listing':
            names = FOLDERS.get(self.place, [])
            if not count:
                return b'', field(0x11, struct.pack('>H', len(names)))
            return (HEAD + '<!DOCTYPE folder-listing SYSTEM "obex-folder-listing.dtd">\r\n<folder-listing version="1.0">' +
                    ''.join(f'<folder name="{n}"/>' for n in names[first:first + count]) + '</folder-listing>').encode(), b''
        if kind == 'x-bt/MAP-msg-listing':
            box = self.kept.get((self.place + '/' + (name or '')).strip('/').rpartition('/')[2])
            if box is None:
                return None
            status = values.get(6, b'\0')[0]            # 1 unread only, 2 read only
            chosen = [m for m in box if not status or m['read'] == (status == 2)]
            extra = (field(0x0d, bytes([any(not m['read'] for m in box)])) +
                     field(0x19, time.strftime('%Y%m%dT%H%M%S').encode()) + field(0x12, struct.pack('>H', len(chosen))))
            if not count:
                return b'', extra
            self.phone.note('message list', name or self.place, 'sent')
            return (HEAD + '<MAP-msg-listing version="1.0">' + ''.join(map(self.line, chosen[first:first + count])) +
                    '</MAP-msg-listing>').encode(), extra
        if kind == 'x-bt/message':
            message = self.find(name)
            if message:
                self.phone.note('message', message['handle'][-4:], 'sent')
                return self.whole(message), b''
        return None

    @staticmethod
    def line(message):
        last, first, number = message['contact']
        me, them = ('Lab phone', '0900000000'), (f'{first} {last}', number)
        sender, receiver = (me, them) if message['folder'] in ('sent', 'outbox') else (them, me)
        return (f'<msg handle="{message["handle"]}" subject="{escape(message["text"][:40])}" datetime="{message["when"]}" '
                f'sender_name="{escape(sender[0])}" sender_addressing="{sender[1]}" recipient_name="{escape(receiver[0])}" '
                f'recipient_addressing="{receiver[1]}" type="SMS_GSM" size="{len(message["text"].encode())}" text="yes" '
                f'reception_status="complete" attachment_size="0" priority="no" read="{"yes" if message["read"] else "no"}" '
                f'sent="{"yes" if message["folder"] == "sent" else "no"}" protected="no"/>')

    @staticmethod
    def whole(message):
        last, first, number = message['contact']
        body = f'BEGIN:MSG\r\n{message["text"]}\r\nEND:MSG\r\n'
        return (f'BEGIN:BMSG\r\nVERSION:1.0\r\nSTATUS:{"READ" if message["read"] else "UNREAD"}\r\nTYPE:SMS_GSM\r\n'
                f'FOLDER:telecom/msg/{message["folder"]}\r\nBEGIN:VCARD\r\nVERSION:2.1\r\nN:{last};{first}\r\nTEL:{number}\r\n'
                f'END:VCARD\r\nBEGIN:BENV\r\nBEGIN:BBODY\r\nCHARSET:UTF-8\r\nLENGTH:{len(body.encode())}\r\n{body}'
                'END:BBODY\r\nEND:BENV\r\nEND:BMSG\r\n').encode()

    def put(self, kind, name, values, body):
        """The answer's name for what was put, '' for none, or None to refuse."""
        if kind == 'x-bt/MAP-NotificationRegistration':
            self.wanted = values.get(0x0e, b'\0') == b'\1'
            self.phone.note('the car', 'wants' if self.wanted else 'wants no', 'news of messages')
            self.phone.news(self.wanted)
            return ''
        if kind == 'x-bt/MAP-messageUpdate':
            return ''
        if kind == 'x-bt/messageStatus':
            message = self.find(name)
            if not message:
                return None
            on = values.get(0x18, b'\0') == b'\1'
            if values.get(0x17, b'\0') == b'\0':
                message['read'] = on
                self.phone.note('message', message['handle'][-4:], 'read' if on else 'unread')
            else:
                self.kept[message['folder']].remove(message)
                message['folder'] = 'deleted' if on else 'inbox'
                self.kept[message['folder']].insert(0, message)
                self.phone.note('message', message['handle'][-4:], 'deleted' if on else 'restored')
            return ''
        if kind == 'x-bt/message':
            text = body.decode(errors='replace').replace('\r\n', '\n')
            said = text.partition('BEGIN:MSG\n')[2].rpartition('\nEND:MSG')[0]
            number = next((line.partition(':')[2] for line in text.partition('BEGIN:BENV')[2].split('\n')
                           if line.upper().startswith('TEL')), '')
            if not said or not number:
                return None
            contact = next((c for c in self.contacts if c[2] == number), ('', number, number))
            message = self.add('sent', contact, said, read=True)
            self.phone.note('the car sends a message to', number)
            return message['handle']
        return None

    # --- news --------------------------------------------------------------------------------
    @staticmethod
    def report(message, kind='NewMessage'):
        return (HEAD + f'<MAP-event-report version="1.0"><event type="{kind}" handle="{message["handle"]}" '
                f'folder="telecom/msg/{message["folder"]}" msg_type="SMS_GSM"/></MAP-event-report>').encode()
