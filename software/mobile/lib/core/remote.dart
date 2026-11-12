// Remote control of a tree plugged into a computer running the RCTree desktop
// app (software/app/rctree_app/remote.py): found with Bonjour (_rctree._tcp),
// paired once with the 6-digit code shown in the desktop's Settings -> Phones.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:bonsoir/bonsoir.dart';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

const serviceType = '_rctree._tcp';

class Desktop {
  final String id;
  String name;
  List<String> hosts;
  int port;
  String? token;
  bool online;

  Desktop(this.id, this.name, this.hosts, this.port, {this.token, this.online = false});

  bool get paired => token != null;

  Map<String, dynamic> toJson() =>
      {'id': id, 'name': name, 'hosts': hosts, 'port': port, 'token': token};

  static Desktop fromJson(Map m) => Desktop(m['id'], m['name'],
      List<String>.from(m['hosts'] ?? []), m['port'] ?? 5590, token: m['token']);
}

class RemoteError implements Exception {
  final String message;
  final int? status;
  RemoteError(this.message, [this.status]);
  @override
  String toString() => message;
}

/// HTTP client for one desktop; tries its addresses in turn and remembers the
/// one that answered.
class RemoteApi {
  final Desktop d;
  final _http = http.Client();
  int _hostIdx = 0;

  RemoteApi(this.d);

  Uri _uri(String host, String path) => Uri(
      scheme: 'http',
      host: host.contains(':') ? '[$host]' : host,
      port: d.port,
      path: path);

  Future<Map<String, dynamic>> _req(String path,
      {Map<String, dynamic>? body, Duration timeout = const Duration(seconds: 4)}) async {
    if (d.hosts.isEmpty) throw RemoteError('no address for ${d.name}');
    Object? last;
    for (var k = 0; k < d.hosts.length; k++) {
      final i = (_hostIdx + k) % d.hosts.length;
      final u = _uri(d.hosts[i], path);
      final headers = {
        'Content-Type': 'application/json',
        if (d.token != null) 'Authorization': 'Bearer ${d.token}',
      };
      try {
        final r = await (body == null
                ? _http.get(u, headers: headers)
                : _http.post(u, headers: headers, body: jsonEncode(body)))
            .timeout(timeout);
        _hostIdx = i;
        final m = r.body.isEmpty ? <String, dynamic>{} : jsonDecode(r.body) as Map<String, dynamic>;
        if (r.statusCode != 200) {
          throw RemoteError('${m['detail'] ?? 'error ${r.statusCode}'}', r.statusCode);
        }
        return m;
      } on RemoteError {
        rethrow;
      } catch (e) {
        last = e; // unreachable address: try the next one
      }
    }
    throw RemoteError(last is TimeoutException || last is SocketException
        ? '${d.name} does not answer (same Wi-Fi? firewall?)'
        : '$last');
  }

  Future<Map<String, dynamic>> hello() => _req('/v1/hello', timeout: const Duration(seconds: 2));

  Future<String> pair(String code, String device) async {
    final r = await _req('/v1/pair', body: {'code': code, 'device': device});
    return r['token'] as String;
  }

  Future<Map<String, dynamic>> state() => _req('/v1/state');

  Future<Map<String, dynamic>> action(String action, [Map<String, dynamic> args = const {}]) =>
      _req('/v1/action', body: {'action': action, ...args}, timeout: const Duration(seconds: 8));

  Future<void> unpair() async {
    try {
      await _req('/v1/unpair', body: {});
    } catch (_) {}
  }

  void close() => _http.close();
}

/// Desktops seen on the network (Bonjour) plus the paired ones (saved).
class DesktopDirectory extends ChangeNotifier {
  final Map<String, Desktop> desktops = {};
  BonsoirDiscovery? _disc;
  StreamSubscription? _sub;
  SharedPreferences? _prefs;
  String? error;

  List<Desktop> get list =>
      desktops.values.toList()..sort((a, b) => (b.paired ? 1 : 0) - (a.paired ? 1 : 0));

  Future<void> load() async {
    _prefs = await SharedPreferences.getInstance();
    for (final s in _prefs!.getStringList('desktops') ?? <String>[]) {
      try {
        final d = Desktop.fromJson(jsonDecode(s));
        desktops[d.id] = d;
      } catch (_) {}
    }
    notifyListeners();
  }

  void save() {
    _prefs?.setStringList(
        'desktops', [for (final d in desktops.values.where((d) => d.paired)) jsonEncode(d.toJson())]);
    notifyListeners();
  }

  Future<void> start() async {
    if (_disc != null) return;
    try {
      final disc = BonsoirDiscovery(type: serviceType);
      await disc.initialize();
      _sub = disc.eventStream?.listen((e) {
        switch (e) {
          case BonsoirDiscoveryServiceFoundEvent():
            disc.serviceResolver.resolveService(e.service);
          case BonsoirDiscoveryServiceResolvedEvent():
            _found(e.service);
          case BonsoirDiscoveryServiceUpdatedEvent():
            _found(e.service);
          case BonsoirDiscoveryServiceLostEvent():
            for (final d in desktops.values) {
              if (e.service.attributes['id'] == d.id || 'RCTree on ${d.name}' == e.service.name) {
                d.online = false;
              }
            }
            notifyListeners();
          default:
            break;
        }
      });
      await disc.start();
      _disc = disc;
      error = null;
    } catch (e) {
      error = 'Network discovery is not available: $e';
    }
    notifyListeners();
  }

  void _found(BonsoirService s) {
    final id = s.attributes['id'];
    if (id == null || s.port == 0) return;
    final hosts = [
      ...s.hostAddresses.where((a) => !a.startsWith('10.77.') && !a.startsWith('169.254.')),
      if (s.hostname != null) s.hostname!.replaceFirst(RegExp(r'\.$'), ''),
    ];
    final d = desktops.putIfAbsent(id, () => Desktop(id, s.attributes['name'] ?? s.name, [], s.port));
    d
      ..name = s.attributes['name'] ?? d.name
      ..hosts = hosts.isEmpty ? d.hosts : hosts
      ..port = s.port
      ..online = true;
    save();
  }

  /// Manually added address ("192.168.1.20" or "host:port").
  Future<Desktop> addManual(String text) async {
    var host = text.trim();
    var port = 5590;
    final m = RegExp(r'^(.*):(\d+)$').firstMatch(host);
    if (m != null && !host.contains('::')) {
      host = m.group(1)!;
      port = int.parse(m.group(2)!);
    }
    final probe = Desktop('?', host, [host], port);
    final hello = await RemoteApi(probe).hello();
    if (hello['app'] != 'rctree') throw RemoteError('not an RCTree desktop app');
    final d = desktops.putIfAbsent(hello['id'], () => Desktop(hello['id'], hello['name'], [], port));
    d
      ..hosts = {host, ...d.hosts}.toList()
      ..port = port
      ..online = true;
    save();
    return d;
  }

  Future<void> pair(Desktop d, String code, String device) async {
    d.token = await RemoteApi(d).pair(code, device);
    save();
  }

  Future<void> forget(Desktop d) async {
    if (d.paired) await RemoteApi(d).unpair();
    d.token = null;
    if (!d.online) desktops.remove(d.id);
    save();
  }

  Future<void> stop() async {
    await _sub?.cancel();
    await _disc?.stop();
    _disc = null;
  }
}
