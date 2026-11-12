// Where the tree is: plugged into this phone (USB-C) or into a computer
// running the RCTree desktop app on the same Wi-Fi.
import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../core/controller.dart';
import '../core/remote.dart';

Future<void> showConnectSheet(BuildContext context, TreeController c) => showModalBottomSheet(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (_) => DraggableScrollableSheet(
        expand: false,
        initialChildSize: 0.75,
        maxChildSize: 0.95,
        builder: (ctx, scroll) => ListenableBuilder(
          listenable: Listenable.merge([c, c.desktops]),
          builder: (ctx, _) => _ConnectSheet(c: c, scroll: scroll),
        ),
      ),
    );

class _ConnectSheet extends StatelessWidget {
  final TreeController c;
  final ScrollController scroll;
  const _ConnectSheet({required this.c, required this.scroll});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context);
    final usbActive = c.desktopTarget == null;
    return ListView(controller: scroll, padding: const EdgeInsets.fromLTRB(20, 0, 20, 30), children: [
      Text('Connect', style: t.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
      const SizedBox(height: 16),
      _Option(
        icon: Icons.usb_rounded,
        title: 'USB-C cable',
        subtitle: c.isDirect && c.connected
            ? 'Connected · ${c.info['name'] ?? 'RCTree'} at ${c.link?.address}'
            : usbActive
                ? 'Waiting for a tree…'
                : 'Plug the tree into this phone',
        selected: usbActive,
        onTap: () {
          c.useDesktop(null);
        },
      ),
      if (usbActive && !c.connected) _UsbHelp(c: c),
      const SizedBox(height: 22),
      Row(children: [
        Expanded(
            child: Text('Computers on this network',
                style: t.textTheme.titleSmall?.copyWith(color: Colors.white70))),
        TextButton.icon(
          onPressed: () => _addManual(context),
          icon: const Icon(Icons.add_rounded, size: 18),
          label: const Text('Add address'),
        ),
      ]),
      const Text(
          'Control a tree plugged into a computer running the RCTree desktop app. '
          'On the computer: Settings › Phones › Pair a phone.',
          style: TextStyle(color: Colors.white60, fontSize: 13)),
      const SizedBox(height: 10),
      if (c.desktops.error != null)
        Text(c.desktops.error!, style: const TextStyle(color: Colors.amber, fontSize: 13)),
      if (c.desktops.list.isEmpty)
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 18),
          child: Row(children: [
            SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
            SizedBox(width: 12),
            Expanded(
              child: Text('Looking for RCTree desktops… Allow phones in the desktop app\'s '
                  'Settings › Phones.', style: TextStyle(color: Colors.white54, fontSize: 13)),
            ),
          ]),
        ),
      for (final d in c.desktops.list)
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: _Option(
            icon: Icons.computer_rounded,
            title: d.name,
            subtitle: [
              d.online ? 'online' : 'not seen right now',
              d.paired ? 'paired' : 'tap to pair',
            ].join(' · '),
            dot: d.online ? const Color(0xFF4ADE80) : Colors.white24,
            selected: c.desktopTarget == d.id,
            onTap: () async {
              if (!d.paired && !await _pair(context, d)) return;
              await c.useDesktop(d);
              if (context.mounted) Navigator.pop(context);
            },
            trailing: d.paired
                ? IconButton(
                    tooltip: 'Forget',
                    onPressed: () async {
                      if (c.desktopTarget == d.id) await c.useDesktop(null);
                      await c.desktops.forget(d);
                    },
                    icon: const Icon(Icons.link_off_rounded))
                : null,
          ),
        ),
    ]);
  }

  Future<bool> _pair(BuildContext context, Desktop d) async {
    final ctl = TextEditingController();
    String? err;
    var busy = false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(builder: (ctx, set) {
        Future<void> go() async {
          set(() {
            busy = true;
            err = null;
          });
          try {
            await c.desktops.pair(d, ctl.text.replaceAll(' ', ''),
                Platform.isIOS ? 'iPhone' : 'Android phone');
            if (ctx.mounted) Navigator.pop(ctx, true);
          } on RemoteError catch (e) {
            set(() {
              busy = false;
              err = e.message;
            });
          }
        }

        return AlertDialog(
          title: Text('Pair with ${d.name}'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            const Text('In the RCTree desktop app open Settings › Phones and press '
                '"Pair a phone". Enter the code it shows.'),
            const SizedBox(height: 14),
            TextField(
              controller: ctl,
              autofocus: true,
              keyboardType: TextInputType.number,
              maxLength: 7,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 28, letterSpacing: 8, fontWeight: FontWeight.w600),
              decoration: InputDecoration(counterText: '', hintText: '000000', errorText: err),
              onSubmitted: (_) => go(),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: busy ? null : go, child: const Text('Pair')),
          ],
        );
      }),
    );
    return ok == true;
  }

  Future<void> _addManual(BuildContext context) async {
    final ctl = TextEditingController();
    final text = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Add a computer'),
        content: TextField(
          controller: ctl,
          autofocus: true,
          keyboardType: TextInputType.url,
          decoration: const InputDecoration(hintText: '192.168.1.20 or 192.168.1.20:5590'),
          onSubmitted: (v) => Navigator.pop(ctx, v),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, ctl.text), child: const Text('Add')),
        ],
      ),
    );
    if (text == null || text.trim().isEmpty) return;
    try {
      final d = await c.desktops.addManual(text);
      if (context.mounted && !d.paired && await _pair(context, d)) {
        await c.useDesktop(d);
        if (context.mounted) Navigator.pop(context);
      }
    } catch (e) {
      c.say('$e');
    }
  }
}

