// The Android USB path (user-space CDC-NCM) checked against the Python
// injector that is known to work with the tree (firmware/scripts/ncm_inject_dfu.py).
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:rctree_mobile/core/ncm.dart';

String hex(List<int> b) => b.map((v) => v.toRadixString(16).padLeft(2, '0')).join();

// ncm_inject_dfu.ntb16(frame(b'{"cmd":"dfu","id":7}'), 0).hex()
const pythonNtb = '4e434d480c0000005a000c004e434d30100000001c003e00000000000252540eacbf0252480eacbf'
    '080045000030000140004011c61f0a4d30020a4d30019cbb15c9001c92f97b22636d64223a22646675'
    '222c226964223a377d';

void main() {
  const id = [0x0e, 0xac, 0xbf]; // tree 0eacbf -> 10.77.48.1

  test('subnet from tree id', () => expect(subnetFromId(id), 48));

  test('UDP in NTB16 is byte-identical to the Python injector', () {
    final st = NcmStack(writeBulk: (_) async {}, treeId: id);
    final f = st.buildUdp(40123, 5577, Uint8List.fromList(utf8.encode('{"cmd":"dfu","id":7}')));
    expect(hex(ntb16(f, 0)), pythonNtb);
  });

  test('replies from the tree are parsed and dispatched', () {
    final st = NcmStack(writeBulk: (_) async {}, treeId: id);
    final reply = Uint8List.fromList(
        st.buildUdp(40123, 5577, Uint8List.fromList(utf8.encode('{"ok":true}'))));
    reply.setRange(0, 6, st.hostMac);
    reply.setRange(6, 12, st.treeMac);
    reply.setRange(26, 30, st.treeIp);
    reply.setRange(30, 34, st.hostIp);
    reply.setRange(34, 36, [0x15, 0xc9]); // src 5577
    reply.setRange(36, 38, [0x9c, 0xbb]); // dst 40123
    String? got;
    st.listen(40123, (p, sport) => got = '${utf8.decode(p)}@$sport');
    st.onBulkIn(ntb16(reply, 3));
    expect(got, '{"ok":true}@5577');
  });

  test('ARP requests for the phone are answered', () async {
    final sent = <Uint8List>[];
    final st = NcmStack(writeBulk: (b) async => sent.add(b), treeId: id);
    final req = Uint8List(42);
    req.setRange(0, 6, [0xff, 0xff, 0xff, 0xff, 0xff, 0xff]);
    req.setRange(6, 12, st.treeMac);
    req.setRange(12, 22, [0x08, 0x06, 0, 1, 0x08, 0, 6, 4, 0, 1]);
    req.setRange(22, 28, st.treeMac);
    req.setRange(28, 32, st.treeIp);
    req.setRange(38, 42, st.hostIp);
    st.onBulkIn(ntb16(req, 1));
    await Future.delayed(Duration.zero);
    expect(sent.length, 1);
    final r = parseNtb16(sent.single).single;
    expect(hex(r.sublist(0, 6)), hex(st.treeMac));
    expect(r[21], 2); // reply
    expect(hex(r.sublist(22, 28)), hex(st.hostMac));
    expect(hex(r.sublist(28, 32)), hex(st.hostIp));
    expect(hex(r.sublist(38, 42)), hex(st.treeIp));
  });

  test('MAC string and descriptors', () {
    expect(treeIdFromMac('0252480EACBF'), id);
    // NCM interface followed by its Ethernet functional descriptor (iMACAddress = 4)
    final raw = Uint8List.fromList(
        [9, 4, 0, 0, 1, 2, 0x0D, 0, 0, 13, 0x24, 0x0F, 4, 0, 0, 0, 0, 0xEA, 5, 0, 0, 0, 0]);
    expect(ncmMacStringIndex(raw), 4);
    // the real tree's configuration descriptor and iMACAddress string
    const tree = '09025e0002010480fa080b0002020d00000904000001020d0000052400100105240600010d240f05'
        '00000000ea0500000006241a0001000705810340000a09040100000a00010009040101020a00010007058202'
        '40000007050102400000';
    final b = Uint8List.fromList(
        [for (var i = 0; i < tree.length; i += 2) int.parse(tree.substring(i, i + 2), radix: 16)]);
    expect(ncmMacStringIndex(b), 5);
    final s = Uint8List.fromList([0x1a, 0x03, for (final c in '0252480eacbf'.codeUnits) ...[c, 0]]);
    expect(treeIdFromMac(decodeUsbString(s)), id);
    expect(dfuTransferSize(Uint8List.fromList([9, 0x21, 0x0B, 0xFF, 0, 0x00, 0x08, 0x1A, 0x01])),
        2048);
    expect(decodeUsbString(Uint8List.fromList([8, 3, 0x30, 0, 0x32, 0, 0x35, 0])), '025');
  });
}
