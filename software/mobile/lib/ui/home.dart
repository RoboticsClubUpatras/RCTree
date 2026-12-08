import 'dart:async';
import 'dart:io';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../core/controller.dart';
import '../core/geometry.dart';
import '../core/music.dart';
import 'color_wheel.dart';
import 'connect_sheet.dart';
import 'tree_view.dart';

const effectIcons = {
  'cascade': Icons.waterfall_chart_rounded,
  'rainbow': Icons.looks_rounded,
  'spin': Icons.cyclone_rounded,
  'twinkle': Icons.auto_awesome_rounded,
  'candy': Icons.icecream_rounded,
  'breathe': Icons.air_rounded,
  'walk': Icons.directions_walk_rounded,
  'spectrum': Icons.equalizer_rounded,
  'pulse': Icons.favorite_rounded,
  'fountain': Icons.water_drop_rounded,
  'sparkle': Icons.flare_rounded,
};

String cap(String s) => s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);
Color rgbColor(Rgb c) => Color.fromARGB(255, c.$1, c.$2, c.$3);
Rgb colorRgb(Color c) =>
    ((c.r * 255).round(), (c.g * 255).round(), (c.b * 255).round());

class HomePage extends StatefulWidget {
  final TreeController c;
  const HomePage({super.key, required this.c});
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  int tab = 0;
  Rgb? paintColor; // painting LEDs by tapping them in the tree view
  TreeController get c => widget.c;

  @override
  void initState() {
    super.initState();
    c.addListener(_onChange);
  }

  @override
  void dispose() {
    c.removeListener(_onChange);
    super.dispose();
  }

  void _onChange() {
    final n = c.notice;
    if (n != null && mounted) {
      c.notice = null;
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(SnackBar(content: Text(n), behavior: SnackBarBehavior.floating));
    }
  }

  @override
  Widget build(BuildContext context) {
    final h = MediaQuery.sizeOf(context).height;
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: ListenableBuilder(
          listenable: c,
          builder: (context, _) => Column(children: [
            _Header(c: c),
            if (c.problem != null) _ProblemBanner(c: c),
            SizedBox(
              height: (h * 0.34).clamp(220.0, 380.0),
              child: Stack(children: [
                Positioned.fill(
                  child: TreeView(
                    c: c,
                    onTapLed: paintColor == null ? null : (i) => c.paint(i, paintColor!),
                  ),
                ),
                Positioned(left: 12, bottom: 4, child: _ModeChip(c: c)),
                if (paintColor != null)
                  Positioned(
                    right: 12,
                    bottom: 4,
                    child: ActionChip(
                      avatar: CircleAvatar(backgroundColor: rgbColor(paintColor!), radius: 9),
                      label: const Text('Tap LEDs · Done'),
                      onPressed: () => setState(() => paintColor = null),
                    ),
                  ),
              ]),
            ),
            Expanded(
              child: switch (tab) {
                0 => LightsPage(c: c, onPaint: (col) => setState(() => paintColor = col)),
                1 => MusicPage(c: c),
                2 => SoundPage(c: c),
                _ => TreePage(c: c),
              },
            ),
          ]),
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: tab,
        onDestinationSelected: (i) => setState(() => tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.lightbulb_outline_rounded),
              selectedIcon: Icon(Icons.lightbulb_rounded), label: 'Lights'),
          NavigationDestination(icon: Icon(Icons.graphic_eq_rounded), label: 'Music'),
          NavigationDestination(icon: Icon(Icons.music_note_outlined),
              selectedIcon: Icon(Icons.music_note_rounded), label: 'Sound'),
          NavigationDestination(icon: Icon(Icons.park_outlined),
              selectedIcon: Icon(Icons.park_rounded), label: 'Tree'),
        ],
      ),
    );
  }
}

// ============================================================================ header

