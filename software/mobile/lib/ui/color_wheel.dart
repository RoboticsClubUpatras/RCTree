// Hue / saturation wheel: drag anywhere on it to pick a colour.
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

class ColorWheel extends StatefulWidget {
  final HSVColor value;
  final ValueChanged<HSVColor> onChanged;
  final ValueChanged<HSVColor>? onChangeEnd;
  const ColorWheel({super.key, required this.value, required this.onChanged, this.onChangeEnd});

  @override
  State<ColorWheel> createState() => _ColorWheelState();
}

class _ColorWheelState extends State<ColorWheel> {
  HSVColor _pick(Offset p, Size s) {
    final c = s.center(Offset.zero);
    final d = p - c;
    final r = s.shortestSide / 2;
    final hue = (math.atan2(d.dy, d.dx) * 180 / math.pi + 360) % 360;
    final sat = (d.distance / r).clamp(0.0, 1.0);
    return HSVColor.fromAHSV(1, hue, sat, 1);
  }

  @override
  Widget build(BuildContext context) {
    return AspectRatio(
      aspectRatio: 1,
      child: LayoutBuilder(builder: (context, box) {
        final size = Size.square(box.biggest.shortestSide);
        void update(Offset p, {bool end = false}) {
          final v = _pick(p, size);
          widget.onChanged(v);
          if (end) widget.onChangeEnd?.call(v);
        }

        return GestureDetector(
          onPanDown: (d) => update(d.localPosition),
          onPanUpdate: (d) => update(d.localPosition),
          onPanEnd: (_) => widget.onChangeEnd?.call(widget.value),
          onTapUp: (d) => update(d.localPosition, end: true),
          child: CustomPaint(size: size, painter: _WheelPainter(widget.value)),
        );
      }),
    );
  }
}

class _WheelPainter extends CustomPainter {
  final HSVColor v;
  _WheelPainter(this.v);

  @override
  void paint(Canvas canvas, Size s) {
    final c = s.center(Offset.zero);
    final r = s.shortestSide / 2;
    final rect = Rect.fromCircle(center: c, radius: r);
    canvas.drawCircle(
        c,
        r,
        Paint()
          ..shader = SweepGradient(colors: [
            for (var h = 0; h <= 360; h += 30) HSVColor.fromAHSV(1, h % 360.0, 1, 1).toColor()
          ]).createShader(rect));
    canvas.drawCircle(
        c,
        r,
        Paint()
          ..shader = const RadialGradient(colors: [Colors.white, Color(0x00FFFFFF)])
              .createShader(rect));
    final a = v.hue * math.pi / 180;
    final p = c + Offset(math.cos(a), math.sin(a)) * v.saturation * r;
    canvas.drawCircle(p, 13, Paint()..color = Colors.black.withValues(alpha: 0.35));
    canvas.drawCircle(p, 11, Paint()..color = v.toColor());
    canvas.drawCircle(
        p,
        11,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 3
          ..color = Colors.white);
  }

  @override
  bool shouldRepaint(_WheelPainter old) => old.v != v;
}
