// Direct links to a tree (software/firmware/PROTOCOL.md): JSON control on UDP
// 5577, DDP pixels on 4048.
//
// * UdpLink: the OS brought the tree's USB network up (iOS / iPadOS use it as a
//   USB Ethernet adapter and get 10.77.N.2 from the tree's DHCP server).
// * UsbLink (usb_link.dart): Android, user-space CDC-NCM over USB host.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'geometry.dart';

const portCtrl = 5577, portDdp = 4048;

class TreeError implements Exception {
  final String message;
  TreeError(this.message);
  @override
  String toString() => message;
}

abstract class TreeLink {
  final _pending = <int, Completer<Map<String, dynamic>>>{};
  final _telemetry = StreamController<Map<String, dynamic>>.broadcast();
  int _nextId = 1, _ddpSeq = 0;
  bool closed = false;

  /// "USB", "USB Ethernet" ...
  String get kind;
  String get address;
  Stream<Map<String, dynamic>> get telemetry => _telemetry.stream;

  Future<void> sendCtrl(Uint8List data);
  Future<void> sendDdp(Uint8List data);
  Future<void> close() async {
    closed = true;
    await _telemetry.close();
  }

  void onCtrl(Uint8List data) {
    Map<String, dynamic> msg;
    try {
      msg = jsonDecode(utf8.decode(data)) as Map<String, dynamic>;
    } catch (_) {
      return;
    }
    final c = _pending[msg['id']];
    if (c != null && !c.isCompleted) {
      c.complete(msg);
    } else if (msg['t'] == 'telemetry' && !_telemetry.isClosed) {
      _telemetry.add(msg);
    }
  }

  Future<Map<String, dynamic>> cmd(String cmd,
      {Map<String, dynamic> args = const {},
      Duration timeout = const Duration(milliseconds: 600),
      int retries = 2}) async {
    if (closed) throw TreeError('not connected');
    final id = _nextId++;
    final data = Uint8List.fromList(utf8.encode(jsonEncode({'cmd': cmd, 'id': id, ...args})));
    for (var i = 0; i <= retries; i++) {
      final c = Completer<Map<String, dynamic>>();
      _pending[id] = c;
      try {
        await sendCtrl(data);
        return await c.future.timeout(timeout);
      } on TimeoutException {
        continue;
      } catch (e) {
        if (i == retries) throw TreeError('$e');
      } finally {
        _pending.remove(id);
      }
    }
    throw TreeError("no reply to '$cmd'");
  }

  Future<Map<String, dynamic>> check(String c,
      {Map<String, dynamic> args = const {}, Duration? timeout, int retries = 2}) async {
    final r = await cmd(c,
        args: args, timeout: timeout ?? const Duration(milliseconds: 600), retries: retries);
    if (r['ok'] != true) throw TreeError('$c: ${r['err']}');
    return r;
  }

  /// One full frame on DDP (pixel order = LED index).
  void sendFrame(List<Rgb> colors) {
    final payload = Uint8List(colors.length * 3);
    for (var i = 0; i < colors.length; i++) {
      payload[3 * i] = colors[i].$1;
      payload[3 * i + 1] = colors[i].$2;
      payload[3 * i + 2] = colors[i].$3;
    }
    final hdr = Uint8List(10);
    final v = ByteData.sublistView(hdr);
    hdr[0] = 0x41;
    hdr[1] = _ddpSeq++ & 0x0F;
    hdr[2] = 0x0B;
    hdr[3] = 1;
    v.setUint32(4, 0);
    v.setUint16(8, payload.length);
    sendDdp(Uint8List.fromList(hdr + payload));
  }
}

// ---- the OS network stack (iOS USB Ethernet, or any network) ------------------------------

class UdpLink extends TreeLink {
  final InternetAddress tree;
  @override
  final String kind;
  late RawDatagramSocket _sock;

  UdpLink._(this.tree, this.kind);

  @override
  String get address => tree.address;

  static Future<UdpLink> open(String host, {String kind = 'USB Ethernet'}) async {
    final l = UdpLink._(InternetAddress(host), kind);
    l._sock = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    l._sock.listen((e) {
      if (e != RawSocketEvent.read) return;
      Datagram? d;
      while ((d = l._sock.receive()) != null) {
        if (d!.port == portCtrl) l.onCtrl(d.data);
      }
    });
    return l;
  }

  @override
  Future<void> sendCtrl(Uint8List data) async {
    if (_sock.send(data, tree, portCtrl) == 0) throw TreeError('network not ready');
  }

  @override
  Future<void> sendDdp(Uint8List data) async => _sock.send(data, tree, portDdp);

  @override
  Future<void> close() async {
    _sock.close();
    await super.close();
  }

  /// Trees on the OS network: an interface with 10.77.N.x (x != 1) -> tree 10.77.N.1.
  static Future<List<String>> findTrees() async {
    try {
      final ifs = await NetworkInterface.list(type: InternetAddressType.IPv4);
      final out = <String>{};
      for (final i in ifs) {
        for (final a in i.addresses) {
          final p = a.address.split('.');
          if (p.length == 4 && p[0] == '10' && p[1] == '77' && p[3] != '1') {
            out.add('10.77.${p[2]}.1');
          }
        }
      }
      return out.toList();
    } catch (_) {
      return [];
    }
  }
}