class _Header extends StatelessWidget {
  final TreeController c;
  const _Header({required this.c});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context);
    final (icon, color) = switch (c.via) {
      Via.demo => (Icons.visibility_outlined, Colors.white54),
      Via.usb || Via.usbEthernet => (Icons.usb_rounded, c.connected ? const Color(0xFF4ADE80) : Colors.amber),
      Via.desktop => (Icons.wifi_rounded, c.connected ? const Color(0xFF4ADE80) : Colors.amber),
    };
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 10, 12, 0),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(c.title, style: t.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
                maxLines: 1, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 2),
            Row(children: [
              Icon(icon, size: 15, color: color),
              const SizedBox(width: 5),
              Flexible(
                child: Text(c.subtitle,
                    style: t.textTheme.bodySmall?.copyWith(color: Colors.white60),
                    maxLines: 1, overflow: TextOverflow.ellipsis),
              ),
            ]),
          ]),
        ),
        FilledButton.tonalIcon(
          onPressed: () => showConnectSheet(context, c),
          icon: const Icon(Icons.cable_rounded, size: 18),
          label: const Text('Connect'),
        ),
      ]),
    );
  }
}

class _ProblemBanner extends StatelessWidget {
  final TreeController c;
  const _ProblemBanner({required this.c});

  @override
  Widget build(BuildContext context) {
    final busy = c.problem!.endsWith('…');
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
      child: Material(
        color: busy ? const Color(0xFF13202E) : const Color(0xFF2B2111),
        borderRadius: BorderRadius.circular(14),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(14, 10, 8, 10),
          child: Row(children: [
            if (busy)
              const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
            else
              const Icon(Icons.info_outline_rounded, color: Colors.amber, size: 20),
            const SizedBox(width: 12),
            Expanded(child: Text(c.problem!, style: const TextStyle(fontSize: 13))),
            if (c.usbPermissionDenied)
              TextButton(onPressed: c.retryUsb, child: const Text('Allow'))
            else if (c.bootloaderFound && c.canUpdateFirmware && c.dfuStage == null)
              TextButton(onPressed: c.updateFirmware, child: const Text('Install'))
            else if (!busy)
              TextButton(onPressed: () => showConnectSheet(context, c), child: const Text('Help')),
          ]),
        ),
      ),
    );
  }
}

class _ModeChip extends StatelessWidget {
  final TreeController c;
  const _ModeChip({required this.c});
  @override
  Widget build(BuildContext context) {
    final (icon, text) = switch (c.mode) {
      'colours' => (Icons.palette_rounded, 'Your colours'),
      'music' => (Icons.graphic_eq_rounded, 'Music sync'),
      'teams' => (Icons.groups_rounded, 'Teams status${c.presence != null ? ' · ${c.presence}' : ''}'),
      _ => (effectIcons[c.effect] ?? Icons.blur_on_rounded, '${cap(c.effect)}${c.auto ? ' · auto' : ''}'),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
          color: Colors.black.withValues(alpha: 0.45), borderRadius: BorderRadius.circular(20)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(icon, size: 15, color: Colors.white70),
        const SizedBox(width: 6),
        Text(text, style: const TextStyle(fontSize: 12, color: Colors.white70)),
      ]),
    );
  }
}

// ============================================================================ shared bits

class Section extends StatelessWidget {
  final String title;
  final Widget? trailing;
  final List<Widget> children;
  const Section(this.title, {super.key, this.trailing, required this.children});

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 14),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Expanded(
              child: Text(title,
                  style: Theme.of(context)
                      .textTheme
                      .titleSmall
                      ?.copyWith(color: Colors.white70, letterSpacing: 0.3)),
            ),
            ?trailing,
          ]),
          const SizedBox(height: 10),
          ...children,
        ]),
      ),
    );
  }
}

class LabeledSlider extends StatefulWidget {
  final IconData icon;
  final String label;
  final double value, min, max;
  final String Function(double) format;
  final ValueChanged<double> onChangeEnd;
  const LabeledSlider(
      {super.key,
      required this.icon,
      required this.label,
      required this.value,
      this.min = 0,
      this.max = 1,
      required this.format,
      required this.onChangeEnd});

