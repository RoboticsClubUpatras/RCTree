// App state and actions, the same for every way of reaching the tree:
//   * USB, Android: user-space CDC-NCM (UsbLink)
//   * USB, iOS/iPadOS: the tree as a USB Ethernet adapter (UdpLink)
//   * Wi-Fi: through the desktop app the tree is plugged into (RemoteApi)
//   * nothing connected: the effects are previewed on the phone (Preview)
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'dfu.dart';
import 'geometry.dart';
import 'link.dart';
import 'music.dart';
import 'preview.dart';
import 'remote.dart';
import 'usb_bridge.dart';
import 'usb_link.dart';

const melodies = {
  'Jingle Bells': '659:250,659:250,659:500,659:250,659:250,659:500,659:250,784:250,523:250,'
      '587:250,659:900',
  'We Wish You': '587:300,784:300,784:150,880:150,784:150,740:150,659:300,659:300,659:300,'
      '880:300,880:150,988:150,880:150,784:150,740:300,587:300',
  'Silent Night': '784:600,880:200,784:400,659:1000,784:600,880:200,784:400,659:1000',
  'Doorbell': '1319:400,1047:700',
  'Beep': '2700:120,0:80,2700:120',
};

enum Via { demo, usb, usbEthernet, desktop }

class Scene {
  String id, name, kind, effect;
  bool auto;
  int speed, brightness;
  List<String>? frame;
  Scene(this.id, this.name,
      {this.kind = 'effect',
      this.effect = 'rainbow',
      this.auto = false,
      this.speed = 100,
      this.brightness = 255,
      this.frame});
  Map<String, dynamic> toJson() => {
        'id': id, 'name': name, 'kind': kind, 'effect': effect, 'auto': auto, 'speed': speed,
        'brightness': brightness, 'frame': frame
      };
  static Scene fromJson(Map m) => Scene(m['id'], m['name'],
      kind: m['kind'] ?? 'effect',
      effect: m['effect'] ?? 'rainbow',
      auto: m['auto'] ?? false,
      speed: m['speed'] ?? 100,
      brightness: m['brightness'] ?? 255,
      frame: m['frame'] == null ? null : List<String>.from(m['frame']));
}

final _defaultScenes = [
  Scene('s1', 'Classic', effect: 'cascade'),
  Scene('s2', 'Calm', effect: 'breathe', speed: 60, brightness: 120),
  Scene('s3', 'Party', effect: 'rainbow', speed: 300),
];

/// Developer option: talk to a tree at this address over the network
/// (flutter run --dart-define=RCTREE_HOST=10.77.48.1), e.g. from an emulator.
const devHost = String.fromEnvironment('RCTREE_HOST');

const defaultFavourites = ['ff0000', '00ff00', 'ffb000', 'ffffff', 'ff6a1a', '0040ff', 'c000ff', '00e0c0'];

class TreeController extends ChangeNotifier {
  final Geometry g;
  final Preview preview;
  final MusicSync music;
  final DesktopDirectory desktops = DesktopDirectory();
  late SharedPreferences _prefs;

  // ---- connection
  Via via = Via.demo;
  TreeLink? link;
  RemoteApi? remote;
  Desktop? desktop;
  String? desktopTarget; // desktop id chosen by the user (null: USB first)
  bool linkUp = false; // direct link: the tree answers
  bool remoteTree = false; // desktop: a tree is connected to it
  String? problem; // what is wrong and how to fix it
  String? notice; // one-off message (snackbar)
  bool usbPermissionDenied = false;
  bool bootloaderFound = false;

  // ---- tree state
  Map<String, dynamic> info = {}, telemetry = {};
  List<String> effects = List.of(Preview.effects);
  String effect = 'candy';
  bool auto = false;
  int speed = 100, brightness = 255, volume = 50;
  String mode = 'effect'; // effect | colours | music | teams
  late List<Rgb> pixels = List.filled(g.n, black);
  List<Rgb>? manual;

  // ---- power-up scene stored on the tree (firmware save / saved / forget)
  bool _directCanSave = false, _deskCanSave = false;
  Map<String, dynamic>? treeSaved; // direct link: the tree's 'saved' reply
  String? _deskTreeSaved; // desktop: its description of the tree's power-up scene
  bool _deskHasScene = false;

