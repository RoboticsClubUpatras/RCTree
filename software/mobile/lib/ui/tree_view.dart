// The tree in 3D: its four PCB blades and 28 glowing LEDs, slowly turning.
// Drag to turn it, tap an LED to paint it (when painting is on).
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../core/controller.dart';
import '../core/geometry.dart';

class TreeView extends StatefulWidget {
  final TreeController c;
  final void Function(int led)? onTapLed;
  const TreeView({super.key, required this.c, this.onTapLed});

  @override
  State<TreeView> createState() => _TreeViewState();
}

class _TreeViewState extends State<TreeView> with SingleTickerProviderStateMixin {
  late final AnimationController _anim =
      AnimationController(vsync: this, duration: const Duration(days: 1))..forward();
  double _angle = -0.5; // rad
  double _lastT = 0;
  DateTime _dragged = DateTime(2000);
  _Projection? _proj;

  @override
  void dispose() {
    _anim.dispose();
    super.dispose();
  }

  void _tick() {
    final t = _anim.lastElapsedDuration?.inMicroseconds.toDouble() ?? 0;
    final dt = (t - _lastT) / 1e6;
    _lastT = t;
    if (DateTime.now().difference(_dragged).inMilliseconds > 3500 && dt > 0 && dt < 0.5) {
      _angle += dt * 0.25;
    }
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onHorizontalDragUpdate: (d) {
        _dragged = DateTime.now();
        _angle -= d.delta.dx * 0.012;
      },
      onTapUp: (d) {
        final i = _proj?.hit(d.localPosition);
        if (i != null) widget.onTapLed?.call(i);
      },
      child: CustomPaint(
        painter: _TreePainter(
          repaint: Listenable.merge([_anim, widget.c]),
          state: this,
        ),
        size: Size.infinite,
      ),
    );
  }
}

class _Projection {
  final List<Offset> points;
  final double scale;
  _Projection(this.points, this.scale);

  int? hit(Offset p) {
    int? best;
    var bd = (26.0 * scale / 3.2).clamp(18.0, 34.0);
    for (var i = 0; i < points.length; i++) {
      final d = (points[i] - p).distance;
      if (d < bd) {
        bd = d;
        best = i;
      }
    }
    return best;
  }
}

class _TreePainter extends CustomPainter {
  final _TreeViewState state;
  _TreePainter({required Listenable repaint, required this.state}) : super(repaint: repaint);

  static const _tilt = 0.20; // rad, camera a little above the tree