  @override
  State<LabeledSlider> createState() => _LabeledSliderState();
}

class _LabeledSliderState extends State<LabeledSlider> {
  double? _drag;
  Timer? _throttle;

  @override
  Widget build(BuildContext context) {
    final v = (_drag ?? widget.value).clamp(widget.min, widget.max);
    return Row(children: [
      Icon(widget.icon, size: 20, color: Colors.white60),
      const SizedBox(width: 8),
      SizedBox(width: 74, child: Text(widget.label, style: const TextStyle(fontSize: 13))),
      Expanded(
        child: Slider(
          value: v,
          min: widget.min,
          max: widget.max,
          onChanged: (x) {
            setState(() => _drag = x);
            // live while dragging, at most ~8 updates per second
            _throttle ??= Timer(const Duration(milliseconds: 120), () {
              _throttle = null;
              if (_drag != null) widget.onChangeEnd(_drag!);
            });
          },
          onChangeEnd: (x) {
            _throttle?.cancel();
            _throttle = null;
            widget.onChangeEnd(x);
            setState(() => _drag = null);
          },
        ),
      ),
      SizedBox(
          width: 48,
          child: Text(widget.format(v),
              textAlign: TextAlign.right,
              style: const TextStyle(fontSize: 13, fontFeatures: [FontFeature.tabularFigures()]))),
    ]);
  }
}

double speedToSlider(int pct) => math.log(pct.clamp(10, 1000) / 10) / math.log(100);
int sliderToSpeed(double s) => (10 * math.pow(100, s)).round();

// ============================================================================ lights