  // ---- desktop extras
  List<Map<String, dynamic>> desktopScenes = [];
  bool teams = false, desktopMusic = false;
  String? presence;
  String desktopMusicEffect = 'spectrum';

  // ---- local
  List<Scene> scenes = [];
  List<String> favourites = List.of(defaultFavourites);
  int phonePowerLimit = 400; // mA, LED current cap while the phone powers the tree
  String musicEffect = 'spectrum';
  double get musicGain => music.analyzer.gain;
  String? dfuStage;
  double? dfuProgress;
  String? bundledFirmware;

  Timer? _frameTimer, _watchTimer;
  int _subscribedAt = 0, _lastTelemetry = 0, _silentSince = 0;
  bool _busy = false, _pixBusy = false;
  StreamSubscription? _telSub, _usbEvents;
  final _clock = Stopwatch()..start();

  TreeController(this.g)
      : preview = Preview(g),
        music = MusicSync(g);

  int get _now => _clock.elapsedMilliseconds;
  bool get connected => via == Via.desktop ? remoteTree : linkUp;
  bool get isDesktop => via == Via.desktop;
  bool get isDirect => via == Via.usb || via == Via.usbEthernet;
  bool get canUpdateFirmware => UsbBridge.supported && (via == Via.usb || bootloaderFound);
  bool get musicOn => isDesktop ? desktopMusic : music.running;

  String get title => connected
      ? '${info['name'] ?? 'RCTree'}'
      : via == Via.desktop
          ? desktop?.name ?? 'RCTree'
          : 'RCTree';

  String get subtitle => switch (via) {
        Via.demo => 'Preview · no tree connected',
        Via.usb => linkUp ? 'USB-C · ${link?.address}' : 'USB-C · connecting…',
        Via.usbEthernet => linkUp ? 'USB-C (Ethernet) · ${link?.address}' : 'USB-C · connecting…',
        Via.desktop => remoteTree
            ? 'Wi-Fi · via ${desktop?.name}'
            : 'Wi-Fi · no tree plugged into the computer',
      };

  // ======================================================================== lifecycle
  Future<void> init() async {
    _prefs = await SharedPreferences.getInstance();
    final s = _prefs.getString('scenes');
    scenes = s == null
        ? List.of(_defaultScenes)
        : [for (final m in jsonDecode(s)) Scene.fromJson(m)];
    favourites = _prefs.getStringList('favourites') ?? favourites;
    phonePowerLimit = _prefs.getInt('phone_power_limit') ?? phonePowerLimit;
    musicEffect = _prefs.getString('music_effect') ?? musicEffect;
    music.effect = musicEffect;
    music.analyzer.gain = _prefs.getDouble('music_gain') ?? 1.0;
    volume = _prefs.getInt('volume') ?? volume;
    desktopTarget = _prefs.getString('desktop_target');
    try {
      final bin = await rootBundle.load('assets/firmware/rctree-firmware.bin');
      final m = RegExp(r'v\d+\.\d+\.\d+[\w.-]*')
          .firstMatch(latin1.decode(bin.buffer.asUint8List(), allowInvalid: true));
      bundledFirmware = m?.group(0) ?? 'bundled';
    } catch (_) {}
    await desktops.load();
    unawaited(desktops.start());
    if (UsbBridge.supported) {
      _usbEvents = UsbBridge.events.listen(_onUsbEvent);
    }
    _frameTimer = Timer.periodic(const Duration(milliseconds: 33), (_) => _frame());
    _watchTimer = Timer.periodic(const Duration(milliseconds: 1000), (_) => _watch());
    _watch();
  }

  @override
  void dispose() {
    _frameTimer?.cancel();
    _watchTimer?.cancel();
    _usbEvents?.cancel();
    music.stop();
    _closeLink();
    desktops.stop();
    super.dispose();
  }

  void _changed() => notifyListeners();

  void say(String msg) {
    notice = msg;
    notifyListeners();
  }

  // ======================================================================== connecting
  void _onUsbEvent(Map e) {
    if (e['event'] == 'detached' && via == Via.usb) {
      _closeLink();
      _changed();
    }
    if (e['event'] == 'attached' || e['event'] == 'permission') {
      usbPermissionDenied = e['event'] == 'permission' && e['ok'] == false;
      _watch();
    }
  }

