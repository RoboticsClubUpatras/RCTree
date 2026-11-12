// Android: the tree over USB host with user-space CDC-NCM (ncm.dart).
import 'dart:async';
import 'dart:typed_data';

import 'link.dart';
import 'ncm.dart';
import 'usb_bridge.dart';


class UsbLink extends TreeLink {
  final UsbDev dev;
  late final NcmStack _ncm;
  StreamSubscription? _sub;
  static const _ctrlPort = 40123, _ddpPort = 40124;

  UsbLink._(this.dev);

  @override
  String get kind => 'USB';
  @override
  String get address => _ncm.treeAddress;

  static Future<UsbLink> open(UsbDev dev) async {
    if (!dev.permission && !await UsbBridge.requestPermission(dev.name)) {
      throw TreeError('USB permission was not granted');
    }
    final l = UsbLink._(dev);
    final raw = await UsbBridge.openNcm(dev.name);
    List<int>? id;
    final idx = ncmMacStringIndex(raw);
    if (idx != null && idx > 0) {
      final s = await UsbBridge.controlIn(0x80, 6, 0x0300 | idx, 0x0409, 255);
      if (s != null) id = treeIdFromMac(decodeUsbString(s));
    }
    if (id == null) {
      await UsbBridge.close();
      throw TreeError('this USB device does not look like an RCTree');
    }
    l._ncm = NcmStack(writeBulk: UsbBridge.write, treeId: id);
    l._ncm.listen(_ctrlPort, (p, sport) => l.onCtrl(p));
    l._sub = UsbBridge.bulkIn.listen(l._ncm.onBulkIn);
    return l;
  }

  @override
  Future<void> sendCtrl(Uint8List data) => _ncm.sendUdp(_ctrlPort, portCtrl, data);

  @override
  Future<void> sendDdp(Uint8List data) => _ncm.sendUdp(_ddpPort, portDdp, data);

  @override
  Future<void> close() async {
    await _sub?.cancel();
    await UsbBridge.close();
    await super.close();
  }
}