class LightsPage extends StatelessWidget {
  final TreeController c;
  final ValueChanged<Rgb> onPaint;
  const LightsPage({super.key, required this.c, required this.onPaint});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return ListView(padding: const EdgeInsets.only(top: 10, bottom: 20), children: [
      Section('Effects',
          trailing: Row(mainAxisSize: MainAxisSize.min, children: [
            IconButton(
                tooltip: 'Previous', onPressed: () => c.step(false),
                icon: const Icon(Icons.skip_previous_rounded)),
            IconButton(
                tooltip: 'Next', onPressed: () => c.step(true),
                icon: const Icon(Icons.skip_next_rounded)),
          ]),
          children: [
            GridView.count(
              crossAxisCount: 4,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              childAspectRatio: 0.95,
              children: [
                for (final e in c.effects)
                  _EffectTile(
                    name: e,
                    selected: c.mode == 'effect' && c.effect == e,
                    onTap: () => c.setEffect(e),
                  ),
              ],
            ),
            const SizedBox(height: 6),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Auto'),
              subtitle: const Text('Change effect every few seconds'),
              value: c.auto,
              onChanged: c.setAuto,
            ),
          ]),
      Section('Look', children: [
        LabeledSlider(
          icon: Icons.light_mode_rounded,
          label: 'Brightness',
          value: c.brightness / 255,
          format: (v) => '${(v * 100).round()} %',
          onChangeEnd: (v) => c.setBrightness((v * 255).round()),
        ),
        LabeledSlider(
          icon: Icons.speed_rounded,
          label: 'Speed',
          value: speedToSlider(c.speed),
          format: (v) => '${sliderToSpeed(v)} %',
          onChangeEnd: (v) => c.setSpeed(sliderToSpeed(v)),
        ),
      ]),
      Section('Colours',
          trailing: c.mode == 'colours'
              ? TextButton.icon(
                  onPressed: c.resume,
                  icon: const Icon(Icons.auto_mode_rounded, size: 18),
                  label: const Text('Back to effects'))
              : null,
          children: [
            Wrap(spacing: 10, runSpacing: 10, children: [
              for (final f in c.favourites)
                _Swatch(color: rgbColor(parseHex(f)), onTap: () => c.fill(parseHex(f))),
              InkWell(
                borderRadius: BorderRadius.circular(22),
                onTap: () => showColorSheet(context, c, onPaint),
                child: Container(
                  width: 44,
                  height: 44,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: const SweepGradient(colors: [
                      Colors.red, Colors.yellow, Colors.green, Colors.cyan, Colors.blue,
                      Colors.purple, Colors.red
                    ]),
                    border: Border.all(color: Colors.white24, width: 2),
                  ),
                  child: const Icon(Icons.add_rounded, color: Colors.white),
                ),
              ),
            ]),
          ]),
      Section('Scenes',
          trailing: IconButton(
              tooltip: 'Save what the tree shows now',
              onPressed: () => _saveScene(context),
              icon: Icon(Icons.bookmark_add_outlined, color: scheme.primary)),
          children: [
            SizedBox(
              height: 64,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                for (final s in c.sceneList)
                  Padding(
                    padding: const EdgeInsets.only(right: 10),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(16),
                      onTap: () => c.applyScene(s.id),
                      onLongPress: c.isDesktop && !c.canSaveToTree
                          ? null
                          : () => _sceneMenu(context, s.id, s.name),
                      child: Ink(
                        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                        decoration: BoxDecoration(
                          color: scheme.surfaceContainerHighest,
                          borderRadius: BorderRadius.circular(16),
                        ),
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Row(mainAxisSize: MainAxisSize.min, children: [
                                Text(s.name, style: const TextStyle(fontWeight: FontWeight.w600)),
                                if (s.onTree) ...[
                                  const SizedBox(width: 6),
                                  Icon(Icons.memory_rounded, size: 16, color: scheme.primary),
                                ],
                              ]),
                              Text(cap(s.subtitle),
                                  style: const TextStyle(fontSize: 12, color: Colors.white54)),
                            ]),
                      ),
                    ),
                  ),
              ]),
            ),
            if (c.canSaveToTree)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Row(children: [
                  const Icon(Icons.memory_rounded, size: 16, color: Colors.white54),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text('At power-up: ${c.powerUpText}',
                        style: const TextStyle(fontSize: 12, color: Colors.white54)),
                  ),
                  if (c.hasTreeScene)
                    TextButton(onPressed: c.forgetTreeScene, child: const Text('Reset')),
                ]),
              ),
            if (c.canSaveToTree)
              const Text('Long-press a scene to keep it on the tree for power-up.',
                  style: TextStyle(fontSize: 11, color: Colors.white38)),
          ]),
    ]);
  }

  /// Long-press on a scene: keep it on the tree for power-up, or delete it.
  Future<void> _sceneMenu(BuildContext context, String id, String name) async {
    final pick = await showModalBottomSheet<String>(
        context: context,
        builder: (_) => SafeArea(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                ListTile(title: Text(name, style: const TextStyle(fontWeight: FontWeight.w600))),
                if (c.canSaveToTree)
                  ListTile(
                    leading: const Icon(Icons.memory_rounded),
                    title: const Text('Save to tree'),
                    subtitle: const Text('The tree shows it at power-up, without the app'),
                    onTap: () => Navigator.pop(context, 'tree'),
                  ),
                if (!c.isDesktop)
                  ListTile(
                    leading: const Icon(Icons.delete_outline_rounded),
                    title: const Text('Delete'),
                    onTap: () => Navigator.pop(context, 'delete'),
                  ),
              ]),
            ));
    if (pick == 'tree') await c.saveToTree(id);
    if (pick == 'delete' && context.mounted) {
      final ok = await showDialog<bool>(
          context: context,
          builder: (_) => AlertDialog(
                title: Text('Delete "$name"?'),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(context, false),
                      child: const Text('Cancel')),
                  FilledButton(
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('Delete')),
                ],
              ));
      if (ok == true) c.deleteScene(id);
    }
  }

  Future<void> _saveScene(BuildContext context) async {
    final ctl = TextEditingController();
    final name = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Save scene'),
        content: TextField(
            controller: ctl,
            autofocus: true,
            decoration: const InputDecoration(hintText: 'Name, e.g. Cosy'),
            onSubmitted: (v) => Navigator.pop(ctx, v)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, ctl.text), child: const Text('Save')),
        ],
      ),
    );
    if (name != null && name.trim().isNotEmpty) await c.saveScene(name.trim());
  }
}