  Future<void> _closeLink() async {
    final l = link;
    link = null;
    linkUp = false;
    await _telSub?.cancel();
    _telSub = null;
    if (l != null) {
      try {
        await l.cmd('unsubscribe', retries: 0, timeout: const Duration(milliseconds: 200));
      } catch (_) {}
      await l.close();
    }
    if (via != Via.desktop) via = Via.demo;
  }

  /// Use a desktop (Wi-Fi) instead of USB, or null to go back to USB-first.
  Future<void> useDesktop(Desktop? d) async {
    desktopTarget = d?.id;
    if (d == null) {
      _prefs.remove('desktop_target');
    } else {
      _prefs.setString('desktop_target', d.id);
    }
    if (music.running) await stopMusic();
    await _closeLink();
    remote?.close();
    remote = null;
    desktop = null;
    via = Via.demo;
    remoteTree = false;
    _changed();
    _watch();
  }

  Future<void> retryUsb() async {
    usbPermissionDenied = false;
    await _closeLink();
    _watch();
  }

  Future<void> _watch() async {
    if (_busy || dfuStage != null) return;
    _busy = true;
    try {
      if (desktopTarget != null) {
        await _watchDesktop();
      } else if (link != null) {
        await _watchLink();
      } else {
        await _findTree();
      }
    } catch (e) {
      debugPrint('watch: $e');
    } finally {
      _busy = false;
    }
  }

  Future<void> _findTree() async {
    bootloaderFound = false;
    if (UsbBridge.supported) {
      final devs = await UsbBridge.list();
      final tree = devs.where((d) => d.isTree).firstOrNull;
      bootloaderFound = devs.any((d) => d.isDfu);
      if (tree != null) {
        if (usbPermissionDenied && !tree.permission) {
          problem = 'Allow USB access to control the tree.';
          _changed();
          return;
        }
        try {
          problem = 'Connecting over USB-C…';
          _changed();
          link = await UsbLink.open(tree);
          via = Via.usb;
          _onLinkOpened();
        } on TreeError catch (e) {
          usbPermissionDenied = e.message.contains('permission');
          problem = usbPermissionDenied ? 'Allow USB access to control the tree.' : e.message;
        } catch (e) {
          problem = 'USB: $e';
        }
        _changed();
        return;
      }
    }
    final ips = devHost.isNotEmpty ? [devHost] : await UdpLink.findTrees();
    if (ips.isNotEmpty) {
      link = await UdpLink.open(ips.first, kind: 'USB Ethernet');
      via = Via.usbEthernet;
      _onLinkOpened();
      _changed();
      return;
    }
    via = Via.demo;
    problem = bootloaderFound
        ? 'The tree is in its firmware update mode. Install the firmware to start it again.'
        : null;
    _changed();
  }

  void _onLinkOpened() {
    linkUp = false;
    _subscribedAt = 0;
    _silentSince = _now;
    _telSub = link!.telemetry.listen((t) {
      telemetry = t;
      _lastTelemetry = _now;
      final leds = (t['leds'] as Map?) ?? {};
      effect = leds['effect'] ?? effect;
      auto = leds['auto'] ?? auto;
      brightness = leds['brightness'] ?? brightness;
      final live = leds['live'];
      if (mode == 'colours' && live == 'none') {
        mode = 'effect';
        manual = null;
      }
      _changed();
    });
  }

  Future<void> _watchLink() async {
    final l = link!;
    try {
      if (!linkUp) {
        info = await l.check('info', retries: 0, timeout: const Duration(milliseconds: 600));
        linkUp = true;
        problem = null;
        await _onTreeUp(l);
      }
      if (_now - _subscribedAt > 20000) {
        await l.check('subscribe', args: {'period_ms': 500});
        _subscribedAt = _now;
      } else if (_now - _lastTelemetry > 3000) {
        await l.check('ping', retries: 1, timeout: const Duration(milliseconds: 500));
        _subscribedAt = 0;
      }
      _silentSince = _now;
    } on TreeError {
      if (linkUp) {
        linkUp = false;
        _changed();
      }
      final silent = _now - _silentSince;
      if (via == Via.usb) {
        problem = 'The tree does not answer yet…';
        if (silent > 8000) {
          // re-open the USB link: tree rebooted / re-plugged / NCM stuck
          await _closeLink();
          _silentSince = _now;
        }
      } else if (via == Via.usbEthernet && silent > 4000) {
        problem = Platform.isIOS
            ? 'The tree does not answer. Allow Local Network for RCTree in Settings › '
                'Privacy & Security › Local Network, then try again.'
            : 'The tree does not answer on its USB network.';
        if (silent > 15000) await _closeLink();
      }
      _changed();
    }
  }

