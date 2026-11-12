// Music sync from the phone's microphone: the same analysis and effects as
// the desktop app's music.py (4 log-spaced bands with automatic gain,
// loudness, spectral-flux beats), rendered at ~30 fps and sent to the tree.
import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:record/record.dart';

import 'geometry.dart';

const bands = [(30.0, 150.0), (150.0, 500.0), (500.0, 2000.0), (2000.0, 9000.0)];
const musicEffects = ['spectrum', 'pulse', 'fountain', 'spin', 'sparkle'];

/// In-place radix-2 FFT (re, im of length 2^k).
void fft(Float64List re, Float64List im) {
  final n = re.length;
  for (var i = 1, j = 0; i < n; i++) {
    var bit = n >> 1;
    for (; j & bit != 0; bit >>= 1) {
      j ^= bit;
    }
    j ^= bit;
    if (i < j) {
      var t = re[i];
      re[i] = re[j];
      re[j] = t;
      t = im[i];
      im[i] = im[j];
      im[j] = t;
    }
  }
  for (var len = 2; len <= n; len <<= 1) {
    final ang = -2 * math.pi / len;
    final wr = math.cos(ang), wi = math.sin(ang);
    for (var i = 0; i < n; i += len) {
      var cr = 1.0, ci = 0.0;
      for (var k = 0; k < len ~/ 2; k++) {
        final ar = re[i + k + len ~/ 2] * cr - im[i + k + len ~/ 2] * ci;
        final ai = re[i + k + len ~/ 2] * ci + im[i + k + len ~/ 2] * cr;
        re[i + k + len ~/ 2] = re[i + k] - ar;
        im[i + k + len ~/ 2] = im[i + k] - ai;
        re[i + k] += ar;
        im[i + k] += ai;
        final nr = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = nr;
      }
    }
  }
}

class Analyzer {
  static const size = 2048;
  double gain = 1.0;
  final _buf = Float64List(size);
  final _win = Float64List.fromList(
      [for (var i = 0; i < size; i++) 0.5 - 0.5 * math.cos(2 * math.pi * i / (size - 1))]);
  final _peak = List<double>.filled(bands.length, 1e-3);
  double _lvlPeak = 1e-3;
  Float64List? _prevLow;
  final _flux = <double>[];
  final _clock = Stopwatch()..start();

  List<double> bandLevels = List.filled(bands.length, 0);
  double level = 0, centroid = 0;
  int beats = 0;
  double beatTime = -10; // s

  double get now => _clock.elapsedMicroseconds / 1e6;

  void feed(Float64List mono, int rate) {
    final n = math.min(mono.length, size);
    _buf.setRange(0, size - n, _buf, n);
    _buf.setRange(size - n, size, mono, mono.length - n);
    final re = Float64List(size), im = Float64List(size);
    for (var i = 0; i < size; i++) {
      re[i] = _buf[i] * _win[i] * gain;
    }
    fft(re, im);
    final half = size ~/ 2 + 1;
    final spec = Float64List(half);
    for (var i = 0; i < half; i++) {
      spec[i] = math.sqrt(re[i] * re[i] + im[i] * im[i]);
    }
    final df = rate / size;
    final e = <double>[];
    for (final (lo, hi) in bands) {
      var s = 0.0, c = 0;
      for (var i = (lo / df).ceil(); i < half && i * df < hi; i++) {
        s += spec[i];
        c++;
      }
      e.add(c > 0 ? s / c : 0);
    }
    final b = <double>[];
    for (var k = 0; k < bands.length; k++) {
      _peak[k] = math.max(_peak[k] * 0.997, e[k]);
      b.add(math.pow((e[k] / (_peak[k] + 1e-9)).clamp(0.0, 1.0), 1.4).toDouble());
    }
    var sq = 0.0;
    for (var i = 0; i < n; i++) {
      sq += mono[i] * mono[i];
    }
    final rms = math.sqrt(sq / math.max(1, n)) * gain;
    _lvlPeak = math.max(_lvlPeak * 0.998, rms);
    final lvl = math.min(1.0, rms / (_lvlPeak + 1e-9));
    final silent = rms < 1e-4;
    // onset: positive spectral flux 30..2000 Hz
    final i0 = (30 / df).ceil(), i1 = math.min(half, (2000 / df).floor());
    final low = Float64List.sublistView(spec, i0, i1);
    var flux = 0.0;
    final prev = _prevLow;
    if (prev != null && prev.length == low.length) {
      for (var i = 0; i < low.length; i++) {
        flux += math.max(0, low[i] - prev[i]);
      }
    }
    _prevLow = Float64List.fromList(low);
    _flux.add(flux);
    if (_flux.length > 43) _flux.removeAt(0);
    final mean = _flux.reduce((a, b) => a + b) / _flux.length;
    final std = math.sqrt(_flux.map((x) => (x - mean) * (x - mean)).reduce((a, b) => a + b) /
        _flux.length);
    final t = now;
    final beat = !silent && flux > mean + 1.6 * std && flux > 1e-3 && t - beatTime > 0.22;
    var num = 0.0, den = 0.0;
    for (var i = 0; i < half; i++) {
      num += spec[i] * i * df;
      den += spec[i];
    }
    final cen = num / (den + 1e-9) / 6000.0;
    bandLevels = [
      for (var k = 0; k < bands.length; k++) silent ? 0.0 : 0.5 * b[k] + 0.5 * bandLevels[k]
    ];
    level = silent ? 0 : 0.4 * lvl + 0.6 * level;
    centroid = 0.8 * centroid + 0.2 * math.min(1.0, cen);
    if (beat) {
      beatTime = t;
      beats++;
    }
  }
}