class _UsbHelp extends StatelessWidget {
  final TreeController c;
  const _UsbHelp({required this.c});

  @override
  Widget build(BuildContext context) {
    final tips = Platform.isIOS
        ? const [
            'iPhone 15 or newer, or an iPad with USB-C, on iOS 17 or later.',
            'Unlock the phone and tap "Allow" when asked about the accessory.',
            'The tree shows up as Ethernet in Settings. Keep Wi-Fi on: the tree never '
                'takes over the internet connection.',
            'Allow "Local Network" for RCTree when asked (Settings › Privacy & Security › Local Network).',
          ]
        : const [
            'Use a USB-C to USB-C data cable, or an OTG adapter with the tree\'s cable.',
            'Some phones need OTG switched on in Settings (search for "OTG").',
            'Tap "Allow" and tick "Always open RCTree" when Android asks about the tree.',
            'Nothing happens? Try the plug the other way round or another cable: '
                'charge-only cables have no data wires.',
          ];
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 10, 8, 0),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        for (final t in tips)
          Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Padding(
                padding: EdgeInsets.only(top: 2),
                child: Icon(Icons.check_circle_outline_rounded, size: 16, color: Colors.white38),
              ),
              const SizedBox(width: 8),
              Expanded(child: Text(t, style: const TextStyle(fontSize: 13, color: Colors.white70))),
            ]),
          ),
        if (Platform.isAndroid)
          TextButton.icon(
              onPressed: c.retryUsb,
              icon: const Icon(Icons.refresh_rounded, size: 18),
              label: const Text('Try again')),
      ]),
    );
  }
}

class _Option extends StatelessWidget {
  final IconData icon;
  final String title, subtitle;
  final bool selected;
  final VoidCallback onTap;
  final Widget? trailing;
  final Color? dot;
  const _Option(
      {required this.icon,
      required this.title,
      required this.subtitle,
      required this.selected,
      required this.onTap,
      this.trailing,
      this.dot});

  @override
  Widget build(BuildContext context) {
    final s = Theme.of(context).colorScheme;
    return Material(
      color: selected ? s.primaryContainer.withValues(alpha: 0.55) : s.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 8, 14),
          child: Row(children: [
            Stack(children: [
              Icon(icon, size: 28, color: selected ? s.primary : Colors.white70),
              if (dot != null)
                Positioned(
                    right: 0,
                    bottom: 0,
                    child: Container(
                        width: 9,
                        height: 9,
                        decoration: BoxDecoration(color: dot, shape: BoxShape.circle))),
            ]),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
                const SizedBox(height: 2),
                Text(subtitle, style: const TextStyle(fontSize: 12.5, color: Colors.white60)),
              ]),
            ),
            ?trailing,
            if (selected) Icon(Icons.check_rounded, color: s.primary),
          ]),
        ),
      ),
    );
  }
}