  Future<void> _onTreeUp(TreeLink l) async {
    try {
      final r = await l.check('effects');
      effects = [
        for (final e in r['effects'] as List)
          if (e['hidden'] != true) e['name'] as String
      ];
      effect = r['current'] ?? effect;
      auto = r['auto'] ?? auto;
    } catch (_) {}
    try {
      final st = await l.check('status');
      telemetry = st;
      // the phone powers the tree: cap the LED current so the phone's USB-C
      // port is not overloaded (lower after a brownout reset)
      if (st['reset'] == 'brownout') {
        phonePowerLimit = math.max(150, phonePowerLimit - 100);
        _prefs.setInt('phone_power_limit', phonePowerLimit);
        say('The tree restarted from low power: LED current limited to $phonePowerLimit mA.');
      }
    } catch (_) {}
    await _try(() => l.check('power_limit', args: {'ma': phonePowerLimit}));
    await _try(() => l.check('volume', args: {'value': volume}));
    // older firmware has no 'saved' command: then scenes cannot go on the tree
    try {
      final r = await l.cmd('saved', retries: 1);
      _directCanSave = r['ok'] == true;
      treeSaved = _directCanSave && r['saved'] == true ? r : null;
    } catch (_) {
      _directCanSave = false;
    }
    _changed();
  }

  Future<void> _watchDesktop() async {
    final d = desktops.desktops[desktopTarget];
    if (d == null || !d.paired) {
      desktopTarget = null;
      _changed();
      return;
    }
    if (link != null) await _closeLink();
    if (remote?.d != d) {
      remote?.close();
      remote = RemoteApi(d);
      desktop = d;
    }
    via = Via.desktop;
    try {
      _applyRemote(await remote!.state());
      problem = remoteTree ? null : 'No tree is plugged into ${d.name}.';
    } on RemoteError catch (e) {
      remoteTree = false;
      if (e.status == 401) {
        d.token = null;
        desktops.save();
        problem = '${d.name} no longer knows this phone: pair it again.';
        desktopTarget = null;
      } else {
        problem = e.message;
      }
    }
    _changed();
  }

  void _applyRemote(Map<String, dynamic> s) {
    remoteTree = s['connected'] == true;
    info = Map<String, dynamic>.from(s['info'] ?? {});
    telemetry = Map<String, dynamic>.from(s['telemetry'] ?? {});
    effects = List<String>.from(s['effects'] ?? effects);
    effect = s['effect'] ?? effect;
    auto = s['auto'] ?? auto;
    speed = s['speed'] ?? speed;
    brightness = s['brightness'] ?? brightness;
    volume = s['volume'] ?? volume;
    final m = s['mode'] as String? ?? 'effect';
    mode = switch (m) {
      'music sync' => 'music',
      'Teams status' => 'teams',
      'colours' => 'colours',
      _ => 'effect',
    };
    desktopScenes = List<Map<String, dynamic>>.from(s['scenes'] ?? []);
    _deskCanSave = s['can_save'] == true;
    _deskTreeSaved = s['tree_saved'] as String?;
    _deskHasScene = s['tree_has_scene'] == true;
    teams = s['teams'] == true;
    presence = s['presence'];
    desktopMusic = s['music'] == true;
    desktopMusicEffect = s['music_effect'] ?? desktopMusicEffect;
    final px = s['pixels'] as String?;
    if (px != null && px.length >= 6 * g.n) pixels = parseFrame(px, g.n);
  }

  // ======================================================================== frames
  int _lastPixPoll = 0, _lastRemotePoll = 0;

