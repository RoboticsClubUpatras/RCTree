// Android USB host access (android/.../UsbBridge.kt): permission, claiming the
// tree's interfaces, bulk and control transfers. Not available on iOS (apps get
// no USB host access there; the tree is used as a USB Ethernet adapter instead).
import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';

const treeVid = 0x2FE3, treePid = 0x0100; // firmware Kconfig RCTREE_USB_VID/PID
const dfuVid = 0x0483, dfuPid = 0xDF11; // STM32 ROM bootloader

class UsbDev {
  final String name;
  final int vid, pid;
  final String? serial, product;
  final bool permission;
  UsbDev(Map m)
      : name = m['name'],
        vid = m['vid'],
        pid = m['pid'],
        serial = m['serial'],
        product = m['product'],
        permission = m['permission'] == true;
  bool get isTree => vid == treeVid && pid == treePid;
  bool get isDfu => vid == dfuVid && pid == dfuPid;
}

class UsbBridge {
  static const _m = MethodChannel('rctree/usb');
  static const _in = EventChannel('rctree/usb_in');
  static const _ev = EventChannel('rctree/usb_events');

  static bool get supported => Platform.isAndroid;

  static Stream<Map>? _events;

  /// attached / detached / permission events: {"event": ..., "name": ...}
  static Stream<Map> get events =>
      _events ??= _ev.receiveBroadcastStream().map((e) => Map.from(e as Map)).asBroadcastStream();

  static Stream<Uint8List>? _bulk;
  static Stream<Uint8List> get bulkIn =>
      _bulk ??= _in.receiveBroadcastStream().map((e) => e as Uint8List).asBroadcastStream();

  static Future<List<UsbDev>> list() async {
    if (!supported) return [];
    final r = await _m.invokeListMethod<Map>('list') ?? [];
    return r.map(UsbDev.new).toList();
  }

  /// Asks the user once per device (unless the app was opened by plugging it in).
  static Future<bool> requestPermission(String name) async =>
      await _m.invokeMethod<bool>('permission', {'name': name}) ?? false;

  /// Claims the NCM interfaces, selects the data alternate setting and starts
  /// reading. Returns the raw configuration descriptors.
  static Future<Uint8List> openNcm(String name) async =>
      (await _m.invokeMethod<Uint8List>('openNcm', {'name': name}))!;

  /// Claims interface 0 of the DFU bootloader. Returns the raw descriptors.
  static Future<Uint8List> openDfu(String name) async =>
      (await _m.invokeMethod<Uint8List>('openDfu', {'name': name}))!;

  static Future<void> write(Uint8List data) => _m.invokeMethod('write', {'data': data});

  static Future<Uint8List?> controlIn(int reqType, int req, int value, int index, int length,
          {int timeout = 2000}) =>
      _m.invokeMethod<Uint8List>('control', {
        'type': reqType, 'req': req, 'value': value, 'index': index, 'length': length,
        'timeout': timeout
      });

  static Future<int> controlOut(int reqType, int req, int value, int index, Uint8List? data,
          {int timeout = 5000}) async =>
      (await _m.invokeMethod<int>('controlOut', {
        'type': reqType, 'req': req, 'value': value, 'index': index, 'data': data,
        'timeout': timeout
      })) ??
      -1;

  static Future<void> close() => _m.invokeMethod('close');
}