class _EffectTile extends StatelessWidget {
  final String name;
  final bool selected;
  final VoidCallback onTap;
  const _EffectTile({required this.name, required this.selected, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final s = Theme.of(context).colorScheme;
    return InkWell(
      borderRadius: BorderRadius.circular(18),
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        decoration: BoxDecoration(
          color: selected ? s.primaryContainer : s.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: selected ? s.primary : Colors.transparent, width: 1.5),
        ),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Icon(effectIcons[name] ?? Icons.blur_on_rounded,
              color: selected ? s.onPrimaryContainer : Colors.white70),
          const SizedBox(height: 6),
          Text(cap(name),
              style: TextStyle(
                  fontSize: 12,
                  fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
                  color: selected ? s.onPrimaryContainer : Colors.white70)),
        ]),
      ),
    );
  }
}

class _Swatch extends StatelessWidget {
  final Color color;
  final VoidCallback onTap;
  const _Swatch({required this.color, required this.onTap});
  @override
  Widget build(BuildContext context) => InkWell(
        borderRadius: BorderRadius.circular(22),
        onTap: onTap,
        child: Container(
          width: 44,
          height: 44,
          decoration: BoxDecoration(
            color: color,
            shape: BoxShape.circle,
            border: Border.all(color: Colors.white24, width: 2),
            boxShadow: [BoxShadow(color: color.withValues(alpha: 0.45), blurRadius: 12)],
          ),
        ),
      );
}

Future<void> showColorSheet(BuildContext context, TreeController c, ValueChanged<Rgb> onPaint) {
  var hsv = HSVColor.fromAHSV(1, 30, 0.9, 1);
  return showModalBottomSheet(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (ctx) => StatefulBuilder(builder: (ctx, set) {
      final rgb = colorRgb(hsv.toColor());
      return SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(24, 0, 24, 16),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            SizedBox(
              width: 260,
              child: ColorWheel(
                value: hsv,
                onChanged: (v) => set(() => hsv = v.withValue(hsv.value)),
                onChangeEnd: (_) => c.fill(colorRgb(hsv.toColor())),
              ),
            ),
            const SizedBox(height: 12),
            Row(children: [
              const Icon(Icons.brightness_6_rounded, color: Colors.white60),
              Expanded(
                child: Slider(
                  value: hsv.value,
                  min: 0.05,
                  onChanged: (v) => set(() => hsv = hsv.withValue(v)),
                  onChangeEnd: (_) => c.fill(colorRgb(hsv.toColor())),
                ),
              ),
            ]),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(
                child: FilledButton.icon(
                  onPressed: () {
                    c.fill(rgb);
                    c.addFavourite(rgb);
                    Navigator.pop(ctx);
                  },
                  icon: const Icon(Icons.format_color_fill_rounded),
                  label: const Text('Whole tree'),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: FilledButton.tonalIcon(
                  onPressed: () {
                    c.addFavourite(rgb);
                    onPaint(rgb);
                    Navigator.pop(ctx);
                  },
                  icon: const Icon(Icons.brush_rounded),
                  label: const Text('Paint LEDs'),
                ),
              ),
            ]),
          ]),
        ),
      );
    }),
  );
}

// ============================================================================ music

