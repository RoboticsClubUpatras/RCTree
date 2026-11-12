// User-space CDC-NCM with just enough Ethernet / ARP / IPv4 / UDP to talk to
// the tree. Android gives apps no way to use a USB network adapter the OS did
// not set up, so the app claims the tree's NCM interfaces itself and speaks the
// protocol directly (as software/firmware/scripts/ncm_inject_dfu.py does).
//
// The tree is 10.77.N.1 with MAC 02:52:54:<id>; the phone takes the host's
// address 10.77.N.2 with MAC 02:52:48:<id> and answers the tree's ARP requests.
import 'dart:async';
import 'dart:typed_data';

const _nthSig = 0x484D434E; // "NCMH"
const _ndp0 = 0x304D434E; // "NCM0"
const _ndp1 = 0x314D434E; // "NCM1"

/// Tree subnet number N from the 3 id bytes (firmware tree_id_net()).
int subnetFromId(List<int> id) => (((id[0] << 8) | id[1]) ^ id[2]) % 254 + 1;

int inetChecksum(Uint8List b, [int start = 0, int? end]) {
  end ??= b.length;
  var s = 0;
  for (var i = start; i + 1 < end; i += 2) {
    s += (b[i] << 8) | b[i + 1];
  }
  if ((end - start).isOdd) s += b[end - 1] << 8;
  while (s >> 16 != 0) {
    s = (s & 0xFFFF) + (s >> 16);
  }
  return ~s & 0xFFFF;
}

/// One Ethernet frame in one NTB16 (no zero-length packet needed).
Uint8List ntb16(Uint8List dgram, int seq) {
  const ndpOff = 12, dgOff = 28;
  var total = dgOff + dgram.length;
  if (total % 64 == 0) total += 1; // avoid needing a ZLP
  final out = Uint8List(total);
  final v = ByteData.sublistView(out);
  v.setUint32(0, _nthSig, Endian.little);
  v.setUint16(4, 12, Endian.little);
  v.setUint16(6, seq & 0xFFFF, Endian.little);
  v.setUint16(8, total, Endian.little);
  v.setUint16(10, ndpOff, Endian.little);
  v.setUint32(12, _ndp0, Endian.little);
  v.setUint16(16, 16, Endian.little);
  v.setUint16(18, 0, Endian.little);
  v.setUint16(20, dgOff, Endian.little);
  v.setUint16(22, dgram.length, Endian.little);
  // terminating (0, 0) entry at 24..27 is already zero
  out.setRange(dgOff, dgOff + dgram.length, dgram);
  return out;
}

/// Ethernet frames inside an NTB16 received from the tree.
List<Uint8List> parseNtb16(Uint8List b) {
  final out = <Uint8List>[];
  if (b.length < 12) return out;
  final v = ByteData.sublistView(b);
  if (v.getUint32(0, Endian.little) != _nthSig) return out;
  final blockLen = v.getUint16(8, Endian.little);
  final end = blockLen == 0 || blockLen > b.length ? b.length : blockLen;
  var ndp = v.getUint16(10, Endian.little);
  var guard = 0;
  while (ndp != 0 && ndp + 8 <= end && guard++ < 16) {
    final sig = v.getUint32(ndp, Endian.little);
    if (sig != _ndp0 && sig != _ndp1) break;
    final len = v.getUint16(ndp + 4, Endian.little);
    final next = v.getUint16(ndp + 6, Endian.little);
    for (var e = ndp + 8; e + 4 <= ndp + len && e + 4 <= end; e += 4) {
      final off = v.getUint16(e, Endian.little), ln = v.getUint16(e + 2, Endian.little);
      if (off == 0 || ln == 0) break;
      if (off + ln <= end) out.add(Uint8List.sublistView(b, off, off + ln));
    }
    ndp = next;
  }
  return out;
}

typedef UdpHandler = void Function(Uint8List payload, int srcPort);

class NcmStack {
  final Future<void> Function(Uint8List ntb) writeBulk;
  final Uint8List treeMac, hostMac;
  final Uint8List treeIp, hostIp;
  final _handlers = <int, UdpHandler>{};
  int _seq = 0, _ipId = 1;
  Future<void> _tail = Future.value();
  int rxFrames = 0, txFrames = 0;

  NcmStack({required this.writeBulk, required List<int> treeId})
      : treeMac = Uint8List.fromList([0x02, 0x52, 0x54, ...treeId]),
        hostMac = Uint8List.fromList([0x02, 0x52, 0x48, ...treeId]),
        treeIp = Uint8List.fromList([10, 77, subnetFromId(treeId), 1]),
        hostIp = Uint8List.fromList([10, 77, subnetFromId(treeId), 2]);

  String get treeAddress => treeIp.join('.');

  void listen(int port, UdpHandler h) => _handlers[port] = h;

  /// Queue one frame; writes go out in order.
  Future<void> _send(Uint8List frame) {
    final ntb = ntb16(frame, _seq++);
    txFrames++;
    return _tail = _tail.then((_) => writeBulk(ntb)).catchError((_) {});
  }

  Future<void> sendUdp(int srcPort, int dstPort, Uint8List payload) =>
      _send(buildUdp(srcPort, dstPort, payload));

