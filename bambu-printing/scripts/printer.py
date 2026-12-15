"""Read-only A1 MQTT reports. Discovery is passive and never establishes trust."""
import argparse
import getpass
import json
import os
import re
import socket
import ssl
import time
import warnings
from pathlib import Path

import paho.mqtt.client as mqtt


class State:
    def __init__(self):
        self.data = {}
        self.versions = {}

    def unavailable(self, reason):
        return {'phase': reason, 'outcome': 'unknown'}

    def update(self, message):
        for module in message.get('info', {}).get('module', []):
            self.versions[module['name']] = module.get('sw_ver')
        delta = message.get('print', {})
        if delta.get('gcode_state') == 'PREPARE' or self.data.get('gcode_state') == 'PREPARE':
            for key in ('mc_percent', 'layer_num', 'total_layer_num', 'mc_remaining_time'):
                self.data.pop(key, None)
        self.data.update(delta)
        raw = self.data.get('gcode_state', 'UNKNOWN')
        phase = {'PAUSE': 'paused', 'FAILED': 'stopped (cause unknown)',
                 'STOPPED': 'stopped (cause unknown)', 'CANCELLED': 'cancelled',
                 'CANCELED': 'cancelled', 'FINISH': 'finished'}.get(raw, raw.lower())
        fields = ('subtask_name', 'mc_percent', 'layer_num', 'total_layer_num',
                  'mc_remaining_time', 'bed_temper', 'bed_target_temper', 'nozzle_temper',
                  'nozzle_target_temper', 'hms', 'print_error', 'mc_print_stage', 'stg_cur')
        report = {k: self.data[k] for k in fields if k in self.data}
        ams = self.data.get('ams', {})
        current = int(ams.get('tray_now', 255))
        slots = {4 * int(unit['id']) + int(t['id']) + 1: t.get('tray_type')
                 for unit in ams.get('ams', []) for t in unit.get('tray', [])}
        return dict(report, phase=phase, provisional=raw == 'PREPARE', versions=self.versions,
                    slots=slots, active_slot=current + 1 if current + 1 in slots else None)


def requests():
    return [{'pushing': {'sequence_id': '1', 'command': 'pushall'}},
            {'info': {'sequence_id': '2', 'command': 'get_version'}}]


def pinned_context(serial, certificate):
    # Authenticate the printer's certificate name, not its changing DHCP address.
    pin = ssl.PEM_cert_to_DER_cert(certificate.read_text().strip())

    class PinnedSocket(ssl.SSLSocket):
        def do_handshake(self, *args, **kwargs):
            super().do_handshake(*args, **kwargs)
            if self.getpeercert(binary_form=True) != pin:
                raise ssl.SSLCertVerificationError('Printer certificate changed')

    class PrinterContext(ssl.SSLContext):
        def wrap_socket(self, sock, **kwargs):
            return super().wrap_socket(sock, **(kwargs | {'server_hostname': serial}))

    context = PrinterContext(ssl.PROTOCOL_TLS_CLIENT)
    context.sslsocket_class = PinnedSocket
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.load_verify_locations(cadata=pin)
    return context


def discover():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('', 2021))
        listener.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                            socket.inet_aton('239.255.255.250') + bytes(4))
        end = time.monotonic() + 15
        while (remaining := end - time.monotonic()) > 0:
            listener.settimeout(remaining)
            try:
                data, address = listener.recvfrom(8192)
            except TimeoutError:
                break
            if b'bambulab' in data.lower():
                print('Unverified candidate:', address[0], flush=True)


def read(args, context, password):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
    client.tls_set_context(context)
    client.username_pw_set('bblp', password)
    topic = f'device/{args.serial}/'
    state = State()
    last = time.monotonic()
    ready = None
    refused = False

    def connected(c, userdata, flags, reason, properties):
        nonlocal refused
        if reason.is_failure:
            refused = True
            return
        c.subscribe(topic + 'report')
        for request in requests():
            c.publish(topic + 'request', json.dumps(request))

    def received(c, userdata, packet):
        nonlocal last, ready
        if packet.retain:
            return
        message = json.loads(packet.payload)
        report = state.update(message)
        now = time.monotonic()
        if message.get('print') and report['phase'] != 'unknown':
            last = now
            if ready is None:
                ready = now
        if ready is not None:
            print(json.dumps(report), flush=True)

    client.on_connect = connected
    client.on_message = received
    try:
        client.connect(args.host, 8883, keepalive=15)
        while client.loop(timeout=1) == mqtt.MQTT_ERR_SUCCESS:
            if refused:
                return 'refused'
            now = time.monotonic()
            if now - last > 30:
                return 'stale'
            if args.action == 'status' and ready is not None and (state.versions or now - ready > 3):
                return 'ok'
        return 'refused' if refused else 'lost'
    except ssl.SSLError:
        raise
    except OSError:
        return 'lost'
    finally:
        client.disconnect()


def access_code():
    code = os.environ.pop('BAMBU_CODE', None)
    if code:
        return code
    warnings.simplefilter('error', getpass.GetPassWarning)
    return getpass.getpass('Local access code: ')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('discover', help='listen for local announcements for 15 seconds')
    for action in ('status', 'watch'):
        sub = commands.add_parser(action, help='read once' if action == 'status' else 'read until Ctrl-C')
        sub.add_argument('--host', required=True)
        sub.add_argument('--serial', required=True, help='printer certificate name and device ID')
        sub.add_argument('--cert', type=Path, required=True, help='independently verified printer leaf PEM')
    args = parser.parse_args()
    if args.action == 'discover':
        return discover()
    if not re.fullmatch('[a-zA-Z0-9]+', args.serial):
        parser.error('invalid serial')
    context = pinned_context(args.serial, args.cert)
    password = access_code()
    for attempt in range(2):
        result = read(args, context, password)
        if result == 'ok':
            return
        print(json.dumps(State().unavailable(result)), flush=True)
        if result == 'refused':
            break
        if not attempt:
            time.sleep(2)
    raise SystemExit('No confirmed live status; outcome unresolved')


if __name__ == '__main__':
    main()