  void _frame() {
    if (dfuStage != null) return;
    if (isDirect && music.running) {
      final f = music.frame();
      pixels = f;
      if (linkUp) link?.sendFrame(f);
      _changed();
    } else if (via == Via.desktop) {
      if (_now - _lastRemotePoll > 400 && !_pixBusy && remote != null) {
        _lastRemotePoll = _now;
        _pixBusy = true;
        remote!.state().then((s) {
          _applyRemote(s);
          _changed();
        }).catchError((_) {}).whenComplete(() => _pixBusy = false);
      }
    } else if (isDirect && linkUp) {
      if (manual != null) {
        pixels = List.of(manual!);
      } else if (_now - _lastPixPoll > 150 && !_pixBusy) {
        _lastPixPoll = _now;
        _pixBusy = true;
        link!.check('get_pixels', retries: 0, timeout: const Duration(milliseconds: 400)).then((r) {
          final h = r['rgb'] as String? ?? '';
          if (h.length >= 6 * g.n) {
            pixels = parseFrame(h, g.n);
            _changed();
          }
        }).catchError((_) {}).whenComplete(() => _pixBusy = false);
      }
    } else {
      pixels = manual ?? (music.running ? music.frame() : preview.frame());
      _changed();
    }
  }

  // ======================================================================== actions
  Future<void> _try(Future Function() f) async {
    try {
      await f();
    } catch (e) {
      debugPrint('action: $e');
    }
  }

  Future<void> _direct(String cmd, [Map<String, dynamic> args = const {}]) async {
    if (linkUp) await _try(() => link!.check(cmd, args: args));
  }

  Future<void> _desk(String action, [Map<String, dynamic> args = const {}]) async {
    try {
      final r = await remote!.action(action, args);
      if (r['state'] != null) _applyRemote(Map<String, dynamic>.from(r['state']));
      if (r['error'] != null) say('${r['error']}');
    } on RemoteError catch (e) {
      say(e.message);
    }
    _changed();
  }

  Future<void> setEffect(String name) async {
    effect = name;
    mode = 'effect';
    manual = null;
    preview.select(name);
    _changed();
    if (isDesktop) return _desk('effect', {'name': name});
    if (music.running) await stopMusic();
    await _direct('effect', {'name': name});
  }

  Future<void> step(bool next) async {
    if (isDesktop) return _desk(next ? 'next' : 'prev');
    manual = null;
    mode = 'effect';
    if (music.running) await stopMusic();
    if (linkUp) {
      await _direct(next ? 'next' : 'prev');
    } else {
      final i = Preview.effects.indexOf(preview.effect);
      preview.select(Preview.effects[(i + (next ? 1 : -1)) % Preview.effects.length]);
      effect = preview.effect;
    }
    _changed();
  }

  Future<void> setAuto(bool on) async {
    auto = preview.auto = on;
    _changed();
    if (isDesktop) return _desk('auto', {'on': on});
    await _direct('auto', {'on': on});
  }

  Future<void> setSpeed(int pct) async {
    speed = preview.speed = pct.clamp(1, 1000);
    _changed();
    if (isDesktop) return _desk('speed', {'percent': speed});
    await _direct('speed', {'percent': speed});
  }

  Future<void> setBrightness(int v) async {
    brightness = preview.brightness = v.clamp(0, 255);
    _changed();
    if (isDesktop) return _desk('brightness', {'value': brightness});
    await _direct('brightness', {'value': brightness});
  }

  Future<void> fill(Rgb c) async {
    manual = List.filled(g.n, c);
    mode = 'colours';
    pixels = List.of(manual!);
    _changed();
    if (isDesktop) return _desk('fill', {'rgb': hex6(c)});
    if (music.running) await stopMusic();
    await _direct('fill', {'rgb': hex6(c)});
  }

  Future<void> paint(int i, Rgb c) async {
    manual ??= List.of(pixels);
    manual![i] = c;
    mode = 'colours';
    pixels = List.of(manual!);
    _changed();
    final frame = manual!.map(hex6).join();
    if (isDesktop) return _desk('leds', {'rgb': frame});
    if (music.running) await stopMusic();
    await _direct('pixels', {'start': 0, 'rgb': frame});
  }

  Future<void> resume() async {
    manual = null;
    mode = 'effect';
    _changed();
    if (isDesktop) return _desk('resume');
    if (music.running) await stopMusic();
    await _direct('resume');
  }