  @override
  void paint(Canvas canvas, Size size) {
    state._tick();
    final c = state.widget.c;
    final g = c.g;
    final a = state._angle;
    final ca = math.cos(a), sa = math.sin(a);
    final ct = math.cos(_tilt), st = math.sin(_tilt);
    const treeH = 104.0, treeW = 92.0;
    final scale = math.min(size.height * 0.86 / treeH, size.width * 0.9 / treeW);
    final origin = Offset(size.width / 2, size.height * 0.5 + treeH * scale * 0.47);

    // (screen point, depth) of a scene point (mm)
    (Offset, double) proj(double x, double y, double z) {
      final xr = x * ca - y * sa;
      final yr = x * sa + y * ca; // + = away from the camera
      return (origin + Offset(xr * scale, (-z * ct - yr * st) * scale), yr);
    }

    // floor shadow
    final floor = Paint()
      ..shader = RadialGradient(colors: [
        Colors.black.withValues(alpha: 0.55),
        Colors.black.withValues(alpha: 0),
      ]).createShader(Rect.fromCenter(center: origin, width: 120 * scale, height: 40 * scale));
    canvas.drawOval(Rect.fromCenter(center: origin, width: 120 * scale, height: 30 * scale), floor);

    // the four blades (main board in X-Z, the two halves in Y-Z), back to front
    const r = 43.0, top = 101.0, bottom = -3.0;
    final blades = <(List<Offset>, double, bool)>[];
    for (final (dx, dy, half) in [(1.0, 0.0, false), (-1.0, 0.0, false), (0.0, -1.0, true), (0.0, 1.0, true)]) {
      final p0 = proj(0, 0, bottom), p1 = proj(dx * r, dy * r, bottom), p2 = proj(0, 0, top);
      final mid = proj(dx * r / 3, dy * r / 3, 30);
      blades.add(([p0.$1, p1.$1, p2.$1], mid.$2, half));
    }
    blades.sort((x, y) => y.$2.compareTo(x.$2));

    // LEDs, back to front
    final leds = <(int, Offset, double, double)>[];
    final pts = List<Offset>.filled(g.n, Offset.zero);
    for (final l in g.leds) {
      final (p, depth) = proj(l.pos[0], l.pos[1], l.pos[2]);
      pts[l.index] = p;
      final ny = l.normal[0] * sa + l.normal[1] * ca; // normal towards +y = away
      final facing = (-ny).clamp(0.0, 1.0);
      leds.add((l.index, p, depth, 0.42 + 0.58 * facing));
    }
    leds.sort((x, y) => y.$3.compareTo(x.$3));
    state._proj = _Projection(pts, scale);

    // draw blades with the LEDs that are behind each one first
    int li = 0;
    void drawLedsBehind(double depth) {
      while (li < leds.length && leds[li].$3 > depth) {
        _led(canvas, leds[li], c.pixels, scale);
        li++;
      }
    }

    for (final (poly, depth, half) in blades) {
      drawLedsBehind(depth);
      final path = Path()..addPolygon(poly, true);
      final rect = path.getBounds();
      canvas.drawPath(
          path,
          Paint()
            ..shader = LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: half
                  ? [const Color(0xFF0F3A26), const Color(0xFF07281A)]
                  : [const Color(0xFF145034), const Color(0xFF0A311F)],
            ).createShader(rect)
            ..color = Colors.white.withValues(alpha: 0.92));
      canvas.drawPath(
          path,
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.1
            ..color = const Color(0xFF3FAF73).withValues(alpha: 0.35));
    }
    drawLedsBehind(-1e9);
  }

  void _led(Canvas canvas, (int, Offset, double, double) l, List<Rgb> px, double scale) {
    final (i, p, _, facing) = l;
    final c = i < px.length ? px[i] : black;
    final lum = math.max(c.$1, math.max(c.$2, c.$3)) / 255.0;
    // the LED package itself
    canvas.drawCircle(p, 1.6 * scale / 3.2 + 1.4,
        Paint()..color = Color.fromARGB(255, 0xD8, 0xD8, 0xD0).withValues(alpha: 0.35 * facing));
    if (lum < 0.02) return;
    // boost dim colours so they stay visible
    final k = (0.35 + 0.65 * lum) / math.max(lum, 1e-3);
    final col = Color.fromARGB(255, (c.$1 * k).clamp(0, 255).toInt(),
        (c.$2 * k).clamp(0, 255).toInt(), (c.$3 * k).clamp(0, 255).toInt());
    final rr = (7 + 15 * lum) * scale / 3.2 * (0.6 + 0.4 * facing);
    canvas.drawCircle(
        p,
        rr,
        Paint()
          ..blendMode = BlendMode.plus
          ..shader = RadialGradient(colors: [
            col.withValues(alpha: 0.95 * facing * (0.4 + 0.6 * lum)),
            col.withValues(alpha: 0.25 * facing * lum),
            col.withValues(alpha: 0),
          ], stops: const [0, 0.35, 1])
              .createShader(Rect.fromCircle(center: p, radius: rr)));
    canvas.drawCircle(
        p,
        2.2 * scale / 3.2 + 0.8,
        Paint()
          ..blendMode = BlendMode.plus
          ..color = Color.lerp(col, Colors.white, 0.55)!.withValues(alpha: facing));
  }

  @override
  bool shouldRepaint(covariant _TreePainter old) => true;
}
