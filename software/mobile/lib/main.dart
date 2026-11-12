// RCTree mobile: control the PCB Christmas tree from Android and iOS, over
// USB-C or through the desktop app on the same network.
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'core/controller.dart';
import 'core/geometry.dart';
import 'ui/home.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final g = Geometry.fromJson(await rootBundle.loadString('assets/leds.json'));
  final c = TreeController(g);
  await c.init();
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(
    statusBarColor: Colors.transparent,
    systemNavigationBarColor: Color(0xFF0B1219),
  ));
  runApp(RCTreeApp(c: c));
}

class RCTreeApp extends StatelessWidget {
  final TreeController c;
  const RCTreeApp({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    final scheme = ColorScheme.fromSeed(
      seedColor: const Color(0xFF22C55E),
      brightness: Brightness.dark,
    ).copyWith(
      surface: const Color(0xFF070B10),
      surfaceContainerLow: const Color(0xFF0D141C),
      surfaceContainer: const Color(0xFF0F1720),
      surfaceContainerHighest: const Color(0xFF17212C),
    );
    return MaterialApp(
      title: 'RCTree',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: scheme,
        scaffoldBackgroundColor: const Color(0xFF070B10),
        cardTheme: CardThemeData(
          color: const Color(0xFF0D141C),
          elevation: 0,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(22),
            side: const BorderSide(color: Color(0xFF18222E)),
          ),
        ),
        navigationBarTheme: const NavigationBarThemeData(
          backgroundColor: Color(0xFF0B1219),
          indicatorColor: Color(0xFF1F4D33),
        ),
        sliderTheme: const SliderThemeData(trackHeight: 5),
      ),
      home: HomePage(c: c),
    );
  }
}