  void addFavourite(Rgb c) {
    final h = hex6(c);
    favourites = [h, ...favourites.where((f) => f != h)].take(12).toList();
    _prefs.setStringList('favourites', favourites);
    _changed();
  }

  // ---- scenes
  List<({String id, String name, String subtitle, bool onTree})> get sceneList => isDesktop
      ? [
          for (final s in desktopScenes)
            (id: s['id'] as String, name: s['name'] as String,
              subtitle: s['kind'] == 'colours' ? 'colours' : '${s['effect'] ?? ''}',
              onTree: s['on_tree'] == true)
        ]
      : [
          for (final s in scenes)
            (id: s.id, name: s.name, subtitle: s.kind == 'colours' ? 'colours' : s.effect,
              onTree: _onTree(s))
        ];

  /// The tree can keep a scene for power-up (firmware with save / saved / forget).
  bool get canSaveToTree => isDesktop ? remoteTree && _deskCanSave : linkUp && _directCanSave;

  /// What the tree shows at power-up, for the Lights tab.
  String get powerUpText {
    if (isDesktop) return _deskTreeSaved ?? '';
    final t = treeSaved;
    if (t == null) return 'the default (slow candy cane, 20 %)';
    final pct = ((t['brightness'] ?? 255) / 2.55).round();
    if (t['kind'] != 'effect') return 'manual colours · $pct %';
    return '${t['effect']} · speed ${t['speed']} %${t['auto'] == true ? ' · auto' : ''} · $pct %';
  }

  bool get hasTreeScene => isDesktop ? _deskHasScene : treeSaved != null;

  /// Same rule as the desktop app: the scene saved from here, while the tree still
  /// holds its look; else the scene with the same look and brightness.
  bool _onTree(Scene s) {
    final t = treeSaved;
    if (t == null || !linkUp) return false;
    final sid = _prefs.getString(_treeSceneKey);
    final mine = scenes.where((x) => x.id == sid).firstOrNull;
    if (mine != null && _sameLook(mine, t)) return s.id == sid;
    return _sameLook(s, t) && t['brightness'] == s.brightness;
  }

  bool _sameLook(Scene s, Map<String, dynamic> t) {
    if (s.kind == 'colours') {
      return t['kind'] == 'colours' &&
          (t['rgb'] as String? ?? '').toLowerCase() ==
              (s.frame ?? []).map((h) => h.replaceAll('#', '').toLowerCase()).join();
    }
    return t['kind'] == 'effect' &&
        t['effect'] == s.effect &&
        t['speed'] == s.speed &&
        (t['auto'] == true) == s.auto;
  }

  /// Which of our scenes went on this tree (per tree id).
  String get _treeSceneKey => 'tree_scene_${info['tree_id'] ?? ''}';

  /// Show a scene and keep it on the tree: it then shows it at power-up, without an app.
  Future<void> saveToTree(String id) async {
    if (isDesktop) return _desk('save_to_tree', {'id': id});
    if (!linkUp) return say('No tree connected');
    if (music.running) await stopMusic();
    await applyScene(id);
    try {
      treeSaved = await link!.check('save', timeout: const Duration(milliseconds: 1500));
      _prefs.setString(_treeSceneKey, id);
      final name = scenes.where((s) => s.id == id).firstOrNull?.name ?? 'The scene';
      say("'$name' is now the tree's power-up scene");
    } on TreeError catch (e) {
      say(e.message.replaceFirst('save: ', ''));
    }
    _changed();
  }

  /// Back to the firmware's default power-up look.
  Future<void> forgetTreeScene() async {
    if (isDesktop) return _desk('forget_tree');
    if (!linkUp) return;
    try {
      await link!.check('forget', timeout: const Duration(milliseconds: 1500));
      treeSaved = null;
      _prefs.remove(_treeSceneKey);
      say('The tree starts with its default scene again');
    } on TreeError catch (e) {
      say(e.message);
    }
    _changed();
  }

  Future<void> applyScene(String id) async {
    if (isDesktop) return _desk('scene', {'id': id});
    final s = scenes.where((s) => s.id == id).firstOrNull;
    if (s == null) return;
    await setSpeed(s.speed);
    await setBrightness(s.brightness);
    if (s.kind == 'colours' && s.frame != null) {
      manual = [for (final h in s.frame!) parseHex(h)];
      mode = 'colours';
      pixels = List.of(manual!);
      await _direct('pixels', {'start': 0, 'rgb': s.frame!.join()});
    } else {
      await setEffect(s.effect);
      await setAuto(s.auto);
    }
    _changed();
  }