class MusicPage extends StatelessWidget {
  final TreeController c;
  const MusicPage({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final on = c.musicOn;
    final current = c.isDesktop ? c.desktopMusicEffect : c.musicEffect;
    return ListView(padding: const EdgeInsets.only(top: 10, bottom: 20), children: [
      Section(c.isDesktop ? 'Music sync on ${c.desktop?.name}' : 'Music sync', children: [
        Text(
          c.isDesktop
              ? 'The computer follows what it plays itself (system audio), the tree dances to it.'
              : 'The phone listens with its microphone: put it near the speaker.',
          style: const TextStyle(color: Colors.white60, fontSize: 13),
        ),
        const SizedBox(height: 18),
        Center(
          child: GestureDetector(
            onTap: () async {
              if (on) {
                await c.stopMusic();
              } else {
                final err = await c.startMusic();
                if (err != null) c.say(err);
              }
            },
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 250),
              width: 132,
              height: 132,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: on
                    ? const LinearGradient(colors: [Color(0xFF22C55E), Color(0xFF0EA5E9)])
                    : null,
                color: on ? null : scheme.surfaceContainerHighest,
                boxShadow: on
                    ? [BoxShadow(color: const Color(0xFF22C55E).withValues(alpha: 0.5), blurRadius: 30)]
                    : null,
              ),
              child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                Icon(on ? Icons.stop_rounded : (c.isDesktop ? Icons.computer_rounded : Icons.mic_rounded),
                    size: 44),
                const SizedBox(height: 4),
                Text(on ? 'Stop' : 'Start', style: const TextStyle(fontWeight: FontWeight.w600)),
              ]),
            ),
          ),
        ),
        if (!c.isDesktop && on) ...[
          const SizedBox(height: 18),
          _Meter(c: c),
        ],
      ]),
      Section('Effect', children: [
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final e in musicEffects)
            ChoiceChip(
              avatar: Icon(effectIcons[e], size: 18),
              label: Text(cap(e)),
              selected: current == e,
              onSelected: (_) => c.setMusicEffect(e),
            ),
        ]),
      ]),
      if (!c.isDesktop)
        Section('Sensitivity', children: [
          LabeledSlider(
            icon: Icons.hearing_rounded,
            label: 'Gain',
            value: c.musicGain,
            min: 0.2,
            max: 4,
            format: (v) => '${v.toStringAsFixed(1)}×',
            onChangeEnd: c.setMusicGain,
          ),
        ]),
    ]);
  }
}

class _Meter extends StatelessWidget {
  final TreeController c;
  const _Meter({required this.c});
  @override
  Widget build(BuildContext context) {
    final b = c.music.analyzer.bandLevels;
    const names = ['Bass', 'Low', 'Mid', 'High'];
    return SizedBox(
      height: 70,
      child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
        for (var i = 0; i < b.length; i++)
          Expanded(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6),
              child: Column(mainAxisAlignment: MainAxisAlignment.end, children: [
                AnimatedContainer(
                  duration: const Duration(milliseconds: 60),
                  height: 6 + 44 * b[i],
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(6),
                    color: HSVColor.fromAHSV(1, 140 - i * 40.0, 0.8, 1).toColor(),
                  ),
                ),
                const SizedBox(height: 4),
                Text(names[i], style: const TextStyle(fontSize: 11, color: Colors.white54)),
              ]),
            ),
          ),
      ]),
    );
  }
}

// ============================================================================ sound

class SoundPage extends StatelessWidget {
  final TreeController c;
  const SoundPage({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    return ListView(padding: const EdgeInsets.only(top: 10, bottom: 20), children: [
      Section('Buzzer',
          trailing: TextButton.icon(
              onPressed: c.stopSound,
              icon: const Icon(Icons.volume_off_rounded, size: 18),
              label: const Text('Stop')),
          children: [
            LabeledSlider(
              icon: Icons.volume_up_rounded,
              label: 'Volume',
              value: c.volume / 100,
              format: (v) => '${(v * 100).round()} %',
              onChangeEnd: (v) => c.setVolume((v * 100).round()),
            ),
          ]),
      Section('Play', children: [
        const Text('Tap the keys to play the buzzer',
            style: TextStyle(color: Colors.white60, fontSize: 13)),
        const SizedBox(height: 8),
        _PianoKeys(c: c),
      ]),
      Section('Melodies', children: [
        for (final m in melodies.keys)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const CircleAvatar(child: Icon(Icons.music_note_rounded, size: 20)),
            title: Text(m),
            trailing: IconButton.filledTonal(
                onPressed: () => c.playMelody(m), icon: const Icon(Icons.play_arrow_rounded)),
            onTap: () => c.playMelody(m),
          ),
      ]),
    ]);
  }
}