  Uint8List buildUdp(int sport, int dport, Uint8List payload) {
    final ulen = 8 + payload.length;
    final f = Uint8List(14 + 20 + ulen);
    final v = ByteData.sublistView(f);
    f.setRange(0, 6, treeMac);
    f.setRange(6, 12, hostMac);
    v.setUint16(12, 0x0800);
    // IPv4
    const ip = 14;
    f[ip] = 0x45;
    v.setUint16(ip + 2, 20 + ulen);
    v.setUint16(ip + 4, _ipId++ & 0xFFFF);
    v.setUint16(ip + 6, 0x4000);
    f[ip + 8] = 64;
    f[ip + 9] = 17;
    f.setRange(ip + 12, ip + 16, hostIp);
    f.setRange(ip + 16, ip + 20, treeIp);
    v.setUint16(ip + 10, inetChecksum(f, ip, ip + 20));
    // UDP
    const u = ip + 20;
    v.setUint16(u, sport);
    v.setUint16(u + 2, dport);
    v.setUint16(u + 4, ulen);
    f.setRange(u + 8, u + 8 + payload.length, payload);
    final pseudo = Uint8List(12 + ulen)
      ..setRange(0, 4, hostIp)
      ..setRange(4, 8, treeIp);
    pseudo[9] = 17;
    ByteData.sublistView(pseudo).setUint16(10, ulen);
    pseudo.setRange(12, 12 + ulen, f, u);
    var c = inetChecksum(pseudo);
    if (c == 0) c = 0xFFFF;
    v.setUint16(u + 6, c);
    return f;
  }

  /// Bulk-IN data from the tree (one NTB).
  void onBulkIn(Uint8List ntb) {
    for (final frame in parseNtb16(ntb)) {
      rxFrames++;
      _onEthernet(frame);
    }
  }

  void _onEthernet(Uint8List f) {
    if (f.length < 14) return;
    final type = (f[12] << 8) | f[13];
    if (type == 0x0806) {
      _onArp(f);
    } else if (type == 0x0800) {
      _onIpv4(f);
    }
  }

  bool _eq(Uint8List a, int off, Uint8List b) {
    for (var i = 0; i < b.length; i++) {
      if (a[off + i] != b[i]) return false;
    }
    return true;
  }

  void _onArp(Uint8List f) {
    const a = 14;
    if (f.length < a + 28) return;
    final op = (f[a + 6] << 8) | f[a + 7];
    if (op != 1 || !_eq(f, a + 24, hostIp)) return; // request for us
    final r = Uint8List(42);
    r.setRange(0, 6, f, 6); // to the asker
    r.setRange(6, 12, hostMac);
    r[12] = 0x08;
    r[13] = 0x06;
    r.setRange(a, a + 6, [0x00, 0x01, 0x08, 0x00, 6, 4]);
    r[a + 7] = 2; // reply
    r.setRange(a + 8, a + 14, hostMac);
    r.setRange(a + 14, a + 18, hostIp);
    r.setRange(a + 18, a + 28, f, a + 8); // sender MAC + IP -> target
    _send(r);
  }

  void _onIpv4(Uint8List f) {
    const ip = 14;
    if (f.length < ip + 20 || f[ip] >> 4 != 4) return;
    final ihl = (f[ip] & 0x0F) * 4;
    if (f[ip + 9] != 17 || !_eq(f, ip + 16, hostIp)) return;
    final u = ip + ihl;
    if (f.length < u + 8) return;
    final sport = (f[u] << 8) | f[u + 1], dport = (f[u + 2] << 8) | f[u + 3];
    final ulen = (f[u + 4] << 8) | f[u + 5];
    final end = (u + ulen).clamp(u + 8, f.length);
    _handlers[dport]?.call(Uint8List.sublistView(f, u + 8, end), sport);
  }
}

/// MAC string "025248aabbcc" (NCM iMACAddress) -> tree id bytes.
List<int>? treeIdFromMac(String mac) {
  final h = mac.replaceAll(':', '').toLowerCase();
  if (h.length != 12 || !h.startsWith('0252')) return null;
  return [for (var i = 6; i < 12; i += 2) int.parse(h.substring(i, i + 2), radix: 16)];
}

/// Parse a configuration descriptor set: the NCM control interface's
/// iMACAddress string index (Ethernet functional descriptor, subtype 0x0F).
int? ncmMacStringIndex(Uint8List raw) {
  var i = 0;
  var inCdc = false;
  while (i + 2 <= raw.length) {
    final len = raw[i], type = raw[i + 1];
    if (len < 2) break;
    if (type == 0x04 && i + 7 < raw.length) {
      inCdc = raw[i + 5] == 0x02 && raw[i + 6] == 0x0D; // CDC, NCM subclass
    } else if (type == 0x24 && inCdc && i + 3 < raw.length && raw[i + 2] == 0x0F) {
      return raw[i + 3];
    }
    i += len;
  }
  return null;
}

/// DFU functional descriptor wTransferSize (STM32 ROM bootloader: 1024/2048).
int dfuTransferSize(Uint8List raw) {
  var i = 0;
  while (i + 2 <= raw.length) {
    final len = raw[i], type = raw[i + 1];
    if (len < 2) break;
    if (type == 0x21 && len >= 7 && i + 7 <= raw.length) {
      return raw[i + 5] | (raw[i + 6] << 8);
    }
    i += len;
  }
  return 1024;
}

String decodeUsbString(Uint8List d) {
  if (d.length < 2) return '';
  final n = d[0].clamp(2, d.length);
  final codes = <int>[];
  for (var i = 2; i + 1 < n; i += 2) {
    codes.add(d[i] | (d[i + 1] << 8));
  }
  return String.fromCharCodes(codes);
}

/// Completes the bulk-IN stream into the stack, for tests and the link.
StreamSubscription<Uint8List> pipe(Stream<Uint8List> s, NcmStack st) => s.listen(st.onBulkIn);
