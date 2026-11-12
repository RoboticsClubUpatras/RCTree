// ignore_for_file: avoid_print
// Talks to a real tree over the OS network (the iOS path) with the app's own
// link code: dart run tool/live_test.dart
import 'dart:io';
import 'package:rctree_mobile/core/link.dart';

Future<void> main() async {
  final ips = await UdpLink.findTrees();
  print('trees on the network: $ips');
  if (ips.isEmpty) exit(1);
  final l = await UdpLink.open(ips.first);
  final info = await l.check('info');
  print('info: ${info['name']} fw ${info['fw']} leds ${info['leds']}');
  final eff = await l.check('effects');
  print('effects: ${[for (final e in eff['effects']) e['name']]}');
  await l.check('subscribe', args: {'period_ms': 300});
  final t = await l.telemetry.first.timeout(const Duration(seconds: 3));
  print('telemetry: effect ${t['leds']['effect']} ${t['leds']['current_ma']} mA');
  final px = await l.check('get_pixels');
  print('pixels: ${(px['rgb'] as String).length ~/ 6}');
  await l.check('unsubscribe');
  await l.close();
  exit(0);
}
