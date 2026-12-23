import 'dart:async';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'l10n/locale_controller.dart';
import 'screens/role_selection_screen.dart';
import 'services/api_client.dart';
import 'theme/app_theme.dart';
import 'theme/theme_controller.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // Amsha server mapema (bila kusubiri jibu) ili orodha ya nyumba iwe tayari haraka.
  http.get(Uri.parse(apiBaseUrl)).ignore();
  await ThemeController.instance.load();
  await LocaleController.instance.load();
  runApp(const NyumbaMkononiApp());
}

class NyumbaMkononiApp extends StatelessWidget {
  const NyumbaMkononiApp({super.key});

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: ThemeController.instance,
      builder: (context, _) => MaterialApp(
        title: 'Nyumba Mkononi',
        debugShowCheckedModeBanner: false,
        theme: AppTheme.light,
        darkTheme: AppTheme.dark,
        themeMode: ThemeController.instance.mode,
        home: const RoleSelectionScreen(),
      ),
    );
  }
}