class _PianoKeys extends StatelessWidget {
  final TreeController c;
  const _PianoKeys({required this.c});

  static const white = [('C', 523), ('D', 587), ('E', 659), ('F', 698), ('G', 784), ('A', 880),
    ('B', 988), ('C', 1047)];
  static const black = {0: 554, 1: 622, 3: 740, 4: 831, 5: 932}; // after white key i

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: 130,
      child: LayoutBuilder(builder: (context, box) {
        final w = box.maxWidth / white.length;
        return Stack(children: [
          Row(children: [
            for (final (n, f) in white)
              _Key(width: w - 3, height: 130, black: false, label: n, onTap: () => c.tone(f)),
          ]),
          for (final e in black.entries)
            Positioned(
              left: w * (e.key + 1) - w * 0.3,
              child: _Key(width: w * 0.6, height: 80, black: true, onTap: () => c.tone(e.value)),
            ),
        ]);
      }),
    );
  }
}

class _Key extends StatefulWidget {
  final double width, height;
  final bool black;
  final String? label;
  final VoidCallback onTap;
  const _Key({required this.width, required this.height, required this.black, this.label, required this.onTap});
  @override
  State<_Key> createState() => _KeyState();
}

class _KeyState extends State<_Key> {
  bool down = false;
  @override
  Widget build(BuildContext context) {
    final base = widget.black ? const Color(0xFF111827) : const Color(0xFFE5E7EB);
    return GestureDetector(
      onTapDown: (_) {
        setState(() => down = true);
        widget.onTap();
      },
      onTapUp: (_) => setState(() => down = false),
      onTapCancel: () => setState(() => down = false),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 80),
        width: widget.width,
        height: widget.height,
        margin: EdgeInsets.symmetric(horizontal: widget.black ? 0 : 1.5),
        alignment: Alignment.bottomCenter,
        padding: const EdgeInsets.only(bottom: 8),
        decoration: BoxDecoration(
          color: down ? const Color(0xFF4ADE80) : base,
          borderRadius: const BorderRadius.vertical(bottom: Radius.circular(10)),
          border: Border.all(color: Colors.black26),
        ),
        child: widget.label == null
            ? null
            : Text(widget.label!, style: const TextStyle(color: Colors.black54, fontSize: 12)),
      ),
    );
  }
}

// ============================================================================ tree