class MusicSync {
  final Geometry g;
  final analyzer = Analyzer();
  final _rec = AudioRecorder();
  final _rnd = math.Random();
  StreamSubscription? _sub;
  String effect = 'spectrum';
  bool running = false;
  double _hue = 0, _spin = 0, _peakH = 0;
  int _lastBeats = 0;
  late final _spark = List<double>.filled(g.n, 0);
  late final _sparkCol = List<Rgb>.filled(g.n, (255, 255, 255));
  static const rate = 44100;

  MusicSync(this.g);

  Future<String?> start() async {
    if (running) return null;
    if (!await _rec.hasPermission()) return 'Microphone access is needed for music sync';
    try {
      final stream = await _rec.startStream(const RecordConfig(
          encoder: AudioEncoder.pcm16bits, sampleRate: rate, numChannels: 1,
          autoGain: false, echoCancel: false, noiseSuppress: false));
      _sub = stream.listen((bytes) {
        final bd = ByteData.sublistView(bytes);
        final n = bytes.length ~/ 2;
        final mono = Float64List(n);
        for (var i = 0; i < n; i++) {
          mono[i] = bd.getInt16(2 * i, Endian.little) / 32768.0;
        }
        if (n > 0) analyzer.feed(mono, rate);
      });
      running = true;
      return null;
    } catch (e) {
      return 'Microphone: $e';
    }
  }

  Future<void> stop() async {
    running = false;
    await _sub?.cancel();
    _sub = null;
    try {
      await _rec.stop();
    } catch (_) {}
  }

  List<Rgb> frame() {
    final a = analyzer;
    final sinceBeat = a.now - a.beatTime;
    final newBeat = a.beats != _lastBeats;
    _lastBeats = a.beats;
    if (newBeat) _hue = (_hue + 0.13 + _rnd.nextDouble() * 0.1) % 1.0;
    _hue = (_hue + 0.0008) % 1.0;
    switch (effect) {
      case 'pulse':
        final flash = math.exp(-sinceBeat * 5.0);
        final v = math.min(1.0, 0.15 * a.bandLevels[0] + flash);
        return List.filled(g.n, scaleRgb(hsv(_hue), v));
      case 'fountain':
        final lvl = math.pow(a.level, 0.8).toDouble();
        _peakH = math.max(lvl, _peakH - 0.012);
        return [
          for (final led in g.leds)
            led.height <= lvl
                ? hsv(0.33 - 0.33 * led.height)
                : (led.height - _peakH).abs() < 0.12
                    ? (255, 255, 255)
                    : black
        ];
      case 'spin':
        _spin = (_spin + 2.0 + 14.0 * a.level + (newBeat ? 90.0 : 0.0)) % 360;
        return [
          for (final led in g.leds)
            () {
              final d = angleDist(led.azimuth + led.tier * 20.0, _spin);
              final v = math.pow(math.max(0.0, 1.0 - d / 70.0), 2).toDouble();
              return hsv((_hue + led.height * 0.3) % 1.0, 1.0, math.max(v, 0.06 * a.level));
            }()
        ];
      case 'sparkle':
        final nNew = (a.bandLevels[3] * 3).toInt() + (newBeat ? 4 : 0);
        const cols = [(255, 255, 255), (255, 200, 80), (120, 160, 255)];
        for (var k = 0; k < nNew; k++) {
          final i = _rnd.nextInt(g.n);
          _spark[i] = 1.0;
          _sparkCol[i] = cols[_rnd.nextInt(3)];
        }
        final glow = a.bandLevels[0] * 0.35;
        return [
          for (var i = 0; i < g.n; i++)
            () {
              _spark[i] *= 0.85;
              final Rgb base = g.leds[i].tier >= g.tiers ~/ 2
                  ? ((255 * glow).toInt(), (40 * glow).toInt(), 0)
                  : (0, (255 * glow).toInt(), 0);
              final s = scaleRgb(_sparkCol[i], _spark[i]);
              return (
                math.min(255, base.$1 + s.$1),
                math.min(255, base.$2 + s.$2),
                math.min(255, base.$3 + s.$3)
              );
            }()
        ];
      default: // spectrum
        return [
          for (final led in g.leds)
            () {
              final int band = bands.length - 1 - math.min<int>(led.tier, bands.length - 1);
              return hsv((_hue + band * 0.18) % 1.0, 1.0, a.bandLevels[band]);
            }()
        ];
    }
  }
}
