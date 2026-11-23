// Offline preview: the tree's own effects computed on the phone, so the tree
// view animates (and the effect buttons work) with no tree connected.
// Ports of software/firmware/app/src/effects (same 8-bit maths and timings),
// like the desktop app's preview.py.
import 'dart:math' as math;

import 'geometry.dart';

const _red = (255, 0, 0), _green = (0, 255, 0), _white = (255, 255, 255);
const _gold = (255, 120, 0), _warmWhite = (255, 150, 60);

int scale8(int a, int s) => (a * (s + 1)) >> 8;
Rgb cscale(Rgb c, int s) => (scale8(c.$1, s), scale8(c.$2, s), scale8(c.$3, s));
Rgb cadd(Rgb a, Rgb b) =>
    (math.min(255, a.$1 + b.$1), math.min(255, a.$2 + b.$2), math.min(255, a.$3 + b.$3));
Rgb blend(Rgb a, Rgb b, int amount) {
  final inv = 255 - amount;
  return (
    scale8(a.$1, inv) + scale8(b.$1, amount),
    scale8(a.$2, inv) + scale8(b.$2, amount),
    scale8(a.$3, inv) + scale8(b.$3, amount)
  );
}

int sin8(int theta) =>
    ((math.sin((theta & 0xFF) / 256 * 2 * math.pi) * 32767 + 32768).toInt()) >> 8;

int angleDist8(int a, int b) {
  final d = (a - b) & 0xFF;
  return d > 128 ? 256 - d : d;
}

Rgb hsv8(int h, int s, int v) {
  h &= 0xFF;
  if (s == 0) return (v, v, v);
  final region = h ~/ 43;
  final rem = ((h - region * 43) * 6) & 0xFF;
  final p = (v * (255 - s)) >> 8;
  final q = (v * (255 - ((s * rem) >> 8))) >> 8;
  final t = (v * (255 - ((s * (255 - rem)) >> 8))) >> 8;
  return switch (math.min(region, 5)) {
    0 => (v, t, p),
    1 => (q, v, p),
    2 => (p, v, t),
    3 => (p, q, v),
    4 => (t, p, v),
    _ => (v, p, q),
  };
}

class Preview {
  static const effects = ['cascade', 'rainbow', 'spin', 'twinkle', 'candy', 'breathe', 'walk'];
  static const autoplayMs = 15000;

  final Geometry g;
  final _rnd = math.Random();
  String effect = 'candy'; // the tree's power-up state
  bool auto = false;
  int speed = 100;
  int brightness = 255;
  double _tMs = 0;
  final _clock = Stopwatch()..start();
  int _last = 0, _started = 0;
  late final List<int> _twLevel = List.filled(g.n, 0);
  late final List<Rgb> _twCol = List.filled(g.n, black);
  int _twAcc = 0;

  Preview(this.g);

  void select(String name) {
    if (effects.contains(name) && name != effect) {
      effect = name;
      _tMs = 0;
      _started = _clock.elapsedMilliseconds;
    }
  }

  List<Rgb> frame() {
    final now = _clock.elapsedMilliseconds;
    final dtReal = math.min(200, now - _last);
    _last = now;
    if (auto && now - _started >= autoplayMs) {
      select(effects[(effects.indexOf(effect) + 1) % effects.length]);
    }
    final dt = dtReal * speed / 100;
    _tMs += dt;
    final t = _tMs.toInt(), d = dt.toInt();
    final out = switch (effect) {
      'cascade' => _cascade(t),
      'spin' => _spin(t),
      'twinkle' => _twinkle(d),
      'candy' => _candy(t),
      'breathe' => _breathe(t),
      'walk' => _walk(t),
      _ => _rainbow(t),
    };
    return brightness >= 255 ? out : [for (final c in out) cscale(c, brightness)];
  }

  List<Rgb> _cascade(int t) {
    const step = 220, fade = 700;
    final rnd = step * (g.tiers + 2);
    const pal = [_red, _green, _gold, _warmWhite];
    final r = t ~/ rnd, inRound = t % rnd;
    return [
      for (final led in g.leds)
        () {
          var since = inRound - led.tier * step;
          var col = pal[r % 4];
          if (since < 0) {
            since += rnd;
            col = pal[(r + 3) % 4];
          }
          return cscale(col, since < fade ? 255 - since * 255 ~/ fade : 0);
        }()
    ];
  }

  List<Rgb> _rainbow(int t) {
    final shift = (t ~/ 12) & 0xFF;
    return [for (var i = 0; i < g.n; i++) hsv8(g.h8[i] + g.az8[i] ~/ 4 - shift, 240, 255)];
  }

  List<Rgb> _spin(int t) {
    final beam = (t % 1600) * 256 ~/ 1600;
    final hue = (t ~/ 60) & 0xFF;
    return [
      for (var i = 0; i < g.n; i++)
        () {
          final d = angleDist8(g.az8[i] + g.leds[i].tier * 10, beam);
          var lvl = d < 56 ? 255 - d * 255 ~/ 56 : 0;
          lvl = scale8(lvl, lvl);
          return cadd(hsv8(hue + g.h8[i] ~/ 3, 255, lvl), (0, 6, 0));
        }()
    ];
  }

  List<Rgb> _twinkle(int dt) {
    const pal = [_warmWhite, _gold, _red, _white, (80, 120, 255)];
    final fade = dt * 500 * 16 ~/ 1000;
    _twAcc += dt * 9;
    while (_twAcc >= 1000) {
      final i = _rnd.nextInt(g.n);
      _twAcc -= 1000;
      _twLevel[i] = 255 << 4;
      _twCol[i] = pal[_rnd.nextInt(pal.length)];
    }
    final out = <Rgb>[];
    for (var i = 0; i < g.n; i++) {
      out.add(cadd((0, 28, 2), cscale(_twCol[i], _twLevel[i] >> 4)));
      _twLevel[i] = math.max(0, _twLevel[i] - fade);
    }
    return out;
  }

  List<Rgb> _candy(int t) {
    final rot = (t % 6000) * 256 ~/ 6000;
    return [
      for (var i = 0; i < g.n; i++)
        () {
          final m = sin8(g.az8[i] + g.h8[i] - rot);
          return blend(_white, _red, scale8(m, m));
        }()
    ];
  }

  List<Rgb> _breathe(int t) {
    final n = t ~/ 3000, base = (t % 3000) * 256 ~/ 3000;
    return [
      for (final led in g.leds)
        () {
          final red = ((led.azimuth ~/ 90) + n) & 1;
          final v = sin8(base + led.tier * 24 - 64);
          return cscale(red == 1 ? _red : _green, scale8(v, v));
        }()
    ];
  }

  List<Rgb> _walk(int t) {
    final on = (t ~/ 120) % g.n;
    return [for (var i = 0; i < g.n; i++) i == on ? _white : black];
  }
}