class TreePage extends StatelessWidget {
  final TreeController c;
  const TreePage({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    final t = c.telemetry;
    final leds = (t['leds'] as Map?) ?? {};
    final mcu = (t['mcu'] as Map?) ?? {};
    final light = (t['light'] as Map?) ?? {};
    final up = (t['uptime_ms'] as num?)?.toInt();
    String fmtUp(int ms) {
      final s = ms ~/ 1000;
      return s < 3600 ? '${s ~/ 60} min' : '${s ~/ 3600} h ${(s % 3600) ~/ 60} min';
    }

    return ListView(padding: const EdgeInsets.only(top: 10, bottom: 20), children: [
      Section('Live', children: [
        if (!c.connected)
          const Text('Connect a tree to see its sensors.', style: TextStyle(color: Colors.white60))
        else
          GridView.count(
            crossAxisCount: 3,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            childAspectRatio: 1.25,
            mainAxisSpacing: 8,
            crossAxisSpacing: 8,
            children: [
              _Metric(Icons.bolt_rounded, '${leds['current_ma'] ?? '–'}', 'mA LEDs'),
              _Metric(Icons.thermostat_rounded,
                  (mcu['temp_c'] as num?)?.toStringAsFixed(1) ?? '–', '°C chip'),
              _Metric(Icons.wb_sunny_rounded,
                  (light['lux'] as num?)?.toStringAsFixed(0) ?? '–', 'lux'),
              _Metric(Icons.animation_rounded,
                  (leds['fps'] as num?)?.toStringAsFixed(0) ?? '–', 'fps'),
              _Metric(Icons.timer_outlined, up == null ? '–' : fmtUp(up), 'uptime'),
              _Metric(Icons.memory_rounded, '${c.info['fw'] ?? '–'}', 'firmware'),
            ],
          ),
      ]),
      if (c.isDirect)
        Section('Power from this phone', children: [
          const Text(
              'The phone powers the tree over USB-C. The LED current is capped so the phone\'s '
              'port is not overloaded; lower it if the tree restarts or the phone stops it.',
              style: TextStyle(color: Colors.white60, fontSize: 13)),
          const SizedBox(height: 6),
          LabeledSlider(
            icon: Icons.electric_bolt_rounded,
            label: 'LED limit',
            value: c.phonePowerLimit.toDouble(),
            min: 150,
            max: 900,
            format: (v) => '${v.round()} mA',
            onChangeEnd: (v) => c.setPhonePowerLimit((v / 10).round() * 10),
          ),
        ]),
      if (c.isDesktop)
        Section('Microsoft Teams', children: [
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Show my Teams status'),
            subtitle: Text(c.teams
                ? 'Status: ${c.presence ?? 'unknown'} (read by ${c.desktop?.name})'
                : 'The tree turns green, red or amber with your status on ${c.desktop?.name}'),
            value: c.teams,
            onChanged: c.connected ? c.setTeams : null,
          ),
        ]),
      Section('Tree', children: [
        Wrap(spacing: 10, runSpacing: 10, children: [
          OutlinedButton.icon(
              onPressed: c.connected ? c.identify : null,
              icon: const Icon(Icons.travel_explore_rounded),
              label: const Text('Identify LEDs')),
          if (!c.isDesktop)
            OutlinedButton.icon(
                onPressed: c.connected ? c.reboot : null,
                icon: const Icon(Icons.restart_alt_rounded),
                label: const Text('Restart')),
        ]),
      ]),
      if (Platform.isAndroid)
        Section('Firmware', children: [
          Text(
              'Installs RCTree firmware ${c.bundledFirmware ?? ''} over USB-C '
              '(the tree runs ${c.info['fw'] ?? 'unknown'}).',
              style: const TextStyle(color: Colors.white60, fontSize: 13)),
          const SizedBox(height: 10),
          if (c.dfuStage != null) ...[
            LinearProgressIndicator(value: c.dfuProgress, borderRadius: BorderRadius.circular(4)),
            const SizedBox(height: 6),
            Text('${cap(c.dfuStage!)} ${((c.dfuProgress ?? 0) * 100).round()} %',
                style: const TextStyle(fontSize: 13)),
            const Text('Keep the tree plugged in.', style: TextStyle(color: Colors.amber, fontSize: 12)),
          ] else
            FilledButton.tonalIcon(
              onPressed: c.canUpdateFirmware ? () => _confirmUpdate(context) : null,
              icon: const Icon(Icons.system_update_alt_rounded),
              label: const Text('Update firmware'),
            ),
          if (!c.canUpdateFirmware && c.dfuStage == null)
            const Padding(
              padding: EdgeInsets.only(top: 6),
              child: Text('Plug the tree into this phone to update it.',
                  style: TextStyle(color: Colors.white38, fontSize: 12)),
            ),
        ]),
    ]);
  }

  Future<void> _confirmUpdate(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Update the firmware?'),
        content: Text('The tree restarts into its update mode, RCTree ${c.bundledFirmware} is '
            'written and checked, then the tree starts again. It takes about 20 seconds. '
            'Android may ask once more for USB access.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Update')),
        ],
      ),
    );
    if (ok == true) await c.updateFirmware();
  }
}

class _Metric extends StatelessWidget {
  final IconData icon;
  final String value, unit;
  const _Metric(this.icon, this.value, this.unit);
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(16),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, size: 18, color: Colors.white54),
          const Spacer(),
          Text(value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
          Text(unit, style: const TextStyle(fontSize: 11, color: Colors.white54)),
        ]),
      );
}
