// LED geometry of the tree (same table as the desktop app's twin_leds.json).
import 'dart:convert';
import 'dart:math' as math;

class Led {
  final int index;
  final String name;
  final List<double> pos; // mm: +Z up, front faces -Y
  final List<double> normal;
  final int tier; // 0 = top
  final int blade; // 0 main right, 1 right half, 2 main left, 3 left half
  final int azimuth; // deg, direction the LED lights

  const Led(this.index, this.name, this.pos, this.normal, this.tier, this.blade, this.azimuth);

  /// 0 (bottom) .. 1 (top)
  double get height => (pos[2] / 92.4).clamp(0.0, 1.0);
}

class Geometry {
  final List<Led> leds;
  late final int tiers = leds.map((l) => l.tier).reduce(math.max) + 1;
  late final double zMin = leds.map((l) => l.pos[2]).reduce(math.min);
  late final double zMax = leds.map((l) => l.pos[2]).reduce(math.max);

  /// height_u8 and azimuth_u8 as the firmware computes them
  late final List<int> h8 =
      [for (final l in leds) ((l.pos[2] - zMin) / (zMax - zMin) * 255).round()];
  late final List<int> az8 = [for (final l in leds) (l.azimuth * 256 ~/ 360) & 0xFF];

  Geometry(this.leds);

  int get n => leds.length;

  static Geometry? _instance;
  static Geometry get i => _instance!;

  /// From assets/leds.json (the desktop app's twin_leds.json).
  static Geometry fromJson(String text) {
    final d = jsonDecode(text);
    final leds = [
      for (final l in d['leds'])
        Led(
          l['index'],
          l['name'],
          [for (final v in l['pos']) (v as num).toDouble()],
          [for (final v in l['normal']) (v as num).toDouble()],
          l['tier'],
          l['blade'],
          l['azimuth'],
        )
    ]..sort((a, b) => a.index.compareTo(b.index));
    return _instance = Geometry(leds);
  }
}

/// RGB colour, 0..255 per channel.
typedef Rgb = (int, int, int);

const Rgb black = (0, 0, 0);

String hex6(Rgb c) =>
    [c.$1, c.$2, c.$3].map((v) => v.toRadixString(16).padLeft(2, '0')).join();

Rgb parseHex(String h) {
  h = h.replaceFirst('#', '');
  return (
    int.parse(h.substring(0, 2), radix: 16),
    int.parse(h.substring(2, 4), radix: 16),
    int.parse(h.substring(4, 6), radix: 16)
  );
}

List<Rgb> parseFrame(String h, int n) => [
      for (var i = 0; i < n; i++)
        6 * i + 6 <= h.length ? parseHex(h.substring(6 * i, 6 * i + 6)) : black
    ];

/// h in [0,1) -> rgb
Rgb hsv(double h, [double s = 1, double v = 1]) {
  h = h % 1.0;
  final i = (h * 6).floor() % 6;
  final f = h * 6 - (h * 6).floor();
  final p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
  final (r, g, b) = switch (i) {
    0 => (v, t, p),
    1 => (q, v, p),
    2 => (p, v, t),
    3 => (p, q, v),
    4 => (t, p, v),
    _ => (v, p, q),
  };
  return ((r * 255).toInt(), (g * 255).toInt(), (b * 255).toInt());
}

Rgb scaleRgb(Rgb c, double k) {
  k = k.clamp(0.0, 1.0);
  return ((c.$1 * k).toInt(), (c.$2 * k).toInt(), (c.$3 * k).toInt());
}

double angleDist(double a, double b) {
  final d = (a - b).abs() % 360;
  return math.min(d, 360 - d);
}
