import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:rctree_mobile/core/music.dart';

Float64List tone(double f, int n, int rate, [double amp = 0.5]) =>
    Float64List.fromList([for (var i = 0; i < n; i++) amp * math.sin(2 * math.pi * f * i / rate)]);

void main() {
  test('FFT finds a sine at its bin', () {
    const n = 1024;
    final re = Float64List.fromList([for (var i = 0; i < n; i++) math.sin(2 * math.pi * 64 * i / n)]);
    final im = Float64List(n);
    fft(re, im);
    var best = 0;
    for (var i = 1; i < n ~/ 2; i++) {
      if (re[i] * re[i] + im[i] * im[i] > re[best] * re[best] + im[best] * im[best]) best = i;
    }
    expect(best, 64);
  });

  test('bass tone lights the bass band, a sudden hit is a beat', () {
    final a = Analyzer();
    const rate = 44100;
    for (var k = 0; k < 40; k++) {
      a.feed(tone(80, 1024, rate), rate);
    }
    expect(a.bandLevels[0], greaterThan(0.5));
    for (var k = 0; k < 40; k++) {
      a.feed(tone(80, 1024, rate, 0.01), rate); // quiet
    }
    final before = a.beats;
    a.beatTime = -10;
    a.feed(tone(120, 1024, rate, 0.9), rate); // hit
    expect(a.beats, greaterThan(before));
  });
}
