// Firmware update over USB on Android: the STM32 ROM bootloader (DfuSe), a
// port of the desktop app's dfu.py. The tree is asked to reboot into the
// bootloader ("dfu"), which enumerates as 0483:df11; pages are erased, the
// image written and verified, then the bootloader is told to start it.
import 'dart:async';
import 'dart:typed_data';

import 'ncm.dart';
import 'usb_bridge.dart';

const flashBase = 0x08000000;
const page = 2048; // STM32G0B1 flash page
const _dnload = 1, _upload = 2, _getStatus = 3, _clrStatus = 4, _abort = 6;
const _stDnloadIdle = 5, _stError = 10, _stIdle = 2;

class DfuError implements Exception {
  final String message;
  DfuError(this.message);
  @override
  String toString() => message;
}

typedef Progress = void Function(String stage, double fraction);

class DfuSe {
  int xfer = 1024;

  Future<UsbDev> waitForBootloader({Duration timeout = const Duration(seconds: 20)}) async {
    final end = DateTime.now().add(timeout);
    while (DateTime.now().isBefore(end)) {
      final d = (await UsbBridge.list()).where((d) => d.isDfu).firstOrNull;
      if (d != null) return d;
      await Future.delayed(const Duration(milliseconds: 300));
    }
    throw DfuError('the ROM bootloader (0483:df11) did not appear on USB');
  }

  Future<(int, int, int)> _status() async {
    final r = await UsbBridge.controlIn(0xA1, _getStatus, 0, 0, 6, timeout: 5000);
    if (r == null || r.length < 6) throw DfuError('no status from the bootloader');
    return (r[0], r[1] | r[2] << 8 | r[3] << 16, r[4]);
  }

  Future<void> _waitIdle() async {
    while (true) {
      final (status, poll, state) = await _status();
      if (state == _stError || status != 0) {
        await UsbBridge.controlOut(0x21, _clrStatus, 0, 0, null);
        throw DfuError('DFU error status $status state $state');
      }
      if (state == _stDnloadIdle || state == _stIdle) return;
      await Future.delayed(Duration(milliseconds: poll < 1 ? 1 : poll));
    }
  }

  Future<void> _dn(int block, Uint8List data) async {
    if (await UsbBridge.controlOut(0x21, _dnload, block, 0, data) < 0) {
      throw DfuError('download failed');
    }
    await _waitIdle();
  }

  Future<void> _cmd(int cmd, int addr) {
    final b = Uint8List(5);
    b[0] = cmd;
    ByteData.sublistView(b).setUint32(1, addr, Endian.little);
    return _dn(0, b);
  }

  Future<void> _clear() async {
    try {
      final (_, _, state) = await _status();
      if (state == _stError) {
        await UsbBridge.controlOut(0x21, _clrStatus, 0, 0, null);
      } else if (state != _stIdle) {
        await UsbBridge.controlOut(0x21, _abort, 0, 0, null);
      }
    } catch (_) {}
  }

  /// Flash `image` to a tree that is in (or rebooting into) the bootloader.
  Future<void> update(Uint8List image, Progress progress) async {
    if (image.isEmpty || image.length > 128 * 1024) {
      throw DfuError('image size ${image.length} bytes is not a 128 KB firmware');
    }
    progress('waiting for the bootloader', 0);
    final dev = await waitForBootloader();
    if (!dev.permission && !await UsbBridge.requestPermission(dev.name)) {
      throw DfuError('USB permission for the bootloader was not granted');
    }
    final raw = await UsbBridge.openDfu(dev.name);
    xfer = dfuTransferSize(raw);
    try {
      await _clear();
      final pages = (image.length + page - 1) ~/ page;
      for (var p = 0; p < pages; p++) {
        await _cmd(0x41, flashBase + p * page); // erase page
        progress('erasing', (p + 1) / pages);
      }
      final n = (image.length + xfer - 1) ~/ xfer;
      await _cmd(0x21, flashBase); // address pointer
      for (var i = 0; i < n; i++) {
        final end = (i + 1) * xfer > image.length ? image.length : (i + 1) * xfer;
        await _dn(2 + i, Uint8List.sublistView(image, i * xfer, end));
        progress('writing', (i + 1) / n);
      }
      // verify
      await UsbBridge.controlOut(0x21, _abort, 0, 0, null);
      await _cmd(0x21, flashBase);
      await UsbBridge.controlOut(0x21, _abort, 0, 0, null);
      final got = BytesBuilder();
      for (var i = 0; i < n; i++) {
        final r = await UsbBridge.controlIn(0xA1, _upload, 2 + i, 0, xfer, timeout: 5000);
        if (r == null) throw DfuError('read-back failed');
        got.add(r);
        progress('verifying', (i + 1) / n);
      }
      final g = got.toBytes();
      for (var i = 0; i < image.length; i++) {
        if (i >= g.length || g[i] != image[i]) {
          throw DfuError('verify failed at byte $i: flash differs from the image');
        }
      }
      // leave: address + zero-length download, then the status request resets it
      progress('starting the firmware', 1);
      await UsbBridge.controlOut(0x21, _abort, 0, 0, null);
      await _cmd(0x21, flashBase);
      await UsbBridge.controlOut(0x21, _dnload, 0, 0, null);
      try {
        await _status();
      } catch (_) {} // the device resets and disappears: expected
    } finally {
      await UsbBridge.close();
    }
  }
}