  Future<void> saveScene(String name) async {
    if (isDesktop) return _desk('save_scene', {'name': name});
    scenes.add(Scene('s${DateTime.now().millisecondsSinceEpoch}', name,
        kind: manual != null ? 'colours' : 'effect',
        effect: effect,
        auto: auto,
        speed: speed,
        brightness: brightness,
        frame: manual?.map(hex6).toList()));
    _saveScenes();
  }

  void deleteScene(String id) {
    scenes.removeWhere((s) => s.id == id);
    _saveScenes();
  }

  void _saveScenes() {
    _prefs.setString('scenes', jsonEncode([for (final s in scenes) s.toJson()]));
    _changed();
  }

  // ---- music
  Future<String?> startMusic() async {
    if (isDesktop) {
      await _desk('music', {'on': true, 'effect': desktopMusicEffect});
      return null;
    }
    final err = await music.start();
    if (err == null) {
      mode = 'music';
      manual = null;
    }
    _changed();
    return err;
  }

  Future<void> stopMusic() async {
    if (isDesktop) return _desk('music', {'on': false});
    await music.stop();
    mode = 'effect';
    _changed();
    await _direct('resume');
  }

  void setMusicEffect(String e) {
    if (isDesktop) {
      desktopMusicEffect = e;
      _desk('music', {'on': desktopMusic, 'effect': e});
      return;
    }
    musicEffect = music.effect = e;
    _prefs.setString('music_effect', e);
    _changed();
  }

  void setMusicGain(double v) {
    music.analyzer.gain = v;
    _prefs.setDouble('music_gain', v);
    _changed();
  }

  // ---- sound
  Future<void> playMelody(String name) async {
    if (isDesktop) return _desk('notes', {'melody': name});
    await _direct('notes', {'seq': melodies[name]!});
  }

  Future<void> tone(int freq, {int ms = 280}) async {
    if (isDesktop) return _desk('tone', {'freq': freq, 'ms': ms});
    await _direct('tone', {'freq': freq, 'ms': ms});
  }

  Future<void> stopSound() async {
    if (isDesktop) return _desk('stop_sound');
    await _direct('stop_sound');
  }

  Future<void> setVolume(int v) async {
    volume = v.clamp(0, 100);
    _prefs.setInt('volume', volume);
    _changed();
    if (isDesktop) return _desk('volume', {'value': volume});
    await _direct('volume', {'value': volume});
  }

  // ---- tree
  Future<void> identify() async {
    if (isDesktop) return _desk('identify');
    await _direct('identify');
  }

  Future<void> reboot() async {
    if (isDesktop) return say('Reboot the tree from the desktop app.');
    await _direct('reboot');
  }

  Future<void> setPhonePowerLimit(int ma) async {
    phonePowerLimit = ma.clamp(100, 1500);
    _prefs.setInt('phone_power_limit', phonePowerLimit);
    _changed();
    if (isDirect) await _direct('power_limit', {'ma': phonePowerLimit});
  }

  Future<void> setTeams(bool on) => _desk('teams', {'on': on});

  // ---- firmware (Android, USB)
  Future<void> updateFirmware() async {
    if (!canUpdateFirmware || dfuStage != null) return;
    final image = (await rootBundle.load('assets/firmware/rctree-firmware.bin')).buffer.asUint8List();
    if (music.running) await music.stop();
    dfuStage = 'starting the bootloader';
    dfuProgress = 0;
    _changed();
    try {
      if (link != null && linkUp) {
        try {
          await link!.cmd('dfu', retries: 0, timeout: const Duration(milliseconds: 500));
        } catch (_) {}
      }
      await _closeLink();
      await DfuSe().update(image, (stage, f) {
        dfuStage = stage;
        dfuProgress = f;
        _changed();
      });
      say('Firmware $bundledFirmware installed. The tree restarts.');
    } catch (e) {
      say('Update failed: $e');
    } finally {
      dfuStage = null;
      dfuProgress = null;
      _changed();
      Future.delayed(const Duration(seconds: 2), _watch);
    }
  }
}
