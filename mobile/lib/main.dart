import 'dart:async';
import 'dart:math';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import 'package:flutter_map/flutter_map.dart';

import 'api/api_client.dart';
import 'demo/geo.dart';
import 'demo/live_map_screen.dart';
import 'demo/nearby_help_screen.dart';
import 'demo/rollcall_watcher.dart';
import 'push/push_service.dart';

final appNavigatorKey = GlobalKey<NavigatorState>();

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const BinaKartiApp());
  // Bildirim kanalı + (yapılandırıldıysa) Firebase belirteci. Açılışı bekletmez.
  final push = PushService.instance;
  push.opened.listen(_openRollcallFromNotification);
  unawaited(push.start().then((_) {
    final d = push.launchData;
    push.launchData = null;
    if (d != null) _openRollcallFromNotification(d);
  }));
  // Binada yoklama başladı mı? (FCM olmadan da çalışır; uygulama açıkken.)
  final watcher = RollcallWatcher.instance;
  watcher.started.listen((_) => _openDisasterMode());
  watcher.start();
}

/// Yoklama bildirimine dokunulunca deprem modu (durum bildirme) ekranını açar.
/// Bildirim verisinde kişisel bilgi yoktur; yalnızca olay ve bina kimliği.
void _openRollcallFromNotification(Map<String, String> data) {
  if (data['type'] != 'rollcall_started') return;
  _openDisasterMode();
}

/// Afet moduna geç: deprem modu ekranı zaten açıksa ikincisini açma.
/// Uygulama yeni açılırken olay görülürse ekranlar henüz hazır olmayabilir: kısa aralıklarla
/// birkaç kez daha dener.
void _openDisasterMode([int attempt = 0]) {
  if (EarthquakeModeScreen.isOpen) return;
  final nav = appNavigatorKey.currentState;
  if (nav == null) {
    if (attempt < 20) {
      Future<void>.delayed(const Duration(milliseconds: 500),
          () => _openDisasterMode(attempt + 1));
    }
    return;
  }
  nav.push(MaterialPageRoute(builder: (_) => const EarthquakeModeScreen()));
}

/// Katılırken adı sorar (yoklamada ve hanede görünür; ekip özetine girmez).
Future<String?> askDisplayName(BuildContext context) {
  final c = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: const Text('Adın ne?'),
      content: Column(mainAxisSize: MainAxisSize.min, children: [
        TextField(
          controller: c,
          autofocus: true,
          maxLength: 30,
          textCapitalization: TextCapitalization.words,
          decoration: const InputDecoration(hintText: 'Örn. Ayşe'),
          onSubmitted: (v) => Navigator.pop(ctx, v.trim()),
        ),
        const Text(
            'Yalnızca hanen ve bina yöneticin görür. Kurtarma ekibi özetine ad gitmez.',
            style: TextStyle(fontSize: 12, color: AppColors.muted)),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Vazgeç')),
        FilledButton(
            onPressed: () => Navigator.pop(ctx, c.text.trim()),
            child: const Text('Katıl')),
      ],
    ),
  );
}

// RENK PALETİ
class AppColors {
  static const background = Color(0xFFF4F1EA);
  static const card = Color(0xFFEBE6DC);
  static const espresso = Color(0xFF3D281E);
  static const signal = Color(0xFFE85319);
  static const safe = Color(0xFF15803D);
  static const missing = Color(0xFFB42318);
  static const help = Color(0xFFC4271B);
  static const unknown = Color(0xFF687280);

  static const teal = signal;
  static const amber = signal;
  static const white = espresso;
  static const muted = Color(0xFF75695F);
}

class BinaKartiApp extends StatelessWidget {
  const BinaKartiApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      navigatorKey: appNavigatorKey,
      debugShowCheckedModeBanner: false,
      title: 'Bina Kartı',
      theme: ThemeData(
        brightness: Brightness.light,
        scaffoldBackgroundColor: AppColors.background,
        fontFamily: 'Inter',
        useMaterial3: true,
        colorScheme: const ColorScheme.light(
          primary: AppColors.signal,
          secondary: AppColors.espresso,
          surface: AppColors.card,
          onSurface: AppColors.espresso,
        ),
      ),
      home: const WelcomeScreen(),
    );
  }
}

// ANA GİRİŞ EKRANI
class WelcomeScreen extends StatefulWidget {
  const WelcomeScreen({super.key});

  @override
  State<WelcomeScreen> createState() => _WelcomeScreenState();
}

enum _ServerState { connecting, online, offline }

class _WelcomeScreenState extends State<WelcomeScreen> {
  final _codeController = TextEditingController();
  bool _invalidCode = false;
  bool _joining = false;
  String? _joinError; // sunucunun mesajı (ör. "Kod geçersiz ya da süresi dolmuş.")
  _ServerState _server = _ServerState.connecting;

  @override
  void initState() {
    super.initState();
    _connect();
  }

  // Açılışta sunucuda şifresiz cihaz kaydı (kişisel veri gönderilmez).
  // Sunucu yoksa uygulama örnek verilerle demo olarak çalışmaya devam eder.
  Future<void> _connect() async {
    setState(() => _server = _ServerState.connecting);
    try {
      await ApiClient.instance.ensureDevice();
      unawaited(PushService.instance.retryRegister());
      if (mounted) setState(() => _server = _ServerState.online);
    } catch (_) {
      if (mounted) setState(() => _server = _ServerState.offline);
    }
  }

  String get _bannerText => switch (_server) {
        _ServerState.connecting => 'Sunucuya bağlanılıyor…',
        _ServerState.online => 'Sunucuya bağlı · Daire kodu sunucuda doğrulanır',
        _ServerState.offline =>
          'Sunucuya ulaşılamadı · Örnek verilerle demo (yeniden dene)',
      };

  IconData get _bannerIcon => switch (_server) {
        _ServerState.connecting => Icons.sync_rounded,
        _ServerState.online => Icons.cloud_done_outlined,
        _ServerState.offline => Icons.cloud_off_outlined,
      };

  @override
  void dispose() {
    _codeController.dispose();
    super.dispose();
  }

  // Çevrimiçiyken kod sunucuda doğrulanır (POST /v1/join). Sunucuya
  // ulaşılamıyorsa kod DOĞRULANMADAN örnek verilerle demo akışına geçilir ve
  // bu kullanıcıya açıkça söylenir.
  Future<void> _joinApartment() async {
    final code = normalizeJoinCode(_codeController.text);
    if (code.length != 8) {
      setState(() => _invalidCode = true);
      return;
    }
    if (_server != _ServerState.online) {
      _continueOffline();
      return;
    }
    final name = await askDisplayName(context);
    if (name == null || !mounted) return;
    setState(() {
      _joining = true;
      _joinError = null;
    });
    try {
      final h = await ApiClient.instance
          .joinApartment(code, displayName: name.isEmpty ? null : name);
      if (!mounted) return;
      RollcallWatcher.instance.refreshHouseholds();
      unawaited(PushService.instance.retryRegister());
      _codeController.clear();
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('Kod doğrulandı: ${h.buildingName} · '
            'Daire ${h.apartmentNumber} (${h.floorText})'),
      ));
      Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => const PrivacyConsentScreen()),
      );
    } on ApiException catch (e) {
      if (mounted) setState(() => _joinError = e.message);
    } on ApiOffline {
      if (!mounted) return;
      setState(() => _server = _ServerState.offline);
      _continueOffline();
    } finally {
      if (mounted) setState(() => _joining = false);
    }
  }

  void _continueOffline() {
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
      content: Text('Sunucuya ulaşılamadı: kod doğrulanmadı. '
          'Örnek verilerle demo olarak devam ediliyor.'),
    ));
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const PrivacyConsentScreen()),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: ListView(
          padding: EdgeInsets.zero,
          children: [
            InkWell(
              onTap: _server == _ServerState.offline ? _connect : null,
              child: Container(
                width: double.infinity,
                padding:
                    const EdgeInsets.symmetric(horizontal: 16, vertical: 11),
                color: _server == _ServerState.online
                    ? const Color(0xFFE3F1E6)
                    : const Color(0xFFFFE9DE),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(_bannerIcon,
                        color: _server == _ServerState.online
                            ? AppColors.safe
                            : AppColors.signal,
                        size: 18),
                    const SizedBox(width: 8),
                    Flexible(
                      child: Text(
                        _bannerText,
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                            color: AppColors.espresso, fontSize: 12),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(22, 26, 22, 25),
              child: Column(
                children: [
                  Container(
                    width: 76,
                    height: 76,
                    decoration: BoxDecoration(
                      color: AppColors.signal.withValues(alpha: .1),
                      borderRadius: BorderRadius.circular(23),
                    ),
                    child: const Icon(Icons.apartment_rounded,
                        color: AppColors.signal, size: 43),
                  ),
                  const SizedBox(height: 11),
                  const Text('Bina Kartı',
                      style: TextStyle(
                          color: AppColors.espresso,
                          fontSize: 31,
                          fontWeight: FontWeight.w800,
                          letterSpacing: -.8)),
                  const SizedBox(height: 5),
                  const Text(
                    'Depremde komşun nereye bakacağını bilsin.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppColors.muted, fontSize: 14),
                  ),
                  const SizedBox(height: 24),
                  Container(
                    padding: const EdgeInsets.all(17),
                    decoration: BoxDecoration(
                      color: AppColors.card,
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: const Color(0xFFD8D0C3)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('Dairenin kodu',
                            style: TextStyle(
                                color: AppColors.espresso,
                                fontSize: 16,
                                fontWeight: FontWeight.bold)),
                        const SizedBox(height: 4),
                        const Text('Bina yöneticinden aldığın 8 karakter',
                            style: TextStyle(
                                color: AppColors.muted, fontSize: 12)),
                        const SizedBox(height: 14),
                        TextField(
                          controller: _codeController,
                          textCapitalization: TextCapitalization.characters,
                          maxLength: 8,
                          textAlign: TextAlign.center,
                          style: const TextStyle(
                              color: AppColors.espresso,
                              fontSize: 21,
                              letterSpacing: 4,
                              fontWeight: FontWeight.w600),
                          onChanged: (_) => setState(() {
                            _invalidCode = false;
                            _joinError = null;
                          }),
                          decoration: InputDecoration(
                            counterText: '',
                            hintText: 'AB12CD34',
                            hintStyle: const TextStyle(
                                color: AppColors.muted,
                                letterSpacing: 2,
                                fontSize: 17),
                            filled: true,
                            fillColor: AppColors.background,
                            border: OutlineInputBorder(
                                borderRadius: BorderRadius.circular(13),
                                borderSide:
                                    const BorderSide(color: Color(0xFFD8D0C3))),
                            enabledBorder: OutlineInputBorder(
                                borderRadius: BorderRadius.circular(13),
                                borderSide:
                                    const BorderSide(color: Color(0xFFD8D0C3))),
                          ),
                        ),
                        if (_invalidCode)
                          const Padding(
                            padding: EdgeInsets.only(top: 5),
                            child: Text('8 karakterli daire kodunu gir.',
                                style: TextStyle(
                                    color: AppColors.missing, fontSize: 12)),
                          ),
                        if (_joinError != null)
                          Padding(
                            padding: const EdgeInsets.only(top: 5),
                            child: Text(_joinError!,
                                style: const TextStyle(
                                    color: AppColors.missing, fontSize: 12)),
                          ),
                        const SizedBox(height: 10),
                        SizedBox(
                          width: double.infinity,
                          height: 52,
                          child: FilledButton.icon(
                            onPressed: !_joining &&
                                    normalizeJoinCode(_codeController.text)
                                            .length ==
                                        8
                                ? _joinApartment
                                : null,
                            icon: _joining
                                ? const SizedBox(
                                    width: 18,
                                    height: 18,
                                    child: CircularProgressIndicator(
                                        strokeWidth: 2, color: Colors.white))
                                : const Icon(Icons.arrow_forward_rounded),
                            label: Text(_joining
                                ? 'Kod kontrol ediliyor…'
                                : 'Daireme katıl'),
                            style: FilledButton.styleFrom(
                              backgroundColor: AppColors.espresso,
                              foregroundColor: Colors.white,
                              disabledBackgroundColor:
                                  AppColors.espresso.withValues(alpha: .42),
                              disabledForegroundColor: Colors.white70,
                              shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(12)),
                            ),
                          ),
                        ),
                        const SizedBox(height: 10),
                        const Center(
                          child: Text('Hesap, şifre ve SMS gerekmez.',
                              style: TextStyle(
                                  color: AppColors.muted, fontSize: 11)),
                        ),
                        const SizedBox(height: 4),
                        Center(
                          child: Text(
                              _server == _ServerState.online
                                  ? 'Kod sunucuda doğrulanır; yanlış kodla katılınamaz.'
                                  : 'Sunucu yokken kod doğrulanamaz; örnek verilerle demo.',
                              style: const TextStyle(
                                  color: AppColors.muted, fontSize: 9)),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 15),
                  InkWell(
                    borderRadius: BorderRadius.circular(15),
                    onTap: () => Navigator.push<void>(
                      context,
                      MaterialPageRoute(
                          builder: (_) => const NearbyHelpMapScreen()),
                    ),
                    child: Container(
                      padding: const EdgeInsets.all(15),
                      decoration: BoxDecoration(
                          color: AppColors.card,
                          borderRadius: BorderRadius.circular(15),
                          border: Border.all(color: const Color(0xFFD8D0C3))),
                      child: const Row(children: [
                        Icon(Icons.location_on_outlined,
                            color: AppColors.signal, size: 25),
                        SizedBox(width: 11),
                        Expanded(
                            child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                              Text('Yakınımdaki binalar',
                                  style: TextStyle(
                                      color: AppColors.espresso,
                                      fontWeight: FontWeight.bold,
                                      fontSize: 14)),
                              SizedBox(height: 3),
                              Text('Afette yakında yardım isteyenleri gör',
                                  style: TextStyle(
                                      color: AppColors.muted, fontSize: 11)),
                            ])),
                        Icon(Icons.arrow_forward_rounded,
                            color: AppColors.signal, size: 20),
                      ]),
                    ),
                  ),
                  const SizedBox(height: 21),
                  const Align(
                    alignment: Alignment.centerLeft,
                    child: Text('Nasıl çalışır?',
                        style: TextStyle(
                            color: AppColors.espresso,
                            fontSize: 16,
                            fontWeight: FontWeight.bold)),
                  ),
                  const SizedBox(height: 10),
                  const Row(children: [
                    Expanded(
                        child: _IntroStep(
                            icon: Icons.key_rounded, text: 'Kodla\nbağlan')),
                    SizedBox(width: 8),
                    Expanded(
                        child: _IntroStep(
                            icon: Icons.bedroom_parent_outlined,
                            text: 'Oda ve\nyönü işaretle')),
                    SizedBox(width: 8),
                    Expanded(
                        child: _IntroStep(
                            icon: Icons.people_outline_rounded,
                            text: 'Depremde\nkomşun bilsin')),
                  ]),
                  const SizedBox(height: 18),
                  TextButton.icon(
                    onPressed: () => Navigator.push<void>(
                      context,
                      MaterialPageRoute(
                          builder: (_) => const ManagerAccessScreen()),
                    ),
                    icon: const Icon(Icons.apartment_outlined, size: 18),
                    label: const Text('Bina yöneticisiyim'),
                    style: TextButton.styleFrom(
                        foregroundColor: AppColors.espresso),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _IntroStep extends StatelessWidget {
  final IconData icon;
  final String text;

  const _IntroStep({required this.icon, required this.text});

  @override
  Widget build(BuildContext context) => Container(
        height: 96,
        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 11),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(13),
          border: Border.all(color: const Color(0xFFD8D0C3)),
        ),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Icon(icon, color: AppColors.signal, size: 23),
          const SizedBox(height: 6),
          Text(text,
              textAlign: TextAlign.center,
              style: const TextStyle(
                  color: AppColors.espresso, fontSize: 10, height: 1.25)),
        ]),
      );
}

class PrivacyConsentScreen extends StatelessWidget {
  const PrivacyConsentScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
            onPressed: () => Navigator.pop(context),
            icon: const Icon(Icons.arrow_back_rounded)),
        title: const Text('0. İlk kayıt ve aydınlatma',
            style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(22, 12, 22, 24),
          children: [
            const Text('Verilerin nasıl korunur?',
                style: TextStyle(
                    color: AppColors.espresso,
                    fontSize: 29,
                    fontWeight: FontWeight.w800,
                    height: 1.15)),
            const SizedBox(height: 9),
            const Text(
                'Kişisel verilerinin gizliliği ve güvenliği önceliğimizdir.',
                style: TextStyle(
                    color: AppColors.muted, fontSize: 15, height: 1.5)),
            const SizedBox(height: 19),
            const _PrivacyInfoCard(
                icon: Icons.assignment_outlined,
                title: 'Ne tutulur?',
                lines: ['Daire, oda ve yaş grubu.', 'İsim · isteğe bağlı']),
            const SizedBox(height: 11),
            const _PrivacyInfoCard(
                icon: Icons.people_alt_outlined,
                title: 'Kim görür?',
                lines: [
                  'Afette komşular isim görmez.',
                  'Yönetici oda bilgisini görmez.'
                ]),
            const SizedBox(height: 11),
            const _PrivacyInfoCard(
                icon: Icons.shield_outlined,
                title: 'Satış ve reklam yoktur.',
                lines: [
                  'Veriler üçüncü taraflarla paylaşılmaz.',
                  'Kayıt tek dokunuşla silinebilir.'
                ]),
            const SizedBox(height: 22),
            SizedBox(
              height: 54,
              child: FilledButton(
                onPressed: () => Navigator.pushAndRemoveUntil<void>(
                  context,
                  MaterialPageRoute(builder: (_) => const ResidentHomeScreen()),
                  (route) => route.isFirst,
                ),
                style: FilledButton.styleFrom(
                    backgroundColor: AppColors.espresso,
                    foregroundColor: Colors.white),
                child: const Text('Anladım ve devam et',
                    style: TextStyle(fontWeight: FontWeight.bold)),
              ),
            ),
            const SizedBox(height: 11),
            const Text(
                'Devam ederek Aydınlatma Metni ve Gizlilik Politikası’nı kabul etmiş olursun.',
                textAlign: TextAlign.center,
                style: TextStyle(
                    color: AppColors.muted, fontSize: 11, height: 1.45)),
          ],
        ),
      ),
    );
  }
}

class _PrivacyInfoCard extends StatelessWidget {
  final IconData icon;
  final String title;
  final List<String> lines;

  const _PrivacyInfoCard(
      {required this.icon, required this.title, required this.lines});

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
            color: AppColors.card,
            borderRadius: BorderRadius.circular(15),
            border: Border.all(color: const Color(0xFFD8D0C3))),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(icon, color: AppColors.signal, size: 21),
            const SizedBox(width: 9),
            Text(title,
                style: const TextStyle(
                    color: AppColors.espresso,
                    fontSize: 15,
                    fontWeight: FontWeight.bold)),
          ]),
          const SizedBox(height: 8),
          ...lines.map((line) => Padding(
                padding: const EdgeInsets.only(top: 5),
                child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('•  ',
                          style: TextStyle(color: AppColors.espresso)),
                      Expanded(
                          child: Text(line,
                              style: const TextStyle(
                                  color: AppColors.espresso,
                                  fontSize: 13,
                                  height: 1.35))),
                    ]),
              )),
        ]),
      );
}

class ManagerAccessScreen extends StatefulWidget {
  const ManagerAccessScreen({super.key});

  @override
  State<ManagerAccessScreen> createState() => _ManagerAccessScreenState();
}

class _ManagerAccessScreenState extends State<ManagerAccessScreen> {
  // Google / Apple girişi sunucuda henüz yok (bkz. docs/auth.md, "Entegrasyon
  // sınırı"). Gerçek giriş: e-posta + şifre (ManagerLoginScreen).
  void _notConnected(String method) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
          content: Text(
              '$method ile giriş henüz bağlı değil. E-posta ve şifreyle devam edin.')),
    );
  }

  void _openEmailLogin() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const ManagerLoginScreen()),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: false,
        leadingWidth: 0,
        title: TextButton.icon(
          onPressed: () => Navigator.pop(context),
          icon: const Icon(Icons.chevron_left_rounded, size: 18),
          label: const Text('Sakin girişine dön'),
          style: TextButton.styleFrom(foregroundColor: AppColors.espresso),
        ),
        titleSpacing: 0,
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 10, 20, 26),
          children: [
            const Center(
              child: Text('▣  BİNA YÖNETİCİSİ',
                  style: TextStyle(
                      color: AppColors.signal,
                      fontSize: 12,
                      fontWeight: FontWeight.bold,
                      letterSpacing: 1)),
            ),
            const SizedBox(height: 12),
            const Text('Binanı ekle,\nkomşularını davet et',
                textAlign: TextAlign.center,
                style: TextStyle(
                    color: AppColors.espresso,
                    fontSize: 28,
                    fontWeight: FontWeight.w800,
                    height: 1.15)),
            const SizedBox(height: 8),
            const Text(
                'Binanın kaydını yönetmek için ücretsiz bir hesapla ilerle.',
                textAlign: TextAlign.center,
                style: TextStyle(
                    color: AppColors.muted, fontSize: 14, height: 1.45)),
            const SizedBox(height: 21),
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: AppColors.card,
                borderRadius: BorderRadius.circular(17),
                border: Border.all(color: const Color(0xFFD8D0C3)),
              ),
              child: Column(children: [
                  OutlinedButton.icon(
                    onPressed: () => _notConnected('Google'),
                    icon: const Icon(Icons.g_mobiledata_rounded, size: 27),
                    label: const Text('Google hesabıyla devam et'),
                    style: _socialStyle(),
                  ),
                  const SizedBox(height: 10),
                  OutlinedButton.icon(
                    onPressed: () => _notConnected('Apple'),
                    icon: const Icon(Icons.apple_rounded, size: 21),
                    label: const Text('Apple hesabıyla devam et'),
                    style: _socialStyle(),
                  ),
                  const SizedBox(height: 17),
                  const Row(children: [
                    Expanded(child: Divider(color: Color(0xFFD3CABB))),
                    Padding(
                        padding: EdgeInsets.symmetric(horizontal: 10),
                        child: Text('ya da e-postayla',
                            style: TextStyle(
                                color: AppColors.muted, fontSize: 12))),
                    Expanded(child: Divider(color: Color(0xFFD3CABB))),
                  ]),
                  const SizedBox(height: 16),
                  SizedBox(
                    width: double.infinity,
                    height: 50,
                    child: FilledButton.icon(
                      onPressed: _openEmailLogin,
                      icon: const Icon(Icons.mail_outline_rounded),
                      label: const Text('E-posta ve şifreyle devam et'),
                      style: FilledButton.styleFrom(
                          backgroundColor: AppColors.espresso,
                          foregroundColor: Colors.white),
                    ),
                  ),
                  const SizedBox(height: 9),
                  const Align(
                      alignment: Alignment.centerLeft,
                      child: Text(
                          'Hesabın yoksa aynı ekrandan oluşturabilirsin.',
                          style:
                              TextStyle(color: AppColors.muted, fontSize: 11))),
                ]),
            ),
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(15),
              decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(15),
                  border: Border.all(color: const Color(0xFFD8D0C3))),
              child: const Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Gizlilik ve yetki',
                        style: TextStyle(
                            color: AppColors.espresso,
                            fontWeight: FontWeight.bold)),
                    SizedBox(height: 5),
                    Text(
                        'Hangi dairenin katıldığını görürsün. Kimin hangi odada uyuduğunu göremezsin.',
                        style: TextStyle(
                            color: AppColors.muted, fontSize: 12, height: 1.4)),
                    SizedBox(height: 12),
                    Row(children: [
                      Expanded(child: _ManagerBenefit('Krokini kur', '~10 dk')),
                      Expanded(
                          child:
                              _ManagerBenefit('Kodları dağıt', 'her daireye')),
                      Expanded(
                          child:
                              _ManagerBenefit('Bina kontrolü', 'tek dokunuş')),
                    ]),
                  ]),
            ),
            const SizedBox(height: 12),
            const Center(
                child: Text('Google ve Apple ile giriş henüz bağlı değil',
                    style: TextStyle(color: AppColors.muted, fontSize: 10))),
          ],
        ),
      ),
    );
  }

  ButtonStyle _socialStyle() => OutlinedButton.styleFrom(
        foregroundColor: AppColors.espresso,
        minimumSize: const Size(double.infinity, 49),
        side: const BorderSide(color: AppColors.espresso),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      );
}

class _ManagerBenefit extends StatelessWidget {
  final String title;
  final String note;
  const _ManagerBenefit(this.title, this.note);

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(right: 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title,
              style: const TextStyle(
                  color: AppColors.espresso,
                  fontSize: 10,
                  fontWeight: FontWeight.bold)),
          const SizedBox(height: 2),
          Text(note,
              style: const TextStyle(color: AppColors.muted, fontSize: 9)),
        ]),
      );
}

class BuildingLocationScreen extends StatefulWidget {
  const BuildingLocationScreen({super.key});

  @override
  State<BuildingLocationScreen> createState() => _BuildingLocationScreenState();
}

class _BuildingLocationScreenState extends State<BuildingLocationScreen> {
  final _neighborhood = TextEditingController(text: 'Esentepe');
  final _district = TextEditingController(text: 'Serdivan');
  final _street = TextEditingController(text: 'Gül Sk.');
  final _door = TextEditingController(text: '12');
  final _province = TextEditingController(text: 'Sakarya');
  GeoFix? _fix; // binanın konumu (telefonun GPS'i)
  String? _fixError;
  bool _locating = false;

  @override
  void initState() {
    super.initState();
    _locate();
  }

  // Yönetici binanın önündeyken telefonun konumu binanın konumu olarak kaydedilir.
  // Harita ve ısı haritası bu noktayı kullanır.
  Future<void> _locate() async {
    setState(() {
      _locating = true;
      _fixError = null;
    });
    try {
      final f = await currentFix();
      if (mounted) setState(() => _fix = f);
    } on GeoError catch (e) {
      if (mounted) setState(() => _fixError = e.message);
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  @override
  void dispose() {
    _province.dispose();
    _neighborhood.dispose();
    _district.dispose();
    _street.dispose();
    _door.dispose();
    super.dispose();
  }

  void _next() {
    if ([_province, _neighborhood, _district, _street, _door]
        .any((controller) => controller.text.trim().length < 2 && controller != _door) ||
        _door.text.trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Adres alanlarını tamamla.')));
      return;
    }
    final buildingName = '${_neighborhood.text.trim()} Apartmanı';
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => BuildingSketchScreen(
          buildingName: buildingName,
          address:
              '${_neighborhood.text.trim()} Mh., ${_district.text.trim()} · ${_street.text.trim()} No ${_door.text.trim()}',
          draft: BuildingDraft(
            name: buildingName,
            province: _province.text.trim(),
            district: _district.text.trim(),
            neighborhood: _neighborhood.text.trim(),
            street: _street.text.trim(),
            doorNo: _door.text.trim(),
            latitude: _fix?.latitude,
            longitude: _fix?.longitude,
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
            onPressed: () => Navigator.pop(context),
            icon: const Icon(Icons.arrow_back_rounded)),
        title: const _SetupProgress(active: 0),
        titleSpacing: 0,
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 25),
          children: [
            const Text('Bina nerede?',
                style: TextStyle(
                    color: AppColors.espresso,
                    fontSize: 27,
                    fontWeight: FontWeight.w800)),
            const SizedBox(height: 14),
            ClipRRect(
              borderRadius: BorderRadius.circular(16),
              child: Container(
                height: 190,
                decoration: const BoxDecoration(color: Color(0xFFE8E1D4)),
                child: Stack(children: [
                  Positioned.fill(
                      child: _fix == null
                          ? CustomPaint(painter: _MapSketchPainter())
                          : FlutterMap(
                              key: ValueKey(_fix),
                              options: MapOptions(
                                  initialCenter: _fix!.latLng,
                                  initialZoom: 17,
                                  interactionOptions: const InteractionOptions(
                                      flags: InteractiveFlag.none)),
                              children: [...osmLayers(), osmAttribution()],
                            )),
                  Align(
                      child: Icon(Icons.location_on_rounded,
                          color: AppColors.signal,
                          size: 43,
                          shadows: [
                        Shadow(
                            color: AppColors.espresso.withValues(alpha: .22),
                            blurRadius: 5,
                            offset: const Offset(0, 3))
                      ])),
                  Positioned(
                    bottom: 12,
                    left: 0,
                    right: 0,
                    child: Center(
                      child: OutlinedButton.icon(
                        onPressed: _locating ? null : _locate,
                        icon: Icon(_fix != null
                            ? Icons.my_location_rounded
                            : Icons.location_searching_rounded),
                        label: Text(_locating
                            ? 'Konum alınıyor…'
                            : _fix != null
                                ? 'Binanın konumu alındı · yenile'
                                : (_fixError ?? 'Konumumu kullan')),
                        style: OutlinedButton.styleFrom(
                            backgroundColor: AppColors.background,
                            foregroundColor: AppColors.espresso,
                            side: const BorderSide(color: Color(0xFFD8D0C3))),
                      ),
                    ),
                  ),
                ]),
              ),
            ),
            const SizedBox(height: 14),
            Row(children: [
              Expanded(child: _addressField('İl', _province)),
              const SizedBox(width: 11),
              Expanded(child: _addressField('İlçe', _district)),
            ]),
            const SizedBox(height: 12),
            _addressField('Mahalle', _neighborhood),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(child: _addressField('Sokak', _street)),
              const SizedBox(width: 11),
              Expanded(
                  child: _addressField('Kapı no', _door,
                      keyboardType: TextInputType.number)),
            ]),
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(15),
              decoration: BoxDecoration(
                  color: const Color(0xFFF1E9DA),
                  borderRadius: BorderRadius.circular(15)),
              child: const Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.warning_amber_rounded,
                        color: AppColors.signal, size: 22),
                    SizedBox(width: 10),
                    Expanded(
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          Text('Bu adreste doğrulanmamış bir bina var',
                              style: TextStyle(
                                  color: AppColors.espresso,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 13)),
                          SizedBox(height: 5),
                          Text(
                              'Bina, yeterli sayıda daire katıldığında doğrulanır. Sen de bina kaydını başlatabilirsin.',
                              style: TextStyle(
                                  color: AppColors.muted,
                                  fontSize: 11,
                                  height: 1.4)),
                        ])),
                  ]),
            ),
            const SizedBox(height: 17),
            SizedBox(
              height: 53,
              child: FilledButton.icon(
                onPressed: _next,
                icon: const Icon(Icons.arrow_forward_rounded),
                label: const Text('Binanın krokisine geç'),
                style: FilledButton.styleFrom(
                    backgroundColor: AppColors.espresso,
                    foregroundColor: Colors.white),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _addressField(String label, TextEditingController controller,
      {TextInputType keyboardType = TextInputType.text}) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(label,
          style: const TextStyle(
              color: AppColors.espresso, fontWeight: FontWeight.w600)),
      const SizedBox(height: 6),
      TextField(
        controller: controller,
        keyboardType: keyboardType,
        decoration: const InputDecoration(
            filled: true,
            fillColor: Colors.white,
            contentPadding: EdgeInsets.symmetric(horizontal: 12, vertical: 13)),
      ),
    ]);
  }
}

class _MapSketchPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final road = Paint()
      ..color = const Color(0xFFF8F5EE)
      ..strokeWidth = 13
      ..strokeCap = StrokeCap.square;
    canvas.drawLine(Offset(-20, size.height * .23),
        Offset(size.width + 20, size.height * .55), road);
    canvas.drawLine(Offset(size.width * .28, -20),
        Offset(size.width * .56, size.height + 20), road);
    canvas.drawLine(Offset(size.width * .87, -10),
        Offset(size.width * .68, size.height + 10), road);
    final block = Paint()..color = const Color(0xFFD8CFBF);
    for (final rect in [
      Rect.fromLTWH(17, 24, 47, 36),
      Rect.fromLTWH(size.width * .69, 24, 51, 38),
      Rect.fromLTWH(size.width * .68, size.height * .55, 58, 47),
      Rect.fromLTWH(17, size.height * .63, 48, 38),
    ]) {
      canvas.drawRRect(
          RRect.fromRectAndRadius(rect, const Radius.circular(5)), block);
    }
  }

  @override
  bool shouldRepaint(covariant _MapSketchPainter oldDelegate) => false;
}

class _SetupProgress extends StatelessWidget {
  final int active;
  const _SetupProgress({required this.active});

  @override
  Widget build(BuildContext context) {
    const labels = ['Konum', 'Kroki', 'Kodlar'];
    return Row(
        mainAxisSize: MainAxisSize.min,
        children: List.generate(labels.length, (index) {
          final selected = index == active;
          final done = index < active;
          return Row(mainAxisSize: MainAxisSize.min, children: [
            if (index > 0)
              Container(
                  width: 17,
                  height: 1,
                  color: index <= active
                      ? AppColors.signal
                      : const Color(0xFFD8D0C3)),
            if (done)
              const Icon(Icons.check_circle,
                  color: AppColors.espresso, size: 18)
            else
              Container(
                width: 20,
                height: 20,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: selected ? AppColors.signal : Colors.transparent,
                    border: selected
                        ? null
                        : Border.all(color: const Color(0xFFBDB4A6))),
                child: Text('${index + 1}',
                    style: TextStyle(
                        color: selected ? Colors.white : AppColors.muted,
                        fontSize: 10,
                        fontWeight: FontWeight.bold)),
              ),
            const SizedBox(width: 5),
            Text(labels[index],
                style: TextStyle(
                    color: selected ? AppColors.espresso : AppColors.muted,
                    fontSize: 11,
                    fontWeight:
                        selected ? FontWeight.bold : FontWeight.normal)),
            if (index < labels.length - 1) const SizedBox(width: 7),
          ]);
        }));
  }
}

/// Yöneticinin girdiği bina bilgisi; sunucuda bina oluşturmak için (POST /v1/buildings).
class BuildingDraft {
  const BuildingDraft({
    required this.name,
    required this.province,
    required this.district,
    required this.neighborhood,
    required this.street,
    required this.doorNo,
    this.latitude,
    this.longitude,
  });
  final String name, province, district, neighborhood, street, doorNo;
  final double? latitude, longitude;

  Map<String, dynamic> toJson(List<ApartmentUnit> units) {
    final byFloor = <int, List<ApartmentUnit>>{};
    for (final u in units) {
      byFloor.putIfAbsent(u.floor, () => []).add(u);
    }
    final floors = byFloor.keys.toList()..sort();
    return {
      'name': name,
      'province': province,
      'district': district,
      'neighborhood': neighborhood,
      'street': street,
      'door_no': doorNo,
      if (latitude != null) 'latitude': latitude,
      if (longitude != null) 'longitude': longitude,
      'floors': [
        for (final f in floors)
          {
            'floor_number': f,
            'apartment_count': byFloor[f]!.length,
            'apartment_numbers': [for (final u in byFloor[f]!) '${u.number}'],
          }
      ],
    };
  }
}

class BuildingFloorPlan {
  final int floorCount;
  final List<int> unitsByFloor;
  const BuildingFloorPlan(this.floorCount, this.unitsByFloor);
}

class BuildingFloorConfigScreen extends StatefulWidget {
  final int floorCount;
  final List<int> unitsByFloor;
  const BuildingFloorConfigScreen({
    super.key,
    required this.floorCount,
    required this.unitsByFloor,
  });

  @override
  State<BuildingFloorConfigScreen> createState() =>
      _BuildingFloorConfigScreenState();
}

class _BuildingFloorConfigScreenState extends State<BuildingFloorConfigScreen> {
  late int _floorCount;
  late List<int> _unitsByFloor;

  @override
  void initState() {
    super.initState();
    _floorCount = widget.floorCount;
    _unitsByFloor = List<int>.from(widget.unitsByFloor);
  }

  void _setFloorCount(int count) {
    setState(() {
      _floorCount = count;
      if (_unitsByFloor.length < count) {
        _unitsByFloor.addAll(List<int>.filled(count - _unitsByFloor.length, 2));
      } else if (_unitsByFloor.length > count) {
        _unitsByFloor = _unitsByFloor.take(count).toList();
      }
    });
  }

  void _setApartmentCount(int floorIndex, int count) {
    setState(() => _unitsByFloor[floorIndex] = count);
  }

  @override
  Widget build(BuildContext context) {
    final totalApartments = _unitsByFloor
        .take(_floorCount)
        .fold<int>(0, (sum, count) => sum + count);
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        leading: IconButton(
            onPressed: () => Navigator.pop(context),
            icon: const Icon(Icons.arrow_back_rounded)),
        title: const Text('Kat ve daire dağılımı',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
      ),
      body: SafeArea(
        child: Column(children: [
          Expanded(
              child: ListView(
                  padding: const EdgeInsets.fromLTRB(18, 12, 18, 16),
                  children: [
                const Text('Binandaki katları düzenle',
                    style: TextStyle(
                        color: AppColors.espresso,
                        fontSize: 24,
                        fontWeight: FontWeight.w800)),
                const SizedBox(height: 6),
                const Text(
                    'Her katın daire sayısını ayrı belirleyebilirsin. Daire sayısı katlar arasında farklı olabilir.',
                    style: TextStyle(
                        color: AppColors.muted, fontSize: 13, height: 1.4)),
                const SizedBox(height: 16),
                Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                        color: AppColors.card,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: const Color(0xFFD8D0C3))),
                    child: Row(children: [
                      const Expanded(
                          child: Text('Kat sayısı',
                              style: TextStyle(fontWeight: FontWeight.bold))),
                      IconButton(
                          onPressed: _floorCount > 1
                              ? () => _setFloorCount(_floorCount - 1)
                              : null,
                          icon:
                              const Icon(Icons.remove_circle_outline_rounded)),
                      Text('$_floorCount',
                          style: const TextStyle(
                              fontSize: 18, fontWeight: FontWeight.bold)),
                      IconButton(
                          onPressed: _floorCount < 40
                              ? () => _setFloorCount(_floorCount + 1)
                              : null,
                          icon: const Icon(Icons.add_circle_outline_rounded))
                    ])),
                const SizedBox(height: 12),
                for (var index = _floorCount - 1; index >= 0; index--)
                  Container(
                      margin: const EdgeInsets.only(bottom: 8),
                      padding: const EdgeInsets.symmetric(
                          horizontal: 14, vertical: 8),
                      decoration: BoxDecoration(
                          color: AppColors.card,
                          borderRadius: BorderRadius.circular(13),
                          border: Border.all(color: const Color(0xFFD8D0C3))),
                      child: Row(children: [
                        Expanded(
                            child: Text('${index + 1}. kat',
                                style: const TextStyle(
                                    color: AppColors.espresso,
                                    fontWeight: FontWeight.w700))),
                        IconButton(
                            onPressed: _unitsByFloor[index] > 1
                                ? () => _setApartmentCount(
                                    index, _unitsByFloor[index] - 1)
                                : null,
                            icon: const Icon(
                                Icons.remove_circle_outline_rounded)),
                        Text('${_unitsByFloor[index]} daire',
                            style: const TextStyle(
                                color: AppColors.espresso,
                                fontWeight: FontWeight.bold,
                                fontSize: 13)),
                        IconButton(
                            onPressed: _unitsByFloor[index] < 20
                                ? () => _setApartmentCount(
                                    index, _unitsByFloor[index] + 1)
                                : null,
                            icon: const Icon(Icons.add_circle_outline_rounded))
                      ])),
                const SizedBox(height: 4),
                Container(
                    padding: const EdgeInsets.all(13),
                    decoration: BoxDecoration(
                        color: const Color(0xFFFFE9DE),
                        borderRadius: BorderRadius.circular(12)),
                    child: Text(
                        'Toplam $totalApartments daire · Kat numaraları ve kodlar bu dağılıma göre hazırlanacak.',
                        style: const TextStyle(
                            color: AppColors.espresso,
                            fontSize: 12,
                            fontWeight: FontWeight.w600))),
              ])),
          Padding(
              padding: const EdgeInsets.fromLTRB(18, 6, 18, 12),
              child: SizedBox(
                  width: double.infinity,
                  height: 52,
                  child: FilledButton(
                      onPressed: () => Navigator.pop(
                          context,
                          BuildingFloorPlan(
                              _floorCount, List<int>.from(_unitsByFloor))),
                      child: const Text('Dağılımı kaydet')))),
        ]),
      ),
    );
  }
}

class BuildingSketchScreen extends StatefulWidget {
  final String buildingName;
  final String address;
  final BuildingDraft? draft; // sunucuda oluşturmak için adres + konum
  const BuildingSketchScreen(
      {super.key, required this.buildingName, required this.address, this.draft});

  @override
  State<BuildingSketchScreen> createState() => _BuildingSketchScreenState();
}

class _BuildingSketchScreenState extends State<BuildingSketchScreen> {
  final _random = Random.secure();
  late List<ApartmentUnit> _apartments;
  int _floorCount = 6;
  List<int> _unitsByFloor = List<int>.filled(6, 2);
  int _selectedFloor = 3;
  int _selectedApartmentNumber = 5;

  @override
  void initState() {
    super.initState();
    _buildUnits();
  }

  void _buildUnits() {
    const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    _apartments = [];
    if (_unitsByFloor.length != _floorCount) {
      _unitsByFloor = List<int>.generate(_floorCount, (_) => 2);
    }
    var nextNumber = 1;
    for (var floor = 1; floor <= _floorCount; floor++) {
      for (var n = 1; n <= _unitsByFloor[floor - 1]; n++) {
        _apartments.add(ApartmentUnit(
            floor: floor,
            number: nextNumber++,
            code: List.generate(
                8, (_) => alphabet[_random.nextInt(alphabet.length)]).join(),
            orientation: n == 1 ? 'Arka / bahçe' : 'Sokak'));
      }
    }
    final selectedOnFloor = _apartments.where((a) => a.floor == _selectedFloor);
    _selectedApartmentNumber = selectedOnFloor.first.number;
  }

  ApartmentUnit get _selected => _apartments
      .firstWhere((apartment) => apartment.number == _selectedApartmentNumber);

  bool _saving = false;

  // Bina sunucuda oluşturulur, kodlar sunucuda üretilir (yanlış kodla katılınamaz).
  // Sunucuya ulaşılamazsa ya da yönetici girişi yoksa kodlar yalnızca bu telefonda
  // üretilir ve bunun demo olduğu açıkça söylenir.
  Future<void> _saveAndIssueCodes() async {
    final draft = widget.draft;
    String? buildingId;
    final aptIds = <String, String>{};
    if (draft != null) {
      setState(() => _saving = true);
      try {
        final api = ApiClient.instance;
        final b = await api.createBuilding(draft.toJson(_apartments));
        buildingId = b['id'] as String;
        for (final f in b['floors'] as List) {
          for (final a in (f as Map<String, dynamic>)['apartments'] as List) {
            final m = a as Map<String, dynamic>;
            aptIds[m['apartment_number'] as String] = m['id'] as String;
          }
        }
        final codes = await api.issueJoinCodes(buildingId);
        for (final c in codes) {
          final u = _apartments.where((u) => '${u.number}' == c['apartment_number']);
          if (u.isNotEmpty) u.first.code = c['code'] as String;
        }
      } on ApiOffline {
        buildingId = null;
      } on ApiException catch (e) {
        if (mounted) {
          setState(() => _saving = false);
          ScaffoldMessenger.of(context)
              .showSnackBar(SnackBar(content: Text('Kaydedilemedi: ${e.message}')));
        }
        return;
      } finally {
        if (mounted) setState(() => _saving = false);
      }
    }
    if (!mounted) return;
    if (buildingId == null) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Sunucuya ulaşılamadı: kodlar yalnızca bu telefonda üretildi '
              '(demo). Bu kodlarla katılınamaz.')));
    }
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => ManagerCodeScreen(
            buildingName: widget.buildingName,
            address: widget.address,
            apartments: _apartments,
            buildingId: buildingId,
            apartmentIds: aptIds),
      ),
    );
  }

  Future<void> _configureBuilding() async {
    final result = await Navigator.push<BuildingFloorPlan>(
      context,
      MaterialPageRoute(
        builder: (_) => BuildingFloorConfigScreen(
          floorCount: _floorCount,
          unitsByFloor: List<int>.from(_unitsByFloor),
        ),
      ),
    );
    if (result == null || !mounted) return;
    setState(() {
      _floorCount = result.floorCount;
      _unitsByFloor = result.unitsByFloor;
      _selectedFloor = _floorCount;
      _buildUnits();
    });
  }

  @override
  Widget build(BuildContext context) {
    final selected = _selected;
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
            onPressed: () => Navigator.pop(context),
            icon: const Icon(Icons.arrow_back_rounded)),
        title: const _SetupProgress(active: 1),
        titleSpacing: 0,
      ),
      body: SafeArea(
        child: Column(children: [
          Expanded(
            child: ListView(
              padding: const EdgeInsets.fromLTRB(18, 7, 18, 12),
              children: [
                Row(children: [
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
                    decoration: BoxDecoration(
                        color: const Color(0xFFFFE9DE),
                        borderRadius: BorderRadius.circular(7)),
                    child: const Text('YÖNETİCİ KURULUMU',
                        style: TextStyle(
                            color: AppColors.signal,
                            fontSize: 10,
                            fontWeight: FontWeight.bold,
                            letterSpacing: .5)),
                  ),
                ]),
                const SizedBox(height: 7),
                const Text('Binanın krokisi',
                    style: TextStyle(
                        color: AppColors.espresso,
                        fontSize: 26,
                        fontWeight: FontWeight.w800)),
                const SizedBox(height: 11),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                      color: AppColors.card,
                      borderRadius: BorderRadius.circular(13)),
                  child: Row(children: [
                    const Icon(Icons.location_on_rounded,
                        color: AppColors.signal),
                    const SizedBox(width: 8),
                    Expanded(
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          Text(widget.address,
                              style: const TextStyle(
                                  color: AppColors.espresso,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 12)),
                          const SizedBox(height: 3),
                          const Text('Bina adres özeti',
                              style: TextStyle(
                                  color: AppColors.muted, fontSize: 10)),
                        ])),
                  ]),
                ),
                const SizedBox(height: 15),
                Row(children: [
                  Expanded(
                      child: Text(
                          '$_floorCount kat · ${_apartments.length} daire toplam',
                          style: const TextStyle(
                              color: AppColors.espresso,
                              fontWeight: FontWeight.bold,
                              fontSize: 14))),
                  TextButton.icon(
                      onPressed: _configureBuilding,
                      icon: const Icon(Icons.edit_outlined, size: 15),
                      label: const Text('Düzenle')),
                ]),
                Container(
                  padding: const EdgeInsets.fromLTRB(10, 13, 10, 12),
                  decoration: BoxDecoration(
                      color: AppColors.card,
                      borderRadius: BorderRadius.circular(15),
                      border: Border.all(color: const Color(0xFFD8D0C3))),
                  child: Column(children: [
                    for (var floor = _floorCount; floor >= 1; floor--)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 5),
                        child: Row(children: [
                          SizedBox(
                              width: 24,
                              child: Text('$floor',
                                  style: const TextStyle(
                                      color: AppColors.muted, fontSize: 11))),
                          ..._apartments
                              .where((unit) => unit.floor == floor)
                              .map((unit) {
                            final isSelected =
                                unit.number == _selectedApartmentNumber;
                            return Expanded(
                              child: Padding(
                                padding:
                                    const EdgeInsets.symmetric(horizontal: 3),
                                child: InkWell(
                                  onTap: () => setState(() {
                                    _selectedFloor = floor;
                                    _selectedApartmentNumber = unit.number;
                                  }),
                                  child: Container(
                                    height: 34,
                                    alignment: Alignment.center,
                                    decoration: BoxDecoration(
                                        color: isSelected
                                            ? AppColors.espresso
                                            : AppColors.background,
                                        border: Border.all(
                                            color: isSelected
                                                ? AppColors.signal
                                                : AppColors.espresso),
                                        borderRadius: BorderRadius.circular(7)),
                                    child: Text(
                                        isSelected
                                            ? '${unit.number} · seçili'
                                            : '${unit.number}',
                                        style: TextStyle(
                                            color: isSelected
                                                ? Colors.white
                                                : AppColors.espresso,
                                            fontSize: 10,
                                            fontWeight: FontWeight.w600)),
                                  ),
                                ),
                              ),
                            );
                          }),
                        ]),
                      ),
                    const Divider(color: AppColors.espresso, height: 10),
                    const Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Text('↑ arka / bahçe',
                              style: TextStyle(
                                  color: AppColors.muted, fontSize: 10)),
                          Text('sokak ↓',
                              style: TextStyle(
                                  color: AppColors.muted, fontSize: 10)),
                        ]),
                    const SizedBox(height: 5),
                    Container(
                      height: 24,
                      color: const Color(0xFF9E9A91),
                      alignment: Alignment.center,
                      child: const Text('SOKAK',
                          style: TextStyle(
                              color: Colors.white,
                              fontSize: 10,
                              fontWeight: FontWeight.bold,
                              letterSpacing: 1.5)),
                    ),
                  ]),
                ),
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.all(13),
                  decoration: BoxDecoration(
                      color: AppColors.card,
                      borderRadius: BorderRadius.circular(14)),
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('$_selectedFloor. kat · ${selected.number}. daire',
                            style: const TextStyle(
                                color: AppColors.espresso,
                                fontWeight: FontWeight.bold)),
                        const SizedBox(height: 10),
                        Wrap(spacing: 7, runSpacing: 6, children: [
                          for (final type in ['1+1', '2+1', '3+1', '4+1'])
                            ChoiceChip(
                              label: Text(type),
                              selected: selected.roomType == type,
                              onSelected: (_) =>
                                  setState(() => selected.roomType = type),
                              selectedColor: AppColors.espresso,
                              labelStyle: TextStyle(
                                  color: selected.roomType == type
                                      ? Colors.white
                                      : AppColors.espresso,
                                  fontSize: 11),
                            ),
                        ]),
                        const SizedBox(height: 7),
                        Row(children: [
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () => setState(
                                  () => selected.orientation = 'Arka / bahçe'),
                              icon: const Icon(Icons.north_rounded, size: 17),
                              label: const Text('Arkaya bakıyor'),
                              style: _orientationStyle(
                                  selected.orientation == 'Arka / bahçe'),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () => setState(
                                  () => selected.orientation = 'Sokak'),
                              icon: const Icon(Icons.south_rounded, size: 17),
                              label: const Text('Sokağa bakıyor'),
                              style: _orientationStyle(
                                  selected.orientation == 'Sokak'),
                            ),
                          ),
                        ]),
                      ]),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 8, 18, 14),
            child: SizedBox(
              width: double.infinity,
              height: 52,
              child: FilledButton.icon(
                onPressed: _saving ? null : _saveAndIssueCodes,
                icon: _saving
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(
                            strokeWidth: 2, color: Colors.white))
                    : const Icon(Icons.arrow_forward_rounded),
                label: Text(_saving
                    ? 'Sunucuya kaydediliyor…'
                    : 'Kaydet ve ${_apartments.length} daire kodu üret'),
                style: FilledButton.styleFrom(
                    backgroundColor: AppColors.espresso,
                    foregroundColor: Colors.white),
              ),
            ),
          ),
        ]),
      ),
    );
  }

  ButtonStyle _orientationStyle(bool selected) => OutlinedButton.styleFrom(
        foregroundColor: selected ? AppColors.signal : AppColors.espresso,
        side: BorderSide(
            color: selected ? AppColors.signal : const Color(0xFFD0C7BA)),
        padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 10),
        textStyle: const TextStyle(fontSize: 10),
      );
}

class ManagerCodeScreen extends StatefulWidget {
  final String buildingName;
  final String address;
  final List<ApartmentUnit> apartments;
  // Sunucuda oluşturulduysa binanın kimliği ve daire no → daire kimliği. null: yalnızca
  // bu telefonda üretilmiş demo kodları.
  final String? buildingId;
  final Map<String, String> apartmentIds;
  const ManagerCodeScreen(
      {super.key,
      required this.buildingName,
      required this.address,
      required this.apartments,
      this.buildingId,
      this.apartmentIds = const {}});

  @override
  State<ManagerCodeScreen> createState() => _ManagerCodeScreenState();
}

class _ManagerCodeScreenState extends State<ManagerCodeScreen> {
  final _random = Random.secure();
  final Set<int> _joined = {};
  static const _alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  Timer? _poll;
  bool _starting = false;

  bool get _online => widget.buildingId != null;

  @override
  void initState() {
    super.initState();
    if (_online) {
      _refreshJoined();
      _poll = Timer.periodic(const Duration(seconds: 4), (_) => _refreshJoined());
    }
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  // Hangi daireye biri katıldı (sunucudan; isim gelmez).
  Future<void> _refreshJoined() async {
    try {
      final list = await ApiClient.instance.buildingApartments(widget.buildingId!);
      if (!mounted) return;
      setState(() {
        _joined
          ..clear()
          ..addAll([
            for (final a in list)
              if (a['registered'] == true) int.tryParse('${a['apartment_number']}') ?? -1
          ]);
      });
    } catch (_) {}
  }

  Future<void> _startDemoQuake() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Demo deprem başlatılsın mı?'),
        content: const Text(
            'Bu gerçek bir deprem algılaması değildir. Binadaki sakinlerin telefonlarında '
            'yoklama başlar ve alarm çalar.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Vazgeç')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Başlat')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _starting = true);
    try {
      await ApiClient.instance.startDemoQuake(widget.buildingId!);
      if (!mounted) return;
      _openLiveMap();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text('Başlatılamadı: $e')));
      }
    } finally {
      if (mounted) setState(() => _starting = false);
    }
  }

  void _openLiveMap() => Navigator.push<void>(
        context,
        MaterialPageRoute(
            builder: (_) => ManagerLiveMapScreen(
                buildingId: widget.buildingId!, buildingName: widget.buildingName)),
      );

  void _copy(ApartmentUnit unit) {
    Clipboard.setData(ClipboardData(text: unit.code));
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('Daire kodu kopyalandı.')));
  }

  Future<void> _renew(ApartmentUnit unit) async {
    if (_online) {
      final aptId = widget.apartmentIds['${unit.number}'];
      if (aptId == null) return;
      try {
        final c = await ApiClient.instance.authorized('POST',
            '/v1/buildings/${widget.buildingId}/apartments/$aptId/join-code');
        if (mounted) setState(() => unit.code = c['code'] as String);
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(SnackBar(content: Text('Kod yenilenemedi: $e')));
        }
      }
      return;
    }
    setState(() {
      unit.code =
          List.generate(8, (_) => _alphabet[_random.nextInt(_alphabet.length)])
              .join();
    });
  }

  @override
  Widget build(BuildContext context) {
    final total = widget.apartments.length;
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
            onPressed: () => Navigator.pop(context),
            icon: const Icon(Icons.arrow_back_rounded)),
        title: const _SetupProgress(active: 2),
        titleSpacing: 0,
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 25),
          children: [
            Row(children: [
              Expanded(
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                    const Text('YÖNETİCİ',
                        style: TextStyle(
                            color: AppColors.signal,
                            fontSize: 10,
                            fontWeight: FontWeight.bold,
                            letterSpacing: 1.1)),
                    const SizedBox(height: 4),
                    Text(widget.buildingName,
                        style: const TextStyle(
                            color: AppColors.espresso,
                            fontSize: 20,
                            fontWeight: FontWeight.w800)),
                    Text(widget.address,
                        style: const TextStyle(
                            color: AppColors.muted, fontSize: 11)),
                  ])),
              SizedBox(
                width: 72,
                height: 72,
                child: Stack(alignment: Alignment.center, children: [
                  CircularProgressIndicator(
                      value: _joined.length / total,
                      strokeWidth: 6,
                      backgroundColor: const Color(0xFFD8D0C3),
                      color: AppColors.signal),
                  Column(mainAxisSize: MainAxisSize.min, children: [
                    Text('${_joined.length}/$total',
                        style: const TextStyle(
                            color: AppColors.espresso,
                            fontWeight: FontWeight.bold,
                            fontSize: 14)),
                    const Text('katıldı',
                        style: TextStyle(color: AppColors.muted, fontSize: 9)),
                  ]),
                ]),
              ),
            ]),
            const SizedBox(height: 15),
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: const Color(0xFFD8D0C3))),
              child: Row(children: [
                const Icon(Icons.apartment_rounded,
                    color: AppColors.espresso, size: 37),
                const SizedBox(width: 12),
                Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                      const Text('Kayıt durumu',
                          style: TextStyle(
                              color: AppColors.espresso,
                              fontWeight: FontWeight.bold)),
                      const SizedBox(height: 5),
                      Text('${_joined.length} daire katıldı',
                          style: const TextStyle(
                              color: AppColors.espresso, fontSize: 12)),
                      Text('${total - _joined.length} daire henüz katılmadı',
                          style: const TextStyle(
                              color: AppColors.muted, fontSize: 12)),
                      const SizedBox(height: 4),
                      const Text('Oda ve kişi bilgilerini göremezsin.',
                          style:
                              TextStyle(color: AppColors.muted, fontSize: 10)),
                    ])),
              ]),
            ),
            const SizedBox(height: 17),
            Row(children: [
              const Expanded(
                  child: Text('Daire kodları',
                      style: TextStyle(
                          color: AppColors.espresso,
                          fontSize: 17,
                          fontWeight: FontWeight.bold))),
              if (_online)
                const Text('Sunucuda · canlı',
                    style: TextStyle(color: AppColors.safe, fontSize: 12))
              else
                TextButton(
                    onPressed: () => setState(() {
                          if (_joined.length < total) {
                            _joined.add(_joined.length + 1);
                          }
                        }),
                    child: const Text('Demo katılım ekle')),
            ]),
            ...widget.apartments.map((unit) {
              final joined = _joined.contains(unit.number);
              return Container(
                margin: const EdgeInsets.only(bottom: 9),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(13),
                    border: Border.all(color: const Color(0xFFD8D0C3))),
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(children: [
                        Expanded(
                            child: Text(
                                '${unit.floor}. kat · ${unit.orientation}',
                                style: const TextStyle(
                                    color: AppColors.espresso,
                                    fontSize: 12,
                                    fontWeight: FontWeight.w600))),
                        Icon(joined ? Icons.check_circle : Icons.error_outline,
                            color: joined ? AppColors.safe : AppColors.signal,
                            size: 18),
                      ]),
                      const SizedBox(height: 8),
                      Row(children: [
                        Expanded(
                          child: SelectableText(unit.code,
                              style: const TextStyle(
                                  color: AppColors.espresso,
                                  fontSize: 18,
                                  fontWeight: FontWeight.bold,
                                  letterSpacing: 1.2)),
                        ),
                        IconButton(
                            tooltip: 'Kopyala',
                            visualDensity: VisualDensity.compact,
                            onPressed: () => _copy(unit),
                            icon: const Icon(Icons.copy_rounded,
                                color: AppColors.espresso, size: 19)),
                        IconButton(
                            tooltip: 'Yenile',
                            visualDensity: VisualDensity.compact,
                            onPressed: () => _renew(unit),
                            icon: const Icon(Icons.refresh_rounded,
                                color: AppColors.espresso, size: 19)),
                      ]),
                    ]),
              );
            }),
            const SizedBox(height: 6),
            Container(
              padding: const EdgeInsets.all(13),
              decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(13)),
              child: Row(children: [
                const Icon(Icons.calendar_month_outlined,
                    color: AppColors.signal),
                const SizedBox(width: 9),
                const Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                      Text('6 aylık bina kontrolü',
                          style: TextStyle(
                              color: AppColors.espresso,
                              fontWeight: FontWeight.bold,
                              fontSize: 13)),
                      Text('Güncel bilgi ve daire katılımını kontrol et.',
                          style:
                              TextStyle(color: AppColors.muted, fontSize: 10)),
                    ])),
                TextButton(
                    onPressed: () => ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                            content:
                                Text('Kontrol anketi demo olarak açıldı.'))),
                    child: const Text('Başlat')),
              ]),
            ),
            const SizedBox(height: 13),
            if (_online) ...[
              SizedBox(
                height: 51,
                child: FilledButton.icon(
                  onPressed: _starting ? null : _startDemoQuake,
                  icon: const Icon(Icons.warning_amber_rounded),
                  label: Text(_starting ? 'Başlatılıyor…' : 'Demo deprem başlat'),
                  style: FilledButton.styleFrom(
                      backgroundColor: AppColors.help, foregroundColor: Colors.white),
                ),
              ),
              const SizedBox(height: 8),
              SizedBox(
                height: 48,
                child: OutlinedButton.icon(
                  onPressed: _openLiveMap,
                  icon: const Icon(Icons.map_outlined),
                  label: const Text('Canlı yoklama haritası'),
                ),
              ),
              const SizedBox(height: 8),
              const Text(
                  'Bina ve kodlar sunucuda. Demo deprem gerçek algılama değildir; '
                  'yoklamayı başlatır.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: AppColors.muted, fontSize: 10)),
            ] else ...[
              SizedBox(
                height: 51,
                child: FilledButton.icon(
                  onPressed: () => Navigator.push<void>(
                    context,
                    MaterialPageRoute(
                        builder: (_) => const EarthquakeModeScreen()),
                  ),
                  icon: const Icon(Icons.campaign_outlined),
                  label: const Text('Bina tatbikatı başlat'),
                  style: FilledButton.styleFrom(
                      backgroundColor: AppColors.espresso,
                      foregroundColor: Colors.white),
                ),
              ),
              const SizedBox(height: 8),
              const Text(
                  'Sunucu yok: kodlar yalnızca bu telefonda (demo); bu kodlarla katılınamaz.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: AppColors.muted, fontSize: 10)),
            ],
          ],
        ),
      ),
    );
  }
}

// ROL SEÇİM KARTI
class RoleCard extends StatelessWidget {
  final String title;
  final String description;
  final IconData icon;
  final Color color;
  final VoidCallback onTap;

  const RoleCard({
    super.key,
    required this.title,
    required this.description,
    required this.icon,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(20),
        child: Ink(
          decoration: BoxDecoration(
            color: AppColors.card,
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: const Color(0xFFD8D0C3)),
          ),
          child: Padding(
            padding: const EdgeInsets.all(17),
            child: Row(
              children: [
                Container(
                  width: 59,
                  height: 59,
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.10),
                    borderRadius: BorderRadius.circular(15),
                  ),
                  child: Icon(icon, color: color, size: 31),
                ),
                const SizedBox(width: 15),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        style: const TextStyle(
                          color: AppColors.white,
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      const SizedBox(height: 7),
                      Text(
                        description,
                        style: const TextStyle(
                          color: AppColors.muted,
                          fontSize: 12,
                          height: 1.5,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 5),
                const Icon(
                  Icons.chevron_right_rounded,
                  color: AppColors.muted,
                  size: 27,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

// LOGO ÇİZİMİ: EV + DEPREM DALGASI
class LogoPainter extends CustomPainter {
  final double progress;

  LogoPainter({required this.progress});

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = AppColors.teal
      ..style = PaintingStyle.stroke
      ..strokeWidth = 7
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;

    final house = Path()
      ..moveTo(18, 57)
      ..lineTo(85, 8)
      ..lineTo(151, 57)
      ..moveTo(31, 49)
      ..lineTo(31, 105)
      ..lineTo(105, 105)
      ..moveTo(139, 49)
      ..lineTo(139, 68);

    canvas.drawPath(house, paint);

    final windowPaint = Paint()
      ..color = AppColors.teal
      ..style = PaintingStyle.fill;

    canvas.drawRRect(
      RRect.fromRectAndRadius(
        const Rect.fromLTWH(68, 60, 12, 12),
        const Radius.circular(2),
      ),
      windowPaint,
    );

    canvas.drawRRect(
      RRect.fromRectAndRadius(
        const Rect.fromLTWH(89, 60, 12, 12),
        const Radius.circular(2),
      ),
      windowPaint,
    );

    // ANİMASYONLU DEPREM DALGASI
    final wave = Path()
      ..moveTo(103, 86)
      ..lineTo(119, 86)
      ..lineTo(128, 68)
      ..lineTo(138, 104)
      ..lineTo(148, 57)
      ..lineTo(158, 86)
      ..lineTo(168, 86);

    final wavePaint = Paint()
      ..color = AppColors.teal.withValues(alpha: 0.25 + (progress * 0.75))
      ..style = PaintingStyle.stroke
      ..strokeWidth = 4
      ..strokeCap = StrokeCap.round;

    canvas.drawPath(wave, wavePaint);
  }

  @override
  bool shouldRepaint(covariant LogoPainter oldDelegate) {
    return oldDelegate.progress != progress;
  }
}

// ŞİMDİLİK GEÇİCİ ROL SAYFASI
// Sonraki geliştirme aşamasında gerçek giriş ekranları gelecek.

class RolePlaceholderScreen extends StatelessWidget {
  final String role;

  const RolePlaceholderScreen({super.key, required this.role});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(backgroundColor: AppColors.background, title: Text(role)),
      body: Center(
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const Icon(
              Icons.construction_rounded,
              color: AppColors.teal,
              size: 55,
            ),
            const SizedBox(height: 20),
            Text(
              '$role giriş ekranı',
              style: const TextStyle(
                color: AppColors.white,
                fontSize: 20,
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 10),
            const Text(
              'Bir sonraki geliştirme aşamasında hazırlanacak.',
              style: TextStyle(color: AppColors.muted),
              textAlign: TextAlign.center,
            ),
          ],
        ),
      ),
    );
  }
}

class ManagerLoginScreen extends StatefulWidget {
  const ManagerLoginScreen({super.key});

  @override
  State<ManagerLoginScreen> createState() => _ManagerLoginScreenState();
}

class _ManagerLoginScreenState extends State<ManagerLoginScreen> {
  final _formKey = GlobalKey<FormState>();

  final _nameController = TextEditingController();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();

  bool isRegister = false;
  bool obscurePassword = true;
  bool loading = false;

  @override
  void dispose() {
    _nameController.dispose();
    _emailController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  String? _serverError;

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() {
      loading = true;
      _serverError = null;
    });
    final api = ApiClient.instance;
    try {
      final user = isRegister
          ? await api.registerManager(
              email: _emailController.text,
              password: _passwordController.text,
              displayName: _nameController.text,
            )
          : await api.login(
              email: _emailController.text,
              password: _passwordController.text,
            );
      if (!mounted) return;
      _passwordController.clear();
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(isRegister
              ? 'Hesap oluşturuldu: ${user.email}'
              : 'Giriş yapıldı: ${user.email}')));
      _goToSetup();
    } on ApiOffline {
      if (mounted) _offerOfflineDemo();
    } on ApiException catch (e) {
      if (mounted) setState(() => _serverError = e.message);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  // Hesapta zaten bina varsa (ör. uygulama yeniden açıldı) canlı haritasına git
  // seçeneği sunulur; yoksa yeni bina kurulumuna geçilir.
  Future<void> _goToSetup() async {
    List<Map<String, dynamic>> mine = const [];
    try {
      final j = await ApiClient.instance.myBuildings();
      mine = j;
    } catch (_) {}
    if (!mounted) return;
    if (mine.isNotEmpty) {
      final b = mine.last;
      final open = await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text('${b['name']}'),
          content: const Text('Bu binayı zaten yönetiyorsun. Canlı yoklama haritasını '
              'açabilir ya da yeni bir bina kurabilirsin.'),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(c, false), child: const Text('Yeni bina kur')),
            FilledButton(
                onPressed: () => Navigator.pop(c, true), child: const Text('Haritayı aç')),
          ],
        ),
      );
      if (!mounted || open == null) return;
      if (open) {
        Navigator.push(
          context,
          MaterialPageRoute(
              builder: (_) => ManagerLiveMapScreen(
                  buildingId: b['id'] as String, buildingName: b['name'] as String)),
        );
        return;
      }
    }
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const BuildingLocationScreen()),
    );
  }

  // Sunucu kapalıyken demo sunumu durmasın: kullanıcıya açıkça sorulur,
  // bu yolda hiçbir hesap doğrulanmaz.
  void _offerOfflineDemo() {
    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        backgroundColor: AppColors.card,
        title: const Text('Sunucuya ulaşılamadı',
            style: TextStyle(color: AppColors.espresso)),
        content: Text(
          'Adres: ${ApiClient.instance.baseUrl}\n\n'
          'Sunucu çalışıyor mu ve telefon aynı ağda mı? '
          'İstersen hesap doğrulanmadan örnek verilerle devam edebilirsin.',
          style: const TextStyle(color: AppColors.muted),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Tamam'),
          ),
          TextButton(
            onPressed: () {
              Navigator.pop(context);
              _goToSetup();
            },
            child: const Text('Demo ile devam et'),
          ),
        ],
      ),
    );
  }

  void forgotPassword() {
    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        backgroundColor: AppColors.card,
        title: const Text(
          'Şifremi unuttum',
          style: TextStyle(color: Colors.white),
        ),
        content: const Text(
          'Şifre yenileme henüz yok. Bina Kartı ekibine ulaşın; '
          'hesabınız sunucu yöneticisi tarafından yeniden açılabilir.',
          style: TextStyle(color: AppColors.muted),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Tamam'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        foregroundColor: Colors.white,
        elevation: 0,
        leading: IconButton(
          icon: const Icon(Icons.arrow_back_ios_new_rounded),
          onPressed: () => Navigator.pop(context),
        ),
        title: const Text(
          'Bina Yöneticisi',
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 15),
          child: Form(
            key: _formKey,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SizedBox(height: 18),

                // LOGO
                Center(
                  child: Container(
                    width: 76,
                    height: 76,
                    decoration: BoxDecoration(
                      color: AppColors.teal.withValues(alpha: 0.10),
                      borderRadius: BorderRadius.circular(23),
                      border: Border.all(
                        color: AppColors.teal.withValues(alpha: 0.35),
                      ),
                    ),
                    child: const Icon(
                      Icons.apartment_rounded,
                      color: AppColors.teal,
                      size: 39,
                    ),
                  ),
                ),

                const SizedBox(height: 22),

                Center(
                  child: Text(
                    isRegister
                        ? 'Yönetici Hesabı Oluştur'
                        : 'Tekrar Hoş Geldiniz',
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      color: AppColors.white,
                      fontSize: 25,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),

                const SizedBox(height: 10),

                Center(
                  child: Text(
                    isRegister
                        ? 'Bina Kartı ailesine katılın ve binanızı yönetin.'
                        : 'Binanızı yönetmek için hesabınıza giriş yapın.',
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      color: AppColors.muted,
                      fontSize: 13,
                      height: 1.5,
                    ),
                  ),
                ),

                const SizedBox(height: 35),

                // AD SOYAD
                if (isRegister) ...[
                  _label('Ad Soyad'),
                  const SizedBox(height: 9),
                  _input(
                    controller: _nameController,
                    hint: 'Adınızı ve soyadınızı girin',
                    icon: Icons.person_outline,
                    validator: (value) {
                      if (value == null || value.trim().length < 3) {
                        return 'Geçerli bir ad soyad girin.';
                      }
                      return null;
                    },
                  ),
                  const SizedBox(height: 20),
                ],

                // E-POSTA
                _label('E-posta adresi'),
                const SizedBox(height: 9),

                _input(
                  controller: _emailController,
                  hint: 'ornek@email.com',
                  icon: Icons.email_outlined,
                  keyboardType: TextInputType.emailAddress,
                  validator: (value) {
                    if (value == null ||
                        !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
                            .hasMatch(value.trim())) {
                      return 'Geçerli bir e-posta adresi girin.';
                    }
                    return null;
                  },
                ),

                const SizedBox(height: 20),

                // ŞİFRE
                _label('Şifre'),
                const SizedBox(height: 9),

                TextFormField(
                  controller: _passwordController,
                  obscureText: obscurePassword,
                  style: const TextStyle(color: AppColors.white, fontSize: 14),
                  validator: (value) {
                    if (value == null || value.length < 8) {
                      return 'Şifre en az 8 karakter olmalıdır.';
                    }
                    return null;
                  },
                  decoration: _decoration(
                    hint: 'Şifrenizi girin',
                    icon: Icons.lock_outline,
                  ).copyWith(
                    suffixIcon: IconButton(
                      onPressed: () {
                        setState(() {
                          obscurePassword = !obscurePassword;
                        });
                      },
                      icon: Icon(
                        obscurePassword
                            ? Icons.visibility_off_outlined
                            : Icons.visibility_outlined,
                        color: AppColors.muted,
                      ),
                    ),
                  ),
                ),

                const SizedBox(height: 12),

                if (!isRegister)
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      onPressed: forgotPassword,
                      child: const Text(
                        'Şifremi unuttum?',
                        style: TextStyle(color: AppColors.teal, fontSize: 13),
                      ),
                    ),
                  ),

                const SizedBox(height: 18),

                // GİRİŞ / KAYIT BUTONU
                SizedBox(
                  width: double.infinity,
                  height: 55,
                  child: FilledButton(
                    onPressed: loading ? null : _submit,
                    style: FilledButton.styleFrom(
                      backgroundColor: AppColors.teal,
                      foregroundColor: AppColors.background,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(15),
                      ),
                    ),
                    child: loading
                        ? const SizedBox(
                            width: 22,
                            height: 22,
                            child: CircularProgressIndicator(
                                strokeWidth: 2.4, color: Colors.white),
                          )
                        : Text(
                            isRegister ? 'Hesap Oluştur' : 'Giriş Yap',
                            style: const TextStyle(
                              fontSize: 16,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                  ),
                ),

                if (_serverError != null) ...[
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      const Icon(Icons.error_outline,
                          color: AppColors.help, size: 18),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(_serverError!,
                            style: const TextStyle(
                                color: AppColors.help, fontSize: 13)),
                      ),
                    ],
                  ),
                ],

                const SizedBox(height: 25),

                // KAYIT / GİRİŞ GEÇİŞİ
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Flexible(
                      child: Text(
                        isRegister
                            ? 'Zaten hesabınız var mı?'
                            : 'Henüz yönetici hesabınız yok mu?',
                        style: const TextStyle(
                          color: AppColors.muted,
                          fontSize: 12,
                        ),
                      ),
                    ),
                    TextButton(
                      onPressed: () {
                        setState(() {
                          isRegister = !isRegister;
                          _serverError = null;
                        });
                      },
                      child: Text(
                        isRegister ? 'Giriş Yap' : 'Kayıt Ol',
                        style: const TextStyle(
                          color: AppColors.teal,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ],
                ),

                const SizedBox(height: 35),

                // GÜVENLİK BİLGİSİ
                Container(
                  padding: const EdgeInsets.all(16),
                  decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(color: Colors.white12),
                  ),
                  child: const Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(
                        Icons.shield_outlined,
                        color: AppColors.teal,
                        size: 25,
                      ),
                      SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'Güvenli yönetici erişimi',
                              style: TextStyle(
                                color: AppColors.white,
                                fontWeight: FontWeight.bold,
                                fontSize: 13,
                              ),
                            ),
                            SizedBox(height: 5),
                            Text(
                              'Yönetici hesabınız yalnızca '
                              'yetkilendirildiğiniz bina üzerinde '
                              'işlem yapabilir.',
                              style: TextStyle(
                                color: AppColors.muted,
                                fontSize: 11,
                                height: 1.5,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),

                const SizedBox(height: 25),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _label(String text) {
    return Text(
      text,
      style: const TextStyle(
        color: AppColors.white,
        fontWeight: FontWeight.w600,
        fontSize: 13,
      ),
    );
  }

  Widget _input({
    required TextEditingController controller,
    required String hint,
    required IconData icon,
    TextInputType keyboardType = TextInputType.text,
    String? Function(String?)? validator,
  }) {
    return TextFormField(
      controller: controller,
      keyboardType: keyboardType,
      style: const TextStyle(color: AppColors.white, fontSize: 14),
      validator: validator,
      decoration: _decoration(hint: hint, icon: icon),
    );
  }

  InputDecoration _decoration({required String hint, required IconData icon}) {
    return InputDecoration(
      hintText: hint,
      hintStyle: const TextStyle(color: AppColors.muted, fontSize: 13),
      prefixIcon: Icon(icon, color: AppColors.teal, size: 21),
      filled: true,
      fillColor: AppColors.card,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 18),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: BorderSide.none,
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Colors.white12),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: AppColors.teal, width: 1.4),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Colors.redAccent),
      ),
    );
  }
}

class BuildingCreateScreen extends StatefulWidget {
  const BuildingCreateScreen({super.key});

  @override
  State<BuildingCreateScreen> createState() => _BuildingCreateScreenState();
}

class _BuildingCreateScreenState extends State<BuildingCreateScreen> {
  final _formKey = GlobalKey<FormState>();

  final _buildingName = TextEditingController();
  final _city = TextEditingController();
  final _district = TextEditingController();
  final _neighborhood = TextEditingController();
  final _address = TextEditingController();
  final _floorCount = TextEditingController();
  final _apartmentCount = TextEditingController();

  bool _locationSelected = false;

  @override
  void dispose() {
    _buildingName.dispose();
    _city.dispose();
    _district.dispose();
    _neighborhood.dispose();
    _address.dispose();
    _floorCount.dispose();
    _apartmentCount.dispose();
    super.dispose();
  }

  InputDecoration _decoration(String hint, IconData icon) {
    return InputDecoration(
      hintText: hint,
      prefixIcon: Icon(icon, color: AppColors.muted),
      filled: true,
      fillColor: AppColors.card,
      hintStyle: const TextStyle(color: AppColors.muted, fontSize: 14),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: BorderSide.none,
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.06)),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: AppColors.teal, width: 1.4),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Colors.redAccent),
      ),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 17),
    );
  }

  Widget _field({
    required String label,
    required String hint,
    required IconData icon,
    required TextEditingController controller,
    TextInputType keyboardType = TextInputType.text,
    int maxLines = 1,
    String? Function(String?)? validator,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: const TextStyle(
            color: AppColors.white,
            fontWeight: FontWeight.w600,
            fontSize: 13,
          ),
        ),
        const SizedBox(height: 9),
        TextFormField(
          controller: controller,
          keyboardType: keyboardType,
          maxLines: maxLines,
          style: const TextStyle(color: AppColors.white, fontSize: 14),
          validator: validator ??
              (value) {
                if (value == null || value.trim().isEmpty) {
                  return 'Bu alan zorunludur';
                }
                return null;
              },
          decoration: _decoration(hint, icon),
        ),
      ],
    );
  }

  Widget _sectionTitle(String number, String title, String subtitle) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: 34,
          height: 34,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: AppColors.teal.withValues(alpha: 0.14),
            borderRadius: BorderRadius.circular(11),
          ),
          child: Text(
            number,
            style: const TextStyle(
              color: AppColors.teal,
              fontWeight: FontWeight.bold,
            ),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title,
                style: const TextStyle(
                  color: AppColors.white,
                  fontSize: 16,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                subtitle,
                style: const TextStyle(color: AppColors.muted, fontSize: 12),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _locationButton() {
    return InkWell(
      onTap: () {
        // İleride harita ekranı açılacak.
        setState(() {
          _locationSelected = true;
        });

        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Harita entegrasyonu sonraki aşamada eklenecek.'),
          ),
        );
      },
      borderRadius: BorderRadius.circular(14),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: AppColors.teal.withValues(alpha: 0.35)),
        ),
        child: Row(
          children: [
            Container(
              width: 43,
              height: 43,
              decoration: BoxDecoration(
                color: AppColors.teal.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(12),
              ),
              child: const Icon(
                Icons.location_on_outlined,
                color: AppColors.teal,
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _locationSelected
                        ? 'Konum seçildi (örnek)'
                        : 'Haritadan konum seç',
                    style: const TextStyle(
                      color: AppColors.white,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  const SizedBox(height: 4),
                  const Text(
                    'Binanın haritadaki yerini belirleyin',
                    style: TextStyle(color: AppColors.muted, fontSize: 11),
                  ),
                ],
              ),
            ),
            const Icon(
              Icons.arrow_forward_ios,
              size: 15,
              color: AppColors.muted,
            ),
          ],
        ),
      ),
    );
  }

  void _createBuilding() {
    if (!_formKey.currentState!.validate()) return;

    final floors = int.tryParse(_floorCount.text);
    final apartments = int.tryParse(_apartmentCount.text);

    if (floors == null || floors < 1 || floors > 100) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Geçerli bir kat sayısı girin.')),
      );
      return;
    }

    if (apartments == null || apartments < 1 || apartments > 1000) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Geçerli bir daire sayısı girin.')),
      );
      return;
    }

    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => ApartmentSetupScreen(
          buildingName: _buildingName.text.trim(),
          floorCount: int.parse(_floorCount.text),
          apartmentCount: int.parse(_apartmentCount.text),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        elevation: 0,
        leading: IconButton(
          icon: const Icon(
            Icons.arrow_back_ios_new,
            color: AppColors.white,
            size: 19,
          ),
          onPressed: () => Navigator.pop(context),
        ),
        title: const Text(
          'Bina oluştur',
          style: TextStyle(
            color: AppColors.white,
            fontWeight: FontWeight.w600,
            fontSize: 17,
          ),
        ),
      ),
      body: SafeArea(
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(22, 12, 22, 30),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 54,
                  height: 54,
                  decoration: BoxDecoration(
                    color: AppColors.teal.withValues(alpha: 0.13),
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: const Icon(
                    Icons.apartment_rounded,
                    color: AppColors.teal,
                    size: 29,
                  ),
                ),
                const SizedBox(height: 20),
                const Text(
                  'Binanızı sisteme ekleyin',
                  style: TextStyle(
                    color: AppColors.white,
                    fontSize: 23,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 8),
                const Text(
                  'Doğru bina bilgileri, afet anında '
                  'arama ve koordinasyon çalışmalarını '
                  'kolaylaştırır.',
                  style: TextStyle(
                    color: AppColors.muted,
                    height: 1.5,
                    fontSize: 13,
                  ),
                ),
                const SizedBox(height: 30),
                _sectionTitle(
                  '01',
                  'Bina bilgileri',
                  'Binanızı tanımlayan temel bilgiler',
                ),
                const SizedBox(height: 20),
                _field(
                  label: 'Bina adı',
                  hint: 'Örn. Güneş Apartmanı',
                  icon: Icons.apartment,
                  controller: _buildingName,
                ),
                const SizedBox(height: 17),
                _field(
                  label: 'İl',
                  hint: 'Örn. Sakarya',
                  icon: Icons.location_city,
                  controller: _city,
                ),
                const SizedBox(height: 17),
                _field(
                  label: 'İlçe',
                  hint: 'Örn. Serdivan',
                  icon: Icons.map_outlined,
                  controller: _district,
                ),
                const SizedBox(height: 17),
                _field(
                  label: 'Mahalle',
                  hint: 'Mahalle adını girin',
                  icon: Icons.holiday_village_outlined,
                  controller: _neighborhood,
                ),
                const SizedBox(height: 17),
                _field(
                  label: 'Açık adres',
                  hint: 'Cadde, sokak, bina numarası...',
                  icon: Icons.home_outlined,
                  controller: _address,
                  maxLines: 3,
                ),
                const SizedBox(height: 30),
                _sectionTitle(
                  '02',
                  'Yapı özellikleri',
                  'Binanın fiziksel bilgilerini belirtin',
                ),
                const SizedBox(height: 20),
                Row(
                  children: [
                    Expanded(
                      child: _field(
                        label: 'Kat sayısı',
                        hint: 'Örn. 5',
                        icon: Icons.layers_outlined,
                        controller: _floorCount,
                        keyboardType: TextInputType.number,
                      ),
                    ),
                    const SizedBox(width: 13),
                    Expanded(
                      child: _field(
                        label: 'Daire sayısı',
                        hint: 'Örn. 20',
                        icon: Icons.door_front_door_outlined,
                        controller: _apartmentCount,
                        keyboardType: TextInputType.number,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 30),
                _sectionTitle(
                  '03',
                  'Bina konumu',
                  'Haritada binanın yerini belirleyin',
                ),
                const SizedBox(height: 18),
                _locationButton(),
                const SizedBox(height: 22),
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: AppColors.teal.withValues(alpha: 0.07),
                    borderRadius: BorderRadius.circular(13),
                    border: Border.all(
                        color: AppColors.teal.withValues(alpha: 0.15)),
                  ),
                  child: const Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(Icons.info_outline, color: AppColors.teal, size: 19),
                      SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          'Bina bilgileri yalnızca yetkili '
                          'kişiler tarafından görüntülenmelidir. '
                          'Kayıt aşamasında bilgilerin doğruluğunu '
                          'kontrol edin.',
                          style: TextStyle(
                            color: AppColors.muted,
                            fontSize: 11,
                            height: 1.5,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 25),
                SizedBox(
                  width: double.infinity,
                  height: 55,
                  child: ElevatedButton(
                    onPressed: _createBuilding,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.teal,
                      foregroundColor: AppColors.background,
                      elevation: 0,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(15),
                      ),
                    ),
                    child: const Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Text(
                          'Bina bilgilerini tamamla',
                          style: TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 14,
                          ),
                        ),
                        SizedBox(width: 9),
                        Icon(Icons.arrow_forward_rounded),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class ApartmentUnit {
  final int floor;
  final int number;
  String code;
  String orientation;
  String roomDescription;
  String roomType;

  ApartmentUnit({
    required this.floor,
    required this.number,
    required this.code,
    this.orientation = 'Belirtilmedi',
    this.roomDescription = '',
    this.roomType = '2+1',
  });
}

class ApartmentSetupScreen extends StatefulWidget {
  final String buildingName;
  final int floorCount;
  final int apartmentCount;

  const ApartmentSetupScreen({
    super.key,
    required this.buildingName,
    required this.floorCount,
    required this.apartmentCount,
  });

  @override
  State<ApartmentSetupScreen> createState() => _ApartmentSetupScreenState();
}

class _ApartmentSetupScreenState extends State<ApartmentSetupScreen> {
  final List<ApartmentUnit> apartments = [];
  final Random random = Random.secure();

  int selectedFloor = 1;

  static const String characters = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';

  @override
  void initState() {
    super.initState();
    _generateApartments();
  }

  // DAİRELERİ KATLARA OTOMATİK DAĞIT
  void _generateApartments() {
    apartments.clear();

    final base = widget.apartmentCount ~/ widget.floorCount;
    final remainder = widget.apartmentCount % widget.floorCount;

    int apartmentNumber = 1;

    for (int floor = 1; floor <= widget.floorCount; floor++) {
      final count = base + (floor <= remainder ? 1 : 0);

      for (int i = 0; i < count; i++) {
        apartments.add(
          ApartmentUnit(
            floor: floor,
            number: apartmentNumber,
            code: _generateCode(),
          ),
        );

        apartmentNumber++;
      }
    }

    selectedFloor = 1;
  }

  // BENZERSİZ KATILIM KODU
  String _generateCode() {
    String code;

    do {
      code = List.generate(
        8,
        (_) => characters[random.nextInt(characters.length)],
      ).join();
    } while (apartments.any((a) => a.code == code));

    return code;
  }

  List<ApartmentUnit> get currentApartments {
    return apartments.where((a) => a.floor == selectedFloor).toList();
  }

  void _copyCode(String code) {
    Clipboard.setData(ClipboardData(text: code));

    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Daire katılım kodu kopyalandı.'),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  void _editApartment(ApartmentUnit apartment) {
    String selectedOrientation = apartment.orientation;

    final descriptionController = TextEditingController(
      text: apartment.roomDescription,
    );

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppColors.card,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(25)),
      ),
      builder: (context) {
        return StatefulBuilder(
          builder: (context, setModalState) {
            return Padding(
              padding: EdgeInsets.only(
                left: 22,
                right: 22,
                top: 24,
                bottom: MediaQuery.of(context).viewInsets.bottom + 25,
              ),
              child: SingleChildScrollView(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Center(
                      child: Container(
                        width: 42,
                        height: 4,
                        decoration: BoxDecoration(
                          color: Colors.white24,
                          borderRadius: BorderRadius.circular(10),
                        ),
                      ),
                    ),
                    const SizedBox(height: 25),
                    Text(
                      '${apartment.number}. Daire',
                      style: const TextStyle(
                        color: AppColors.white,
                        fontSize: 22,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 7),
                    Text(
                      '${apartment.floor}. Kat · Oda konum bilgileri',
                      style: const TextStyle(
                        color: AppColors.muted,
                        fontSize: 13,
                      ),
                    ),
                    const SizedBox(height: 25),
                    const Text(
                      'Dairenin baktığı yön',
                      style: TextStyle(
                        color: AppColors.white,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 9,
                      runSpacing: 9,
                      children: [
                        'Kuzey',
                        'Güney',
                        'Doğu',
                        'Batı',
                        'Kuzeydoğu',
                        'Kuzeybatı',
                        'Güneydoğu',
                        'Güneybatı',
                        'Belirtilmedi',
                      ].map((direction) {
                        final selected = selectedOrientation == direction;

                        return ChoiceChip(
                          label: Text(direction),
                          selected: selected,
                          selectedColor: AppColors.teal,
                          backgroundColor: AppColors.background,
                          labelStyle: TextStyle(
                            color: selected
                                ? AppColors.background
                                : AppColors.white,
                            fontSize: 12,
                          ),
                          onSelected: (_) {
                            setModalState(() {
                              selectedOrientation = direction;
                            });
                          },
                        );
                      }).toList(),
                    ),
                    const SizedBox(height: 25),
                    const Text(
                      'Oda ve cephe açıklaması',
                      style: TextStyle(
                        color: AppColors.white,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: descriptionController,
                      maxLines: 3,
                      style: const TextStyle(color: AppColors.white),
                      decoration: InputDecoration(
                        hintText:
                            'Örn. Salon bahçeye bakıyor, yatak odası yola bakıyor.',
                        hintStyle: const TextStyle(
                          color: AppColors.muted,
                          fontSize: 12,
                        ),
                        filled: true,
                        fillColor: AppColors.background,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(13),
                          borderSide: BorderSide.none,
                        ),
                      ),
                    ),
                    const SizedBox(height: 22),
                    SizedBox(
                      width: double.infinity,
                      height: 52,
                      child: ElevatedButton(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: AppColors.teal,
                          foregroundColor: AppColors.background,
                        ),
                        onPressed: () {
                          setState(() {
                            apartment.orientation = selectedOrientation;

                            apartment.roomDescription =
                                descriptionController.text.trim();
                          });
                          Navigator.pop(context);
                        },
                        child: const Text(
                          'Bilgileri kaydet',
                          style: TextStyle(fontWeight: FontWeight.bold),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            );
          },
        );
      },
    ).whenComplete(() {
      descriptionController.dispose();
    });
  }

  void _finishSetup() {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => HouseholdSetupScreen(
          buildingName: widget.buildingName,
          apartments: List<ApartmentUnit>.from(apartments),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        elevation: 0,
        foregroundColor: AppColors.white,
        title: const Text(
          'Daire yönetimi',
          style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
        ),
      ),
      body: SafeArea(
        child: Column(
          children: [
            Expanded(
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(22),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    // BİNA BİLGİSİ
                    Container(
                      padding: const EdgeInsets.all(17),
                      decoration: BoxDecoration(
                        color: AppColors.card,
                        borderRadius: BorderRadius.circular(17),
                        border: Border.all(color: Colors.white12),
                      ),
                      child: Row(
                        children: [
                          const Icon(
                            Icons.apartment_rounded,
                            color: AppColors.teal,
                            size: 35,
                          ),
                          const SizedBox(width: 13),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  widget.buildingName,
                                  style: const TextStyle(
                                    color: AppColors.white,
                                    fontWeight: FontWeight.bold,
                                    fontSize: 16,
                                  ),
                                ),
                                const SizedBox(height: 5),
                                Text(
                                  '${widget.floorCount} kat · '
                                  '${widget.apartmentCount} daire',
                                  style: const TextStyle(
                                    color: AppColors.muted,
                                    fontSize: 12,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          const Icon(
                            Icons.verified_outlined,
                            color: AppColors.teal,
                          ),
                        ],
                      ),
                    ),

                    const SizedBox(height: 25),

                    const Text(
                      'Daireleri tanımlayın',
                      style: TextStyle(
                        color: AppColors.white,
                        fontSize: 23,
                        fontWeight: FontWeight.bold,
                      ),
                    ),

                    const SizedBox(height: 8),

                    const Text(
                      'Her daire için özel katılım kodu oluşturuldu. '
                      'Daire sakinleri bu kodla binanıza katılabilecek.',
                      style: TextStyle(
                        color: AppColors.muted,
                        fontSize: 13,
                        height: 1.5,
                      ),
                    ),

                    const SizedBox(height: 22),

                    // İSTATİSTİKLER
                    Row(
                      children: [
                        _statCard(
                          'Toplam daire',
                          '${apartments.length}',
                          Icons.home_work_outlined,
                        ),
                        const SizedBox(width: 12),
                        _statCard(
                          'Tanımlanan kat',
                          '${widget.floorCount}',
                          Icons.layers_outlined,
                        ),
                      ],
                    ),

                    const SizedBox(height: 25),

                    const Text(
                      'Kat seçimi',
                      style: TextStyle(
                        color: AppColors.white,
                        fontWeight: FontWeight.bold,
                        fontSize: 16,
                      ),
                    ),

                    const SizedBox(height: 14),

                    // KAT SEÇİMİ
                    SizedBox(
                      height: 43,
                      child: ListView.separated(
                        scrollDirection: Axis.horizontal,
                        itemCount: widget.floorCount,
                        separatorBuilder: (_, __) => const SizedBox(width: 9),
                        itemBuilder: (context, index) {
                          final floor = index + 1;
                          final selected = selectedFloor == floor;

                          return GestureDetector(
                            onTap: () {
                              setState(() {
                                selectedFloor = floor;
                              });
                            },
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 18,
                              ),
                              alignment: Alignment.center,
                              decoration: BoxDecoration(
                                color:
                                    selected ? AppColors.teal : AppColors.card,
                                borderRadius: BorderRadius.circular(12),
                                border: Border.all(
                                  color: selected
                                      ? AppColors.teal
                                      : Colors.white12,
                                ),
                              ),
                              child: Text(
                                '$floor. Kat',
                                style: TextStyle(
                                  color: selected
                                      ? AppColors.background
                                      : AppColors.white,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 12,
                                ),
                              ),
                            ),
                          );
                        },
                      ),
                    ),

                    const SizedBox(height: 22),

                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          '$selectedFloor. kattaki daireler',
                          style: const TextStyle(
                            color: AppColors.white,
                            fontSize: 16,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        Text(
                          '${currentApartments.length} daire',
                          style: const TextStyle(
                            color: AppColors.teal,
                            fontSize: 12,
                          ),
                        ),
                      ],
                    ),

                    const SizedBox(height: 14),

                    // DAİRE LİSTESİ
                    ...currentApartments.map((apartment) {
                      return Container(
                        margin: const EdgeInsets.only(bottom: 12),
                        padding: const EdgeInsets.all(15),
                        decoration: BoxDecoration(
                          color: AppColors.card,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: Colors.white12),
                        ),
                        child: Column(
                          children: [
                            Row(
                              children: [
                                Container(
                                  width: 45,
                                  height: 45,
                                  decoration: BoxDecoration(
                                    color:
                                        AppColors.teal.withValues(alpha: 0.12),
                                    borderRadius: BorderRadius.circular(12),
                                  ),
                                  child: const Icon(
                                    Icons.door_front_door_outlined,
                                    color: AppColors.teal,
                                  ),
                                ),
                                const SizedBox(width: 12),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        '${apartment.number}. Daire',
                                        style: const TextStyle(
                                          color: AppColors.white,
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                      const SizedBox(height: 5),
                                      Text(
                                        apartment.orientation,
                                        style: const TextStyle(
                                          color: AppColors.muted,
                                          fontSize: 11,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                                IconButton(
                                  onPressed: () => _editApartment(apartment),
                                  icon: const Icon(
                                    Icons.edit_outlined,
                                    color: AppColors.teal,
                                  ),
                                ),
                              ],
                            ),
                            const Divider(color: Colors.white12, height: 22),
                            Row(
                              children: [
                                const Icon(
                                  Icons.key_rounded,
                                  color: AppColors.amber,
                                  size: 18,
                                ),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: Text(
                                    apartment.code,
                                    style: const TextStyle(
                                      color: AppColors.white,
                                      fontSize: 13,
                                      fontWeight: FontWeight.bold,
                                      letterSpacing: 1.5,
                                    ),
                                  ),
                                ),
                                IconButton(
                                  tooltip: 'Kodu kopyala',
                                  onPressed: () => _copyCode(apartment.code),
                                  icon: const Icon(
                                    Icons.copy_rounded,
                                    color: AppColors.teal,
                                    size: 19,
                                  ),
                                ),
                              ],
                            ),
                            if (apartment.roomDescription.isNotEmpty)
                              Align(
                                alignment: Alignment.centerLeft,
                                child: Padding(
                                  padding: const EdgeInsets.only(top: 5),
                                  child: Text(
                                    apartment.roomDescription,
                                    style: const TextStyle(
                                      color: AppColors.muted,
                                      fontSize: 11,
                                    ),
                                  ),
                                ),
                              ),
                          ],
                        ),
                      );
                    }),

                    const SizedBox(height: 15),

                    // BİLGİ KARTI
                    Container(
                      padding: const EdgeInsets.all(15),
                      decoration: BoxDecoration(
                        color: AppColors.amber.withValues(alpha: 0.07),
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(
                          color: AppColors.amber.withValues(alpha: 0.2),
                        ),
                      ),
                      child: const Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(Icons.info_outline, color: AppColors.amber),
                          SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              'Katılım kodlarını yalnızca ilgili daire '
                              'sakinleriyle paylaşın. Gerçek sistemde '
                              'kodlar sunucu tarafından güvenli şekilde '
                              'üretilmeli ve kullanılınca doğrulanmalıdır.',
                              style: TextStyle(
                                color: AppColors.muted,
                                fontSize: 11,
                                height: 1.5,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),

            // ALT BUTON
            Container(
              padding: const EdgeInsets.fromLTRB(22, 14, 22, 18),
              decoration: const BoxDecoration(
                color: AppColors.background,
                border: Border(top: BorderSide(color: Colors.white12)),
              ),
              child: SizedBox(
                width: double.infinity,
                height: 55,
                child: ElevatedButton(
                  onPressed: _finishSetup,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.teal,
                    foregroundColor: AppColors.background,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(15),
                    ),
                  ),
                  child: const Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Text(
                        'Daireleri tamamla',
                        style: TextStyle(fontWeight: FontWeight.bold),
                      ),
                      SizedBox(width: 10),
                      Icon(Icons.arrow_forward_rounded),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _statCard(String title, String value, IconData icon) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(15),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, color: AppColors.teal, size: 21),
            const SizedBox(height: 12),
            Text(
              value,
              style: const TextStyle(
                color: AppColors.white,
                fontSize: 23,
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              title,
              style: const TextStyle(color: AppColors.muted, fontSize: 11),
            ),
          ],
        ),
      ),
    );
  }
}

// ŞİMDİLİK SONRAKİ EKRANA GEÇİŞ
class ApartmentSetupCompleteScreen extends StatelessWidget {
  const ApartmentSetupCompleteScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(25),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Icon(
                Icons.check_circle_outline_rounded,
                color: AppColors.teal,
                size: 75,
              ),
              const SizedBox(height: 22),
              const Text(
                'Daire tanımlama tamamlandı',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: AppColors.white,
                  fontSize: 23,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 12),
              const Text(
                'Şimdi bina sakinlerini dairelerine '
                'ekleme aşamasına geçebilirsiniz.',
                textAlign: TextAlign.center,
                style: TextStyle(color: AppColors.muted, height: 1.5),
              ),
              const SizedBox(height: 30),
              ElevatedButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('Geri dön'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class HouseholdMember {
  final String id;
  final String fullName;
  final String phone;
  final String relation;
  final String apartmentCode;

  HouseholdMember({
    required this.id,
    required this.fullName,
    required this.phone,
    required this.relation,
    required this.apartmentCode,
  });
}

class HouseholdSetupScreen extends StatefulWidget {
  final String buildingName;
  final List<ApartmentUnit> apartments;

  const HouseholdSetupScreen({
    super.key,
    required this.buildingName,
    required this.apartments,
  });

  @override
  State<HouseholdSetupScreen> createState() => _HouseholdSetupScreenState();
}

class _HouseholdSetupScreenState extends State<HouseholdSetupScreen> {
  final _formKey = GlobalKey<FormState>();

  final _nameController = TextEditingController();
  final _phoneController = TextEditingController();

  String? _selectedApartmentCode;
  String _selectedRelation = 'Daire sakini';

  final List<HouseholdMember> _members = [];

  final List<String> _relations = [
    'Daire sakini',
    'Aile üyesi',
    'Kiracı',
    'Ev sahibi',
    'Diğer',
  ];

  @override
  void initState() {
    super.initState();

    if (widget.apartments.isNotEmpty) {
      _selectedApartmentCode = widget.apartments.first.code;
    }
  }

  @override
  void dispose() {
    _nameController.dispose();
    _phoneController.dispose();
    super.dispose();
  }

  void _addMember() {
    if (!_formKey.currentState!.validate()) return;

    if (_selectedApartmentCode == null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Lütfen bir daire seçin.')));
      return;
    }

    setState(() {
      _members.add(
        HouseholdMember(
          id: DateTime.now().microsecondsSinceEpoch.toString(),
          fullName: _nameController.text.trim(),
          phone: _phoneController.text.trim(),
          relation: _selectedRelation,
          apartmentCode: _selectedApartmentCode!,
        ),
      );

      _nameController.clear();
      _phoneController.clear();
      _selectedRelation = 'Daire sakini';
    });

    FocusScope.of(context).unfocus();

    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Sakin listeye eklendi.'),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  void _removeMember(String id) {
    setState(() {
      _members.removeWhere((member) => member.id == id);
    });
  }

  Widget _sectionTitle(String title, String subtitle) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(
            color: AppColors.white,
            fontSize: 19,
            fontWeight: FontWeight.bold,
          ),
        ),
        const SizedBox(height: 5),
        Text(
          subtitle,
          style: const TextStyle(color: AppColors.muted, fontSize: 12),
        ),
      ],
    );
  }

  Widget _buildInput({
    required String label,
    required String hint,
    required TextEditingController controller,
    TextInputType keyboardType = TextInputType.text,
    String? Function(String?)? validator,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: const TextStyle(
            color: AppColors.muted,
            fontSize: 13,
            fontWeight: FontWeight.w600,
          ),
        ),
        const SizedBox(height: 8),
        TextFormField(
          controller: controller,
          keyboardType: keyboardType,
          style: const TextStyle(color: AppColors.white),
          validator: validator,
          decoration: InputDecoration(
            hintText: hint,
            hintStyle: const TextStyle(color: AppColors.muted),
            filled: true,
            fillColor: AppColors.background,
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 15,
              vertical: 15,
            ),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(13),
              borderSide: BorderSide.none,
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(13),
              borderSide:
                  BorderSide(color: Colors.white.withValues(alpha: 0.07)),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(13),
              borderSide: const BorderSide(color: AppColors.teal, width: 1.3),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildMemberCard(HouseholdMember member) {
    final apartment = widget.apartments.firstWhere(
      (item) => item.code == member.apartmentCode,
    );

    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(15),
        border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
      ),
      child: Row(
        children: [
          Container(
            width: 43,
            height: 43,
            decoration: BoxDecoration(
              color: AppColors.teal.withValues(alpha: 0.13),
              borderRadius: BorderRadius.circular(13),
            ),
            child: const Icon(
              Icons.person_outline_rounded,
              color: AppColors.teal,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  member.fullName,
                  style: const TextStyle(
                    color: AppColors.white,
                    fontWeight: FontWeight.w600,
                    fontSize: 14,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  'Kat ${apartment.floor} • Daire ${apartment.number}',
                  style: const TextStyle(color: AppColors.muted, fontSize: 12),
                ),
                const SizedBox(height: 3),
                Text(
                  '${member.relation} • ${member.phone}',
                  style: const TextStyle(color: AppColors.muted, fontSize: 11),
                ),
              ],
            ),
          ),
          IconButton(
            onPressed: () => _removeMember(member.id),
            icon: const Icon(
              Icons.delete_outline_rounded,
              color: Colors.redAccent,
            ),
            tooltip: 'Sakini sil',
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        foregroundColor: AppColors.white,
        elevation: 0,
        title: const Text(
          'Hane Yönetimi',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 10, 20, 28),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // İlerleme bilgisi
              Row(
                children: [
                  const Icon(
                    Icons.apartment_rounded,
                    color: AppColors.teal,
                    size: 20,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      widget.buildingName,
                      style: const TextStyle(
                        color: AppColors.muted,
                        fontSize: 13,
                      ),
                    ),
                  ),
                  const Text(
                    '5 / 5',
                    style: TextStyle(
                      color: AppColors.teal,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ],
              ),

              const SizedBox(height: 22),

              const Text(
                'Binadaki sakinleri ekleyin',
                style: TextStyle(
                  color: AppColors.white,
                  fontSize: 24,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 8),
              const Text(
                'Her sakini yaşadığı daireyle eşleştirin. '
                'Bu bilgiler acil durumlarda ekiplerin '
                'doğru kişilere ulaşmasına yardımcı olur.',
                style: TextStyle(
                  color: AppColors.muted,
                  fontSize: 13,
                  height: 1.5,
                ),
              ),

              const SizedBox(height: 22),

              // İstatistikler
              Row(
                children: [
                  Expanded(
                    child: _statCard(
                      Icons.home_work_outlined,
                      '${widget.apartments.length}',
                      'Daire',
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: _statCard(
                      Icons.people_outline_rounded,
                      '${_members.length}',
                      'Kayıtlı sakin',
                    ),
                  ),
                ],
              ),

              const SizedBox(height: 25),

              _sectionTitle(
                'Yeni sakin ekle',
                'Sakin bilgilerini ve dairesini belirtin.',
              ),

              const SizedBox(height: 15),

              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(18),
                  border:
                      Border.all(color: Colors.white.withValues(alpha: 0.06)),
                ),
                child: Form(
                  key: _formKey,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _buildInput(
                        label: 'Ad Soyad',
                        hint: 'Örn. Ahmet Yılmaz',
                        controller: _nameController,
                        validator: (value) {
                          if (value == null || value.trim().length < 3) {
                            return 'Geçerli bir ad soyad girin.';
                          }
                          return null;
                        },
                      ),
                      const SizedBox(height: 16),
                      _buildInput(
                        label: 'Telefon numarası',
                        hint: '05XX XXX XX XX',
                        controller: _phoneController,
                        keyboardType: TextInputType.phone,
                        validator: (value) {
                          if (value == null || value.trim().length < 10) {
                            return 'Geçerli bir telefon girin.';
                          }
                          return null;
                        },
                      ),
                      const SizedBox(height: 16),
                      const Text(
                        'Daire seçimi',
                        style: TextStyle(
                          color: AppColors.muted,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 8),
                      DropdownButtonFormField<String>(
                        initialValue: _selectedApartmentCode,
                        dropdownColor: AppColors.card,
                        style: const TextStyle(color: AppColors.white),
                        decoration: InputDecoration(
                          filled: true,
                          fillColor: AppColors.background,
                          border: OutlineInputBorder(
                            borderRadius: BorderRadius.circular(13),
                            borderSide: BorderSide.none,
                          ),
                        ),
                        hint: const Text(
                          'Daire seçin',
                          style: TextStyle(color: AppColors.muted),
                        ),
                        items: widget.apartments.map((item) {
                          return DropdownMenuItem<String>(
                            value: item.code,
                            child: Text(
                              'Kat ${item.floor} • Daire ${item.number}',
                            ),
                          );
                        }).toList(),
                        onChanged: (value) {
                          setState(() {
                            _selectedApartmentCode = value;
                          });
                        },
                      ),
                      const SizedBox(height: 16),
                      const Text(
                        'Yakınlık / rol',
                        style: TextStyle(
                          color: AppColors.muted,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 8),
                      DropdownButtonFormField<String>(
                        initialValue: _selectedRelation,
                        dropdownColor: AppColors.card,
                        style: const TextStyle(color: AppColors.white),
                        decoration: InputDecoration(
                          filled: true,
                          fillColor: AppColors.background,
                          border: OutlineInputBorder(
                            borderRadius: BorderRadius.circular(13),
                            borderSide: BorderSide.none,
                          ),
                        ),
                        items: _relations.map((relation) {
                          return DropdownMenuItem(
                            value: relation,
                            child: Text(relation),
                          );
                        }).toList(),
                        onChanged: (value) {
                          if (value != null) {
                            setState(() {
                              _selectedRelation = value;
                            });
                          }
                        },
                      ),
                      const SizedBox(height: 20),
                      SizedBox(
                        width: double.infinity,
                        height: 50,
                        child: ElevatedButton.icon(
                          onPressed:
                              widget.apartments.isEmpty ? null : _addMember,
                          icon: const Icon(Icons.person_add_alt_1),
                          label: const Text(
                            'Sakini listeye ekle',
                            style: TextStyle(fontWeight: FontWeight.bold),
                          ),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: AppColors.teal,
                            foregroundColor: Colors.white,
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(13),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),

              const SizedBox(height: 27),

              _sectionTitle(
                'Kayıtlı sakinler',
                'Eklediğiniz kişileri buradan kontrol edebilirsiniz.',
              ),

              const SizedBox(height: 14),

              if (_members.isEmpty)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(25),
                  decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: const Column(
                    children: [
                      Icon(
                        Icons.people_outline_rounded,
                        size: 38,
                        color: AppColors.muted,
                      ),
                      SizedBox(height: 10),
                      Text(
                        'Henüz sakin eklenmedi',
                        style: TextStyle(
                          color: AppColors.white,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      SizedBox(height: 5),
                      Text(
                        'İlk sakini yukarıdaki formdan ekleyin.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: AppColors.muted, fontSize: 12),
                      ),
                    ],
                  ),
                )
              else
                ..._members.map(_buildMemberCard),

              const SizedBox(height: 25),

              // Tamamlama
              SizedBox(
                width: double.infinity,
                height: 54,
                child: ElevatedButton(
                  onPressed: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => HouseholdSetupCompleteScreen(
                          buildingName: widget.buildingName,
                          apartments: List<ApartmentUnit>.from(
                            widget.apartments,
                          ),
                          residents: List<HouseholdMember>.from(_members),
                        ),
                      ),
                    );
                  },
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.teal,
                    foregroundColor: Colors.white,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(15),
                    ),
                  ),
                  child: const Text(
                    'Kurulumu tamamla',
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold),
                  ),
                ),
              ),

              const SizedBox(height: 12),

              const Text(
                'Not: Bu prototipte kayıtlar geçici olarak bellekte tutulur. '
                'Uygulama kapatıldığında kalıcı olarak saklanmaz.',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: AppColors.muted,
                  fontSize: 11,
                  height: 1.4,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _statCard(IconData icon, String value, String label) {
    return Container(
      padding: const EdgeInsets.all(15),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(15),
      ),
      child: Row(
        children: [
          Icon(icon, color: AppColors.teal, size: 24),
          const SizedBox(width: 10),
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                value,
                style: const TextStyle(
                  color: AppColors.white,
                  fontSize: 19,
                  fontWeight: FontWeight.bold,
                ),
              ),
              Text(
                label,
                style: const TextStyle(color: AppColors.muted, fontSize: 11),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class HouseholdSetupCompleteScreen extends StatelessWidget {
  final String buildingName;
  final List<ApartmentUnit> apartments;
  final List<HouseholdMember> residents;

  const HouseholdSetupCompleteScreen({
    super.key,
    required this.buildingName,
    required this.apartments,
    required this.residents,
  });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(25),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Container(
                  width: 90,
                  height: 90,
                  decoration: BoxDecoration(
                    color: AppColors.teal.withValues(alpha: 0.15),
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(
                    Icons.check_circle_outline_rounded,
                    color: AppColors.teal,
                    size: 55,
                  ),
                ),
                const SizedBox(height: 25),
                const Text(
                  'Kurulum tamamlandı!',
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    color: AppColors.white,
                    fontSize: 25,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 12),
                Text(
                  '$buildingName binası için temel kayıt adımları tamamlandı.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: AppColors.muted, height: 1.5),
                ),
                const SizedBox(height: 25),
                _summaryRow('Toplam daire', apartments.length.toString()),
                _summaryRow('Eklenen sakin', residents.length.toString()),
                const SizedBox(height: 30),
                SizedBox(
                  width: double.infinity,
                  height: 52,
                  child: ElevatedButton(
                    onPressed: () {
                      Navigator.pushAndRemoveUntil<void>(
                        context,
                        MaterialPageRoute(
                          builder: (_) => ManagerDashboardScreen(
                            buildingName: buildingName,
                            apartments: List<ApartmentUnit>.from(apartments),
                            residents: List<HouseholdMember>.from(residents),
                          ),
                        ),
                        (route) => false,
                      );
                    },
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.teal,
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(14),
                      ),
                    ),
                    child: const Text(
                      'Yönetici paneline geç',
                      style: TextStyle(fontWeight: FontWeight.bold),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _summaryRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 7),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: const TextStyle(color: AppColors.muted)),
          Text(
            value,
            style: const TextStyle(
              color: AppColors.white,
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }
}

class ManagerDashboardScreen extends StatelessWidget {
  final String buildingName;
  final List<ApartmentUnit> apartments;
  final List<HouseholdMember> residents;

  const ManagerDashboardScreen({
    super.key,
    required this.buildingName,
    required this.apartments,
    required this.residents,
  });

  @override
  Widget build(BuildContext context) {
    final apartmentCount = apartments.length;
    final registeredMembers = residents.length;
    final registeredApartmentCount =
        residents.map((resident) => resident.apartmentCode).toSet().length;
    final double percentage = apartmentCount == 0
        ? 0.0
        : (registeredApartmentCount / apartmentCount)
            .clamp(0.0, 1.0)
            .toDouble();

    return Scaffold(
      backgroundColor: AppColors.background,
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 30),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // HEADER
              Row(
                children: [
                  Container(
                    height: 45,
                    width: 45,
                    decoration: BoxDecoration(
                      color: AppColors.teal.withValues(alpha: 0.13),
                      borderRadius: BorderRadius.circular(14),
                    ),
                    child: const Icon(
                      Icons.shield_outlined,
                      color: AppColors.teal,
                      size: 26,
                    ),
                  ),
                  const SizedBox(width: 12),
                  const Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'BİNA KARTI',
                          style: TextStyle(
                            color: AppColors.teal,
                            fontSize: 11,
                            fontWeight: FontWeight.bold,
                            letterSpacing: 2,
                          ),
                        ),
                        SizedBox(height: 4),
                        Text(
                          'Yönetici Paneli',
                          style: TextStyle(
                            color: AppColors.white,
                            fontSize: 17,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    onPressed: () {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('Bildirim merkezi henüz bağlı değil.'),
                        ),
                      );
                    },
                    icon: const Icon(
                      Icons.notifications_none_rounded,
                      color: AppColors.white,
                      size: 26,
                    ),
                  ),
                ],
              ),

              const SizedBox(height: 30),

              // BUILDING INFORMATION
              Text(
                buildingName,
                style: const TextStyle(
                  color: AppColors.white,
                  fontSize: 24,
                  fontWeight: FontWeight.bold,
                ),
              ),

              const SizedBox(height: 6),

              const Row(
                children: [
                  Icon(
                    Icons.location_on_outlined,
                    color: AppColors.muted,
                    size: 15,
                  ),
                  SizedBox(width: 5),
                  Text(
                    'Bina yönetim merkezi',
                    style: TextStyle(color: AppColors.muted, fontSize: 12),
                  ),
                ],
              ),

              const SizedBox(height: 22),

              // REGISTRATION CARD
              Container(
                padding: const EdgeInsets.all(19),
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    colors: [
                      AppColors.card,
                      AppColors.teal.withValues(alpha: 0.13)
                    ],
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                  ),
                  borderRadius: BorderRadius.circular(20),
                  border:
                      Border.all(color: AppColors.teal.withValues(alpha: 0.2)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text(
                          'Bina kayıt durumu',
                          style: TextStyle(
                            color: AppColors.white,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                        _statusBadge('Aktif'),
                      ],
                    ),
                    const SizedBox(height: 18),
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          '$registeredApartmentCount',
                          style: const TextStyle(
                            color: AppColors.white,
                            fontSize: 36,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        Padding(
                          padding: const EdgeInsets.only(bottom: 6, left: 5),
                          child: Text(
                            '/ $apartmentCount daire',
                            style: const TextStyle(
                              color: AppColors.muted,
                              fontSize: 13,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(10),
                      child: LinearProgressIndicator(
                        value: percentage,
                        minHeight: 8,
                        backgroundColor: Colors.white12,
                        valueColor: const AlwaysStoppedAnimation(
                          AppColors.teal,
                        ),
                      ),
                    ),
                    const SizedBox(height: 10),
                    Text(
                      'En az bir sakini kaydedilmiş daire: '
                      '${(percentage * 100).round()}%',
                      style: const TextStyle(
                        color: AppColors.muted,
                        fontSize: 11,
                      ),
                    ),
                  ],
                ),
              ),

              const SizedBox(height: 22),

              // QUICK STATISTICS
              const Text(
                'Genel durum',
                style: TextStyle(
                  color: AppColors.white,
                  fontSize: 18,
                  fontWeight: FontWeight.bold,
                ),
              ),

              const SizedBox(height: 13),

              Row(
                children: [
                  Expanded(
                    child: _statCard(
                      Icons.people_outline,
                      '$registeredMembers',
                      'Kayıtlı sakin',
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: _statCard(
                      Icons.apartment_rounded,
                      '$apartmentCount',
                      'Toplam daire',
                    ),
                  ),
                ],
              ),

              const SizedBox(height: 28),

              const Text(
                'Yönetim araçları',
                style: TextStyle(
                  color: AppColors.white,
                  fontSize: 18,
                  fontWeight: FontWeight.bold,
                ),
              ),

              const SizedBox(height: 14),

              _menuCard(
                context,
                Icons.map_outlined,
                'Afet haritası',
                'Bina, çevre ve toplanma alanları',
                () {
                  _showMessage(context, 'Afet haritası');
                },
              ),

              _menuCard(
                context,
                Icons.people_alt_outlined,
                'Hane ve sakin yönetimi',
                'Sakinleri ve daireleri görüntüle',
                () => _openDataScreen(context, showCodes: false),
              ),

              _menuCard(
                context,
                Icons.key_outlined,
                'Daire katılım kodları',
                'Kodları görüntüle ve yenile',
                () => _openDataScreen(context, showCodes: true),
              ),

              _menuCard(
                context,
                Icons.campaign_outlined,
                'Duyurular',
                'Bina sakinlerine bilgilendirme gönder',
                () {
                  _showMessage(context, 'Duyurular');
                },
              ),

              _menuCard(
                context,
                Icons.assessment_outlined,
                'Afet durum raporu',
                'Sakin bildirimlerini ve durumları incele',
                () {
                  _showMessage(context, 'Afet raporu');
                },
              ),

              const SizedBox(height: 22),

              // EMERGENCY INFO
              Container(
                padding: const EdgeInsets.all(17),
                decoration: BoxDecoration(
                  color: AppColors.teal.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(16),
                  border:
                      Border.all(color: AppColors.teal.withValues(alpha: 0.2)),
                ),
                child: const Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      Icons.shield_outlined,
                      color: AppColors.teal,
                      size: 25,
                    ),
                    SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Afet koordinasyon sistemi',
                            style: TextStyle(
                              color: AppColors.white,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          SizedBox(height: 6),
                          Text(
                            'Afet anında sakinlerin durum '
                            'bildirimlerini takip edin. '
                            'Bilinmeyen veya doğrulanamayan '
                            'kişileri otomatik olarak güvende '
                            'kabul etmeyin.',
                            style: TextStyle(
                              color: AppColors.muted,
                              fontSize: 11,
                              height: 1.5,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _statusBadge(String text) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 6),
      decoration: BoxDecoration(
        color: AppColors.teal.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        text,
        style: const TextStyle(
          color: AppColors.teal,
          fontSize: 11,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }

  Widget _statCard(IconData icon, String value, String label) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(17),
        border: Border.all(color: Colors.white12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: AppColors.teal, size: 24),
          const SizedBox(height: 13),
          Text(
            value,
            style: const TextStyle(
              color: AppColors.white,
              fontSize: 25,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            label,
            style: const TextStyle(color: AppColors.muted, fontSize: 11),
          ),
        ],
      ),
    );
  }

  Widget _menuCard(
    BuildContext context,
    IconData icon,
    String title,
    String subtitle,
    VoidCallback onTap,
  ) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(16),
      child: Container(
        margin: const EdgeInsets.only(bottom: 11),
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: Colors.white10),
        ),
        child: Row(
          children: [
            Container(
              width: 45,
              height: 45,
              decoration: BoxDecoration(
                color: AppColors.teal.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(13),
              ),
              child: Icon(icon, color: AppColors.teal),
            ),
            const SizedBox(width: 13),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(
                      color: AppColors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  const SizedBox(height: 5),
                  Text(
                    subtitle,
                    style: const TextStyle(
                      color: AppColors.muted,
                      fontSize: 11,
                    ),
                  ),
                ],
              ),
            ),
            const Icon(Icons.chevron_right_rounded, color: AppColors.muted),
          ],
        ),
      ),
    );
  }

  void _openDataScreen(BuildContext context, {required bool showCodes}) {
    Navigator.push<void>(
      context,
      MaterialPageRoute(
        builder: (_) => ManagerBuildingDataScreen(
          buildingName: buildingName,
          apartments: apartments,
          residents: residents,
          showCodes: showCodes,
        ),
      ),
    );
  }

  void _showMessage(BuildContext context, String title) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('$title modülü sonraki aşamada bağlanacak.')),
    );
  }
}

class ManagerBuildingDataScreen extends StatelessWidget {
  final String buildingName;
  final List<ApartmentUnit> apartments;
  final List<HouseholdMember> residents;
  final bool showCodes;

  const ManagerBuildingDataScreen({
    super.key,
    required this.buildingName,
    required this.apartments,
    required this.residents,
    required this.showCodes,
  });

  @override
  Widget build(BuildContext context) {
    final sortedApartments = List<ApartmentUnit>.from(apartments)
      ..sort((a, b) {
        final floorOrder = a.floor.compareTo(b.floor);
        return floorOrder == 0 ? a.number.compareTo(b.number) : floorOrder;
      });

    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        foregroundColor: AppColors.white,
        title: Text(showCodes ? 'Daire katılım kodları' : 'Hane ve sakinler'),
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(18, 10, 18, 26),
        children: [
          Text(
            buildingName,
            style: const TextStyle(
              color: AppColors.white,
              fontSize: 21,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            showCodes
                ? 'Kodlar sadece bu uygulama oturumu boyunca kullanılabilir.'
                : '${residents.length} sakin · ${apartments.length} daire',
            style: const TextStyle(color: AppColors.muted, fontSize: 12),
          ),
          const SizedBox(height: 18),
          if (sortedApartments.isEmpty)
            const Padding(
              padding: EdgeInsets.all(20),
              child: Text(
                'Bu binada henüz daire kaydı yok.',
                style: TextStyle(color: AppColors.muted),
              ),
            )
          else
            ...sortedApartments.map((apartment) {
              final apartmentResidents = residents
                  .where((resident) => resident.apartmentCode == apartment.code)
                  .toList();
              return Container(
                margin: const EdgeInsets.only(bottom: 11),
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(15),
                  border: Border.all(color: Colors.white10),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        const Icon(
                          Icons.door_front_door_outlined,
                          color: AppColors.teal,
                          size: 20,
                        ),
                        const SizedBox(width: 9),
                        Expanded(
                          child: Text(
                            '${apartment.floor}. kat · ${apartment.number}. daire',
                            style: const TextStyle(
                              color: AppColors.white,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ),
                        Text(
                          '${apartmentResidents.length} kişi',
                          style: const TextStyle(
                            color: AppColors.muted,
                            fontSize: 11,
                          ),
                        ),
                      ],
                    ),
                    if (showCodes) ...[
                      const SizedBox(height: 11),
                      Row(
                        children: [
                          const Icon(
                            Icons.key_outlined,
                            color: AppColors.amber,
                            size: 18,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              apartment.code,
                              style: const TextStyle(
                                color: AppColors.white,
                                fontWeight: FontWeight.bold,
                                letterSpacing: 1.3,
                              ),
                            ),
                          ),
                          IconButton(
                            tooltip: 'Kodu kopyala',
                            onPressed: () {
                              Clipboard.setData(
                                ClipboardData(text: apartment.code),
                              );
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(
                                  content: Text('Daire kodu kopyalandı.'),
                                ),
                              );
                            },
                            icon: const Icon(
                              Icons.copy_rounded,
                              color: AppColors.teal,
                              size: 19,
                            ),
                          ),
                        ],
                      ),
                    ] else if (apartmentResidents.isEmpty)
                      const Padding(
                        padding: EdgeInsets.only(top: 10),
                        child: Text(
                          'Henüz sakin eklenmedi.',
                          style: TextStyle(
                            color: AppColors.muted,
                            fontSize: 11,
                          ),
                        ),
                      )
                    else
                      ...apartmentResidents.map(
                        (resident) => Padding(
                          padding: const EdgeInsets.only(top: 11),
                          child: Row(
                            children: [
                              const Icon(
                                Icons.person_outline_rounded,
                                color: AppColors.teal,
                                size: 18,
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  resident.fullName,
                                  style: const TextStyle(
                                    color: AppColors.white,
                                    fontSize: 12,
                                  ),
                                ),
                              ),
                              Text(
                                resident.relation,
                                style: const TextStyle(
                                  color: AppColors.muted,
                                  fontSize: 10,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
              );
            }),
          const SizedBox(height: 5),
          const Text(
            'Bu görünüm geçici kurulum verisini kullanır. Uygulama kapatılınca kayıtlar silinir.',
            textAlign: TextAlign.center,
            style: TextStyle(color: AppColors.muted, fontSize: 10, height: 1.4),
          ),
        ],
      ),
    );
  }
}

class ResidentAddress {
  final String id;
  final String type;
  String name;
  String details;

  ResidentAddress({
    required this.id,
    required this.type,
    required this.name,
    required this.details,
  });
}

class ResidentProfileUpdate {
  final String name;
  final String phone;
  final List<ResidentAddress> addresses;
  final String selectedAddressId;

  const ResidentProfileUpdate({
    required this.name,
    required this.phone,
    required this.addresses,
    required this.selectedAddressId,
  });
}

class ApartmentPerson {
  final String id;
  String name;
  String relation;
  String phone;
  String room;
  String direction;
  String checkInStatus;
  DateTime? checkInAt;

  ApartmentPerson({
    required this.id,
    required this.name,
    required this.relation,
    required this.phone,
    required this.room,
    required this.direction,
    this.checkInStatus = 'unknown',
    this.checkInAt,
  });
}

class ResidentProfileScreen extends StatefulWidget {
  final String name;
  final String phone;
  final List<ResidentAddress> addresses;
  final String selectedAddressId;

  const ResidentProfileScreen({
    super.key,
    required this.name,
    required this.phone,
    required this.addresses,
    required this.selectedAddressId,
  });

  @override
  State<ResidentProfileScreen> createState() => _ResidentProfileScreenState();
}

class _ResidentProfileScreenState extends State<ResidentProfileScreen> {
  late final TextEditingController _name;
  late final TextEditingController _phone;
  late List<ResidentAddress> _addresses;
  late String _selectedAddressId;

  @override
  void initState() {
    super.initState();
    _name = TextEditingController(
        text: widget.name == 'Adını ekle' ? '' : widget.name);
    _phone = TextEditingController(text: widget.phone);
    _addresses = widget.addresses
        .map((address) => ResidentAddress(
            id: address.id,
            type: address.type,
            name: address.name,
            details: address.details))
        .toList();
    _selectedAddressId = widget.selectedAddressId;
  }

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    super.dispose();
  }

  void _addAddress() {
    final nameController = TextEditingController();
    final detailsController = TextEditingController();
    var type = 'Yurt';
    showDialog<void>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (context, updateDialog) => AlertDialog(
          backgroundColor: AppColors.background,
          // Keep the form usable on short screens and while the keyboard is open.
          scrollable: true,
          title: const Text('İkinci adres ekle'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            DropdownButtonFormField<String>(
              initialValue: type,
              decoration: const InputDecoration(labelText: 'Adres türü'),
              items: const ['Yurt', 'İş', 'Diğer']
                  .map((item) =>
                      DropdownMenuItem(value: item, child: Text(item)))
                  .toList(),
              onChanged: (value) => updateDialog(() => type = value ?? type),
            ),
            const SizedBox(height: 9),
            TextField(
                controller: nameController,
                decoration: const InputDecoration(
                    labelText: 'Adres adı', hintText: 'Örn. Kampüs yurdu')),
            const SizedBox(height: 9),
            TextField(
                controller: detailsController,
                decoration: const InputDecoration(
                    labelText: 'Adres bilgisi',
                    hintText: 'İlçe, mahalle veya kısa tarif')),
          ]),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(dialogContext),
                child: const Text('Vazgeç')),
            FilledButton(
              onPressed: () {
                if (nameController.text.trim().isEmpty ||
                    detailsController.text.trim().isEmpty) {
                  ScaffoldMessenger.of(this.context).showSnackBar(
                    const SnackBar(
                        content: Text('Adres adı ve adres bilgisi gerekli.')),
                  );
                  return;
                }
                final address = ResidentAddress(
                  id: DateTime.now().microsecondsSinceEpoch.toString(),
                  type: type,
                  name: nameController.text.trim(),
                  details: detailsController.text.trim(),
                );
                setState(() {
                  _addresses.add(address);
                  _selectedAddressId = address.id;
                });
                Navigator.pop(dialogContext);
              },
              child: const Text('Adresi ekle'),
            ),
          ],
        ),
      ),
    ).whenComplete(() {
      nameController.dispose();
      detailsController.dispose();
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Profilim')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
          children: [
            Center(
              child: Container(
                width: 74,
                height: 74,
                decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(24)),
                child: const Icon(Icons.person_outline_rounded,
                    color: AppColors.espresso, size: 39),
              ),
            ),
            const SizedBox(height: 10),
            const Center(
                child: Text('Profil bilgilerin',
                    style: TextStyle(
                        color: AppColors.espresso,
                        fontSize: 22,
                        fontWeight: FontWeight.bold))),
            const SizedBox(height: 5),
            const Center(
                child: Text('Bilgilerini ve adreslerini buradan yönet.',
                    style: TextStyle(color: AppColors.muted, fontSize: 12))),
            const SizedBox(height: 20),
            _profileLabel('Ad soyad'),
            const SizedBox(height: 6),
            TextField(
                controller: _name,
                textCapitalization: TextCapitalization.words,
                decoration: const InputDecoration(
                    hintText: 'Adını gir',
                    filled: true,
                    fillColor: Colors.white,
                    prefixIcon: Icon(Icons.person_outline_rounded))),
            const SizedBox(height: 13),
            _profileLabel('Telefon · isteğe bağlı'),
            const SizedBox(height: 6),
            TextField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                decoration: const InputDecoration(
                    hintText: '05xx xxx xx xx',
                    filled: true,
                    fillColor: Colors.white,
                    prefixIcon: Icon(Icons.phone_outlined))),
            const SizedBox(height: 22),
            Row(children: [
              const Expanded(
                  child: Text('Adreslerim',
                      style: TextStyle(
                          color: AppColors.espresso,
                          fontSize: 17,
                          fontWeight: FontWeight.bold))),
              TextButton.icon(
                  onPressed: _addAddress,
                  icon: const Icon(Icons.add_rounded, size: 18),
                  label: const Text('Adres ekle')),
            ]),
            ..._addresses.map((address) {
              final selected = address.id == _selectedAddressId;
              return Container(
                margin: const EdgeInsets.only(bottom: 9),
                decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(
                        color: selected
                            ? AppColors.signal
                            : const Color(0xFFD8D0C3))),
                child: ListTile(
                  onTap: () => setState(() => _selectedAddressId = address.id),
                  leading: Icon(
                      address.type == 'Yurt'
                          ? Icons.school_outlined
                          : address.type == 'İş'
                              ? Icons.work_outline_rounded
                              : address.type == 'Diğer'
                                  ? Icons.place_outlined
                                  : Icons.home_outlined,
                      color: AppColors.signal),
                  title: Text(address.name,
                      style: const TextStyle(
                          color: AppColors.espresso,
                          fontWeight: FontWeight.bold)),
                  subtitle: Text(address.details,
                      style: const TextStyle(color: AppColors.muted)),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                    Icon(selected
                        ? Icons.check_circle_rounded
                        : Icons.circle_outlined),
                    if (address.id != 'home')
                      IconButton(
                        tooltip: 'Adresi kaldır',
                        onPressed: () => setState(() {
                          _addresses.remove(address);
                          if (_selectedAddressId == address.id) {
                            _selectedAddressId = _addresses.first.id;
                          }
                        }),
                        icon: const Icon(Icons.delete_outline_rounded,
                            color: AppColors.missing),
                      ),
                  ]),
                ),
              );
            }),
            if (_addresses.length == 1)
              const Padding(
                padding: EdgeInsets.only(top: 3),
                child: Text(
                    'Yalnızca ev adresin var. Yurt veya başka bir adres eklersen ana sayfada konumlar arasında geçiş yapabilirsin.',
                    style: TextStyle(
                        color: AppColors.muted, fontSize: 11, height: 1.4)),
              ),
            const SizedBox(height: 22),
            SizedBox(
              height: 52,
              child: FilledButton(
                onPressed: () => Navigator.pop(
                  context,
                  ResidentProfileUpdate(
                    name: _name.text.trim().isEmpty
                        ? 'Adını ekle'
                        : _name.text.trim(),
                    phone: _phone.text.trim(),
                    addresses: _addresses,
                    selectedAddressId: _selectedAddressId,
                  ),
                ),
                style: FilledButton.styleFrom(
                    backgroundColor: AppColors.espresso,
                    foregroundColor: Colors.white),
                child: const Text('Profili kaydet'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _profileLabel(String text) => Text(text,
      style: const TextStyle(
          color: AppColors.espresso, fontWeight: FontWeight.w600));
}

class ApartmentPeopleScreen extends StatefulWidget {
  final List<ApartmentPerson> people;
  final List<String> rooms;
  const ApartmentPeopleScreen({
    super.key,
    required this.people,
    this.rooms = const [],
  });

  @override
  State<ApartmentPeopleScreen> createState() => _ApartmentPeopleScreenState();
}

class _ApartmentPeopleScreenState extends State<ApartmentPeopleScreen> {
  final _name = TextEditingController();
  final _phone = TextEditingController();
  late List<ApartmentPerson> _people;
  String _relation = 'Aile üyesi';
  String _room = 'Yatak odası';
  String _direction = 'Belirtilmedi';

  List<String> get _availableRooms => widget.rooms.isEmpty
      ? const ['Yatak odası', 'Salon', 'Diğer', 'Belirtilmedi']
      : [...widget.rooms, 'Belirtilmedi'];

  @override
  void initState() {
    super.initState();
    _people = List<ApartmentPerson>.from(widget.people);
    _room = _availableRooms.first;
  }

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    super.dispose();
  }

  void _addPerson() {
    if (_name.text.trim().length < 2) {
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Kişinin adını gir.')));
      return;
    }
    setState(() {
      _people.add(ApartmentPerson(
        id: DateTime.now().microsecondsSinceEpoch.toString(),
        name: _name.text.trim(),
        relation: _relation,
        phone: _phone.text.trim(),
        room: _room,
        direction: _direction,
      ));
      _name.clear();
      _phone.clear();
      _relation = 'Aile üyesi';
      _room = _availableRooms.first;
      _direction = 'Belirtilmedi';
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Dairedeki kişiler'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context, _people),
              child: const Text('Kaydet')),
        ],
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 10, 20, 25),
          children: [
            const Text('Daireye kişi ekle',
                style: TextStyle(
                    color: AppColors.espresso,
                    fontSize: 24,
                    fontWeight: FontWeight.w800)),
            const SizedBox(height: 5),
            const Text(
                'Aynı dairede yaşayan kişileri ve ihtiyaç halinde bulunmalarına yardımcı olacak oda bilgisini ekle.',
                style: TextStyle(
                    color: AppColors.muted, fontSize: 12, height: 1.45)),
            const SizedBox(height: 16),
            Container(
              padding: const EdgeInsets.all(15),
              decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: const Color(0xFFD8D0C3))),
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _peopleLabel('Ad soyad'),
                    const SizedBox(height: 6),
                    TextField(
                        controller: _name,
                        textCapitalization: TextCapitalization.words,
                        decoration: const InputDecoration(
                            hintText: 'Kişinin adını yaz',
                            filled: true,
                            fillColor: Colors.white,
                            prefixIcon: Icon(Icons.person_outline_rounded))),
                    const SizedBox(height: 12),
                    _peopleLabel('Yakınlık'),
                    const SizedBox(height: 6),
                    DropdownButtonFormField<String>(
                      initialValue: _relation,
                      decoration: const InputDecoration(
                          filled: true, fillColor: Colors.white),
                      items: const [
                        'Aile üyesi',
                        'Bebek / çocuk',
                        'Ev arkadaşı',
                        'Kiracı',
                        'Diğer',
                      ]
                          .map((value) => DropdownMenuItem(
                              value: value, child: Text(value)))
                          .toList(),
                      onChanged: (value) =>
                          setState(() => _relation = value ?? _relation),
                    ),
                    const SizedBox(height: 12),
                    _peopleLabel('Oda'),
                    const SizedBox(height: 6),
                    DropdownButtonFormField<String>(
                      decoration: const InputDecoration(
                          filled: true, fillColor: Colors.white),
                      initialValue: _availableRooms.contains(_room)
                          ? _room
                          : _availableRooms.first,
                      items: _availableRooms
                          .map((value) => DropdownMenuItem(
                              value: value, child: Text(value)))
                          .toList(),
                      onChanged: (value) =>
                          setState(() => _room = value ?? _room),
                    ),
                    const SizedBox(height: 12),
                    _peopleLabel('Odanın yönü'),
                    const SizedBox(height: 6),
                    DropdownButtonFormField<String>(
                      initialValue: _direction,
                      decoration: const InputDecoration(
                          filled: true, fillColor: Colors.white),
                      items: const [
                        'Belirtilmedi',
                        'Sokak',
                        'Bahçe',
                        'Kuzey',
                        'Güney',
                        'Doğu',
                        'Batı',
                      ]
                          .map((value) => DropdownMenuItem(
                              value: value, child: Text(value)))
                          .toList(),
                      onChanged: (value) =>
                          setState(() => _direction = value ?? _direction),
                    ),
                    const SizedBox(height: 12),
                    _peopleLabel('Telefon · isteğe bağlı'),
                    const SizedBox(height: 6),
                    TextField(
                        controller: _phone,
                        keyboardType: TextInputType.phone,
                        decoration: const InputDecoration(
                            hintText: '05xx xxx xx xx',
                            filled: true,
                            fillColor: Colors.white,
                            prefixIcon: Icon(Icons.phone_outlined))),
                    const SizedBox(height: 14),
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton.icon(
                        onPressed: _addPerson,
                        icon: const Icon(Icons.person_add_alt_1_rounded),
                        label: const Text('Kişiyi daireye ekle'),
                        style: FilledButton.styleFrom(
                            backgroundColor: AppColors.espresso,
                            foregroundColor: Colors.white),
                      ),
                    ),
                  ]),
            ),
            const SizedBox(height: 19),
            Text('Eklenen kişiler (${_people.length})',
                style: const TextStyle(
                    color: AppColors.espresso,
                    fontSize: 17,
                    fontWeight: FontWeight.bold)),
            const SizedBox(height: 9),
            if (_people.isEmpty)
              Container(
                padding: const EdgeInsets.all(15),
                decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(13)),
                child: const Text('Henüz kişi eklenmedi.',
                    style: TextStyle(color: AppColors.muted)),
              ),
            ..._people.map((person) => Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  decoration: BoxDecoration(
                      color: AppColors.card,
                      borderRadius: BorderRadius.circular(13)),
                  child: ListTile(
                    leading: const CircleAvatar(
                        backgroundColor: AppColors.background,
                        child: Icon(Icons.person_outline_rounded,
                            color: AppColors.espresso)),
                    title: Text(person.name,
                        style: const TextStyle(
                            color: AppColors.espresso,
                            fontWeight: FontWeight.bold)),
                    subtitle: Text(
                        '${person.relation} · ${person.room} · ${person.direction}${person.phone.isEmpty ? '' : ' · ${person.phone}'}',
                        style: const TextStyle(
                            color: AppColors.muted, fontSize: 11)),
                    trailing: IconButton(
                      tooltip: 'Kişiyi kaldır',
                      onPressed: () => setState(() =>
                          _people.removeWhere((item) => item.id == person.id)),
                      icon: const Icon(Icons.delete_outline_rounded,
                          color: AppColors.missing),
                    ),
                  ),
                )),
          ],
        ),
      ),
    );
  }

  Widget _peopleLabel(String label) => Text(label,
      style: const TextStyle(
          color: AppColors.espresso, fontWeight: FontWeight.w600));
}

// EKRAN 7 — SAKİN ANA SAYFASI
class HouseholdRoom {
  String id;
  String name;
  IconData icon;
  int cell;
  String direction;

  HouseholdRoom({
    required this.id,
    required this.name,
    required this.icon,
    required this.cell,
    this.direction = 'Belirtilmedi',
  });

  HouseholdRoom copy() => HouseholdRoom(
      id: id, name: name, icon: icon, cell: cell, direction: direction);
}

class HouseholdSketchResult {
  final List<ApartmentPerson> people;
  final List<HouseholdRoom> rooms;
  const HouseholdSketchResult(this.people, this.rooms);
}

class HouseholdSketchScreen extends StatefulWidget {
  final List<ApartmentPerson> people;
  final List<HouseholdRoom> rooms;
  const HouseholdSketchScreen({
    super.key,
    required this.people,
    this.rooms = const [],
  });

  @override
  State<HouseholdSketchScreen> createState() => _HouseholdSketchScreenState();
}

class _HouseholdSketchScreenState extends State<HouseholdSketchScreen> {
  late List<ApartmentPerson> _people;
  late List<HouseholdRoom> _rooms;
  String? _selectedRoomId;

  HouseholdRoom? get _selectedRoom =>
      _rooms.where((room) => room.id == _selectedRoomId).firstOrNull;

  @override
  void initState() {
    super.initState();
    _people = List<ApartmentPerson>.from(widget.people);
    _rooms = widget.rooms.map((room) => room.copy()).toList();
    if (_rooms.isEmpty) {
      _rooms = [
        HouseholdRoom(
            id: 'bed1',
            name: 'Yatak odası 1',
            icon: Icons.bed_outlined,
            cell: 0,
            direction: 'Arka taraf'),
        HouseholdRoom(
            id: 'bath', name: 'Banyo', icon: Icons.bathtub_outlined, cell: 1),
        HouseholdRoom(
            id: 'kitchen',
            name: 'Mutfak',
            icon: Icons.soup_kitchen_outlined,
            cell: 2),
        HouseholdRoom(
            id: 'living', name: 'Salon', icon: Icons.weekend_outlined, cell: 3),
        HouseholdRoom(
            id: 'bed2',
            name: 'Yatak odası 2',
            icon: Icons.bed_outlined,
            cell: 4),
      ];
    }
    _selectedRoomId = _rooms.first.id;
  }

  Future<void> _editPeople() async {
    final result = await Navigator.push<List<ApartmentPerson>>(
      context,
      MaterialPageRoute(
          builder: (_) => ApartmentPeopleScreen(
                people: _people,
                rooms: _rooms.map((room) => room.name).toList(),
              )),
    );
    if (result != null && mounted) setState(() => _people = result);
  }

  Future<void> _addRoom() async {
    if (_rooms.length >= 20) {
      ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Krokide en fazla 20 oda olabilir.')));
      return;
    }
    final choices = <(String, IconData)>[
      ('Yatak odası', Icons.bed_outlined),
      ('Salon', Icons.weekend_outlined),
      ('Mutfak', Icons.soup_kitchen_outlined),
      ('Banyo', Icons.bathtub_outlined),
      ('Antre', Icons.door_front_door_outlined),
      ('Balkon', Icons.balcony_outlined),
      ('Çocuk odası', Icons.toys_outlined),
      ('Diğer oda', Icons.meeting_room_outlined),
    ];
    final choice = await showModalBottomSheet<(String, IconData)>(
      context: context,
      backgroundColor: AppColors.background,
      showDragHandle: true,
      builder: (context) => SafeArea(
          child: ListView(shrinkWrap: true, children: [
        const Padding(
            padding: EdgeInsets.fromLTRB(20, 4, 20, 8),
            child: Text('Oda türü seç',
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold))),
        for (final item in choices)
          ListTile(
              leading: Icon(item.$2, color: AppColors.signal),
              title: Text(item.$1),
              onTap: () => Navigator.pop(context, item)),
      ])),
    );
    if (choice == null || !mounted) return;
    final freeCell = _rooms.length;
    final sameNameCount =
        _rooms.where((room) => room.name.startsWith(choice.$1)).length;
    final roomName =
        sameNameCount == 0 ? choice.$1 : '${choice.$1} ${sameNameCount + 1}';
    setState(() {
      final room = HouseholdRoom(
        id: DateTime.now().microsecondsSinceEpoch.toString(),
        name: roomName,
        icon: choice.$2,
        cell: freeCell,
      );
      _rooms.add(room);
      _selectedRoomId = room.id;
    });
  }

  void _moveRoom(int dx, int dy) {
    final room = _selectedRoom;
    if (room == null) return;
    final currentCell = room.cell;
    final row = currentCell ~/ 3;
    final column = currentCell % 3;
    final nextRow = row + dy;
    final nextColumn = column + dx;
    if (nextRow < 0 || nextColumn < 0 || nextColumn > 2) return;
    if (dx != 0 && nextRow != row) return;
    final nextCell = nextRow * 3 + nextColumn;
    if (nextCell >= _rooms.length) return;
    setState(() {
      final occupant = _rooms.where((other) => other.cell == nextCell).first;
      occupant.cell = currentCell;
      room.cell = nextCell;
    });
  }

  void _removeSelectedRoom() {
    final room = _selectedRoom;
    if (room == null) return;
    setState(() {
      for (final person
          in _people.where((person) => person.room == room.name)) {
        person.room = 'Belirtilmedi';
      }
      _rooms.removeWhere((item) => item.id == room.id);
      _rooms.sort((a, b) => a.cell.compareTo(b.cell));
      for (var index = 0; index < _rooms.length; index++) {
        _rooms[index].cell = index;
      }
      _selectedRoomId = _rooms.isEmpty ? null : _rooms.first.id;
    });
  }

  @override
  Widget build(BuildContext context) {
    final selectedRoom = _selectedRoom;
    final assigned = selectedRoom == null
        ? <ApartmentPerson>[]
        : _people.where((p) => p.room == selectedRoom.name).toList();
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        leading: IconButton(
            onPressed: () => Navigator.pop(context),
            icon: const Icon(Icons.arrow_back_rounded)),
        title: const Text('HANENİN KROKİSİ',
            style: TextStyle(
                fontSize: 14, fontWeight: FontWeight.bold, letterSpacing: .6)),
        actions: [
          TextButton.icon(
              onPressed: _editPeople,
              icon: const Icon(Icons.edit_outlined, size: 17),
              label: const Text('Düzenle'))
        ],
      ),
      body: SafeArea(
        child: Column(children: [
          Expanded(
              child: ListView(
                  padding: const EdgeInsets.fromLTRB(18, 10, 18, 12),
                  children: [
                Text('Dairenin oda yerleşimi',
                    style: const TextStyle(
                        color: AppColors.espresso,
                        fontSize: 21,
                        fontWeight: FontWeight.w800)),
                const SizedBox(height: 3),
                Text(
                    '${_rooms.length} oda alanı · odaları planına göre ekle ve taşı',
                    style:
                        const TextStyle(color: AppColors.muted, fontSize: 11)),
                const SizedBox(height: 12),
                Row(children: const [
                  Expanded(child: Divider(color: AppColors.safe)),
                  Padding(
                      padding: EdgeInsets.symmetric(horizontal: 9),
                      child: Text('↑ ARKA TARAF · BAHÇE',
                          style:
                              TextStyle(fontSize: 10, color: AppColors.muted))),
                  Expanded(child: Divider(color: AppColors.safe))
                ]),
                const SizedBox(height: 8),
                GridView.builder(
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  itemCount: _rooms.length + 1,
                  gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                      crossAxisCount: 3,
                      mainAxisSpacing: 7,
                      crossAxisSpacing: 7,
                      childAspectRatio: 1.15),
                  itemBuilder: (_, index) {
                    if (index == _rooms.length) {
                      return InkWell(
                        onTap: _addRoom,
                        borderRadius: BorderRadius.circular(12),
                        child: Container(
                          decoration: BoxDecoration(
                            color: AppColors.background,
                            border: Border.all(color: const Color(0xFFD1C8B9)),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: const Column(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                Icon(Icons.add,
                                    color: AppColors.signal, size: 20),
                                SizedBox(height: 4),
                                Text('Oda ekle',
                                    style: TextStyle(
                                        fontSize: 10, color: AppColors.muted))
                              ]),
                        ),
                      );
                    }
                    final room =
                        _rooms.firstWhere((item) => item.cell == index);
                    final active = room.id == _selectedRoomId;
                    final roomPeople =
                        _people.where((p) => p.room == room.name).length;
                    return InkWell(
                      onTap: () => setState(() => _selectedRoomId = room.id),
                      borderRadius: BorderRadius.circular(12),
                      child: Container(
                        padding: const EdgeInsets.all(8),
                        decoration: BoxDecoration(
                            color:
                                active ? AppColors.card : AppColors.background,
                            border: Border.all(
                                color: active
                                    ? AppColors.espresso
                                    : const Color(0xFFD1C8B9),
                                width: active ? 2 : 1),
                            borderRadius: BorderRadius.circular(12)),
                        child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(room.icon,
                                  color: AppColors.espresso, size: 20),
                              const SizedBox(height: 5),
                              Text(room.name,
                                  textAlign: TextAlign.center,
                                  style: const TextStyle(
                                      fontSize: 11,
                                      fontWeight: FontWeight.w600)),
                              if (roomPeople > 0)
                                Text('$roomPeople kişi',
                                    style: const TextStyle(
                                        fontSize: 9, color: AppColors.muted))
                            ]),
                      ),
                    );
                  },
                ),
                const SizedBox(height: 8),
                Row(children: const [
                  Expanded(child: Divider(color: Color(0xFFD8B64B))),
                  Padding(
                      padding: EdgeInsets.symmetric(horizontal: 9),
                      child: Text('↓ SOKAK TARAFI',
                          style:
                              TextStyle(fontSize: 10, color: AppColors.muted))),
                  Expanded(child: Divider(color: Color(0xFFD8B64B)))
                ]),
                const SizedBox(height: 12),
                Container(
                    padding: const EdgeInsets.all(13),
                    decoration: BoxDecoration(
                        color: AppColors.card,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: const Color(0xFFD1C8B9))),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(children: [
                            Expanded(
                                child: Text(selectedRoom?.name ?? 'Oda seç',
                                    style: const TextStyle(
                                        fontWeight: FontWeight.bold,
                                        fontSize: 15))),
                            Container(
                                padding: const EdgeInsets.symmetric(
                                    horizontal: 8, vertical: 4),
                                decoration: BoxDecoration(
                                    color: const Color(0xFFFFDCCB),
                                    borderRadius: BorderRadius.circular(12)),
                                child: const Text('seçili',
                                    style: TextStyle(
                                        fontSize: 10, color: AppColors.signal)))
                          ]),
                          if (selectedRoom != null) ...[
                            const SizedBox(height: 5),
                            Row(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  IconButton(
                                      onPressed: () => _moveRoom(0, -1),
                                      tooltip: 'Yukarı taşı',
                                      icon: const Icon(
                                          Icons.keyboard_arrow_up_rounded)),
                                ]),
                            Row(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  IconButton(
                                      onPressed: () => _moveRoom(-1, 0),
                                      tooltip: 'Sola taşı',
                                      icon: const Icon(
                                          Icons.keyboard_arrow_left_rounded)),
                                  const Padding(
                                      padding:
                                          EdgeInsets.symmetric(horizontal: 8),
                                      child: Text('Krokide taşı',
                                          style: TextStyle(
                                              color: AppColors.muted,
                                              fontSize: 10))),
                                  IconButton(
                                      onPressed: () => _moveRoom(1, 0),
                                      tooltip: 'Sağa taşı',
                                      icon: const Icon(
                                          Icons.keyboard_arrow_right_rounded)),
                                ]),
                            Row(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  IconButton(
                                      onPressed: () => _moveRoom(0, 1),
                                      tooltip: 'Aşağı taşı',
                                      icon: const Icon(
                                          Icons.keyboard_arrow_down_rounded)),
                                ]),
                            Align(
                                alignment: Alignment.centerRight,
                                child: TextButton.icon(
                                    onPressed: _removeSelectedRoom,
                                    icon: const Icon(
                                        Icons.delete_outline_rounded,
                                        size: 16),
                                    label: const Text('Odayı kaldır'))),
                            const SizedBox(height: 5),
                            Wrap(
                                spacing: 7,
                                children: ['Sokak tarafı', 'Arka taraf']
                                    .map((d) => ChoiceChip(
                                        label: Text(d),
                                        selected: selectedRoom.direction == d,
                                        onSelected: (_) => setState(
                                            () => selectedRoom.direction = d),
                                        selectedColor: const Color(0xFFFFDCCB),
                                        labelStyle:
                                            const TextStyle(fontSize: 11)))
                                    .toList()),
                            const SizedBox(height: 7),
                            Wrap(spacing: 6, runSpacing: 4, children: [
                              for (final p in assigned)
                                Chip(
                                    label: Text(p.name,
                                        style: const TextStyle(fontSize: 11))),
                              ActionChip(
                                  avatar: const Icon(Icons.add, size: 15),
                                  label: const Text('Kişi ekle',
                                      style: TextStyle(fontSize: 11)),
                                  onPressed: _editPeople)
                            ]),
                          ],
                        ])),
                const SizedBox(height: 14),
                Row(children: [
                  const Expanded(
                      child: Text('Hanedekiler',
                          style: TextStyle(
                              fontWeight: FontWeight.bold, fontSize: 16))),
                  TextButton.icon(
                      onPressed: _editPeople,
                      icon: const Icon(Icons.add, size: 17),
                      label: const Text('Kişi ekle'))
                ]),
                if (_people.isEmpty)
                  const Text(
                      'Henüz kişi eklenmedi. Kişileri ekleyip odalara yerleştirebilirsin.',
                      style: TextStyle(color: AppColors.muted, fontSize: 12))
                else
                  Wrap(
                      spacing: 8,
                      runSpacing: 5,
                      children: _people
                          .map((p) => Chip(
                              avatar: CircleAvatar(
                                  backgroundColor: AppColors.card,
                                  child: Text(
                                      p.name.characters.first.toUpperCase(),
                                      style: const TextStyle(fontSize: 10))),
                              label: Text('${p.name} · ${p.room}',
                                  style: const TextStyle(fontSize: 10))))
                          .toList()),
                const SizedBox(height: 10),
                Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                        color: AppColors.card,
                        borderRadius: BorderRadius.circular(12)),
                    child: const Row(children: [
                      Icon(Icons.key_outlined, color: AppColors.espresso),
                      SizedBox(width: 8),
                      Expanded(
                          child: Text(
                              'Ailen bu daire koduyla katılır: SKR4-3K7Q',
                              style: TextStyle(
                                  fontSize: 12, fontWeight: FontWeight.w600))),
                      Icon(Icons.share_outlined, color: AppColors.espresso)
                    ])),
              ])),
          Padding(
              padding: const EdgeInsets.fromLTRB(18, 5, 18, 12),
              child: SizedBox(
                  width: double.infinity,
                  height: 50,
                  child: FilledButton(
                      onPressed: () => Navigator.pop(
                          context,
                          HouseholdSketchResult(
                              List<ApartmentPerson>.from(_people),
                              _rooms.map((room) => room.copy()).toList())),
                      child: const Text('Kaydet')))),
        ]),
      ),
    );
  }
}

class ResidentHomeScreen extends StatefulWidget {
  const ResidentHomeScreen({super.key});

  @override
  State<ResidentHomeScreen> createState() => _ResidentHomeScreenState();
}

class _ResidentHomeScreenState extends State<ResidentHomeScreen> {
  String _residentName = 'Adını ekle';
  String _phone = '';
  final List<ResidentAddress> _addresses = [
    ResidentAddress(id: 'home', name: 'Ev', type: 'Ev', details: 'Ana adres'),
  ];
  String _selectedAddressId = 'home';
  final List<ApartmentPerson> _people = [];
  final List<HouseholdRoom> _householdRooms = [];
  int _selectedTab = 0;

  Future<void> _openCheckIn() async {
    setState(() => _selectedTab = 1);
    await Navigator.push<void>(
      context,
      MaterialPageRoute(
          builder: (_) => ResidentCheckInScreen(
              currentAddress: _selectedAddress.name, household: _people)),
    );
    if (mounted) setState(() => _selectedTab = 0);
  }

  ResidentAddress get _selectedAddress =>
      _addresses.firstWhere((address) => address.id == _selectedAddressId,
          orElse: () => _addresses.first);

  Future<void> _openProfile() async {
    setState(() => _selectedTab = 3);
    final update = await Navigator.push<ResidentProfileUpdate>(
      context,
      MaterialPageRoute(
        builder: (_) => ResidentProfileScreen(
          name: _residentName,
          phone: _phone,
          addresses: List<ResidentAddress>.from(_addresses),
          selectedAddressId: _selectedAddressId,
        ),
      ),
    );
    if (!mounted) return;
    if (update != null) {
      setState(() {
        _residentName = update.name;
        _phone = update.phone;
        _addresses
          ..clear()
          ..addAll(update.addresses);
        _selectedAddressId = update.selectedAddressId;
      });
    }
    setState(() => _selectedTab = 0);
  }

  Future<void> _openApartmentPeople() async {
    final updated = await Navigator.push<HouseholdSketchResult>(
      context,
      MaterialPageRoute(
        builder: (_) => HouseholdSketchScreen(
          people: List<ApartmentPerson>.from(_people),
          rooms: _householdRooms.map((room) => room.copy()).toList(),
        ),
      ),
    );
    if (updated != null && mounted) {
      setState(() {
        _people
          ..clear()
          ..addAll(updated.people);
        _householdRooms
          ..clear()
          ..addAll(updated.rooms.map((room) => room.copy()));
      });
    }
  }

  Future<void> _openBuildings() async {
    setState(() => _selectedTab = 2);
    await Navigator.push<void>(
      context,
      MaterialPageRoute(builder: (_) => const MyBuildingsScreen()),
    );
    if (mounted) setState(() => _selectedTab = 0);
  }

  @override
  Widget build(BuildContext context) {
    const registeredApartments = 11;
    const totalApartments = 12;
    const registeredResidents = 46;
    const readiness = 0.75;

    return Scaffold(
      backgroundColor: AppColors.background,
      body: SafeArea(
        child: CustomScrollView(
          slivers: [
            SliverPadding(
              padding: const EdgeInsets.fromLTRB(20, 16, 20, 22),
              sliver: SliverList(
                delegate: SliverChildListDelegate([
                  Row(children: [
                    Expanded(
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                          Text(
                              _residentName == 'Adını ekle'
                                  ? 'Merhaba'
                                  : 'Merhaba, $_residentName',
                              style: const TextStyle(
                                  color: AppColors.muted, fontSize: 13)),
                          const Text('Bina Kartı',
                              style: TextStyle(
                                  color: AppColors.espresso,
                                  fontSize: 27,
                                  fontWeight: FontWeight.w800)),
                        ])),
                    IconButton.filledTonal(
                        onPressed: () {},
                        icon: const Icon(Icons.notifications_none_rounded),
                        tooltip: 'Bildirimler'),
                  ]),
                  const SizedBox(height: 22),
                  _sectionHeading('Bu gece neredesin?', 'Son durumunu bildir'),
                  const SizedBox(height: 10),
                  _addressSelector(),
                  const SizedBox(height: 22),
                  _readinessCard(readiness),
                  const SizedBox(height: 14),
                  _sixMonthCheckCard(),
                  const SizedBox(height: 14),
                  _buildingCard(
                    registeredApartments,
                    totalApartments,
                    registeredResidents,
                  ),
                  const SizedBox(height: 14),
                  _householdCard(),
                  const SizedBox(height: 14),
                  _emergencyCard(),
                  const SizedBox(height: 18),
                  const Center(
                    child: Text(
                      'Örnek arayüz verileri · Henüz hesabına bağlı değil',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: AppColors.muted, fontSize: 10),
                    ),
                  ),
                ]),
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: NavigationBar(
        height: 68,
        backgroundColor: AppColors.card,
        indicatorColor: AppColors.teal.withValues(alpha: 0.18),
        selectedIndex: _selectedTab,
        onDestinationSelected: (index) {
          if (index == 1) {
            _openCheckIn();
          } else if (index == 2) {
            _openBuildings();
          } else if (index == 3) {
            _openProfile();
          }
        },
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.home_outlined),
            selectedIcon: Icon(Icons.home_rounded),
            label: 'Ana sayfa',
          ),
          NavigationDestination(
            icon: Icon(Icons.fact_check_outlined),
            label: 'Yoklama',
          ),
          NavigationDestination(
            icon: Icon(Icons.apartment_outlined),
            label: 'Binalarım',
          ),
          NavigationDestination(
            icon: Icon(Icons.person_outline_rounded),
            label: 'Profil',
          ),
        ],
      ),
    );
  }

  Widget _sectionHeading(String title, String subtitle) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(
            color: AppColors.espresso,
            fontSize: 17,
            fontWeight: FontWeight.bold,
          ),
        ),
        const SizedBox(height: 4),
        Text(
          subtitle,
          style: const TextStyle(color: AppColors.muted, fontSize: 12),
        ),
      ],
    );
  }

  Widget _addressSelector() {
    if (_addresses.length == 1) {
      final address = _addresses.single;
      return Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(15),
          border: Border.all(color: const Color(0xFFD8D0C3)),
        ),
        child: Row(children: [
          Icon(_addressIcon(address.type), color: AppColors.signal, size: 23),
          const SizedBox(width: 10),
          Expanded(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                Text('Bu gece: ${address.name}',
                    style: const TextStyle(
                        color: AppColors.espresso,
                        fontWeight: FontWeight.bold,
                        fontSize: 13)),
                const SizedBox(height: 3),
                Text(address.details,
                    style:
                        const TextStyle(color: AppColors.muted, fontSize: 11),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis),
              ])),
          TextButton(
            onPressed: _openProfile,
            child: const Text('Adres ekle',
                style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
          ),
        ]),
      );
    }
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(15),
          border: Border.all(color: const Color(0xFFD8D0C3))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(
            spacing: 8,
            runSpacing: 8,
            children: _addresses.map((address) {
              final selected = _selectedAddressId == address.id;
              return SizedBox(
                  width: (_addresses.length == 2 ? 150 : 135),
                  child: InkWell(
                    borderRadius: BorderRadius.circular(12),
                    onTap: () =>
                        setState(() => _selectedAddressId = address.id),
                    child: Container(
                        height: 78,
                        padding: const EdgeInsets.all(9),
                        decoration: BoxDecoration(
                            color: selected
                                ? AppColors.background
                                : const Color(0xFFE6E0D4),
                            border: Border.all(
                                color: selected
                                    ? AppColors.espresso
                                    : Colors.transparent,
                                width: 2),
                            borderRadius: BorderRadius.circular(12)),
                        child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(_addressIcon(address.type),
                                  color: AppColors.signal, size: 20),
                              const SizedBox(height: 3),
                              Text('${address.type} · ${address.name}',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  textAlign: TextAlign.center,
                                  style: const TextStyle(
                                      color: AppColors.espresso,
                                      fontWeight: FontWeight.bold,
                                      fontSize: 11)),
                              Text(selected ? 'Şu an burada' : address.details,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                      color: AppColors.muted, fontSize: 9))
                            ])),
                  ));
            }).toList()),
        Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
                onPressed: _openProfile,
                icon: const Icon(Icons.add, size: 16),
                label: const Text('Adres ekle'))),
      ]),
    );
  }

  IconData _addressIcon(String type) {
    switch (type) {
      case 'Yurt':
        return Icons.school_outlined;
      case 'İş':
        return Icons.work_outline_rounded;
      case 'Diğer':
        return Icons.place_outlined;
      default:
        return Icons.home_outlined;
    }
  }

  Widget _readinessCard(double readiness) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white10),
      ),
      child: Row(
        children: [
          SizedBox(
            width: 70,
            height: 70,
            child: Stack(
              alignment: Alignment.center,
              children: [
                SizedBox.expand(
                  child: CircularProgressIndicator(
                    value: readiness,
                    strokeWidth: 7,
                    backgroundColor: const Color(0xFFD8D0C3),
                    color: AppColors.signal,
                    strokeCap: StrokeCap.round,
                  ),
                ),
                Text(
                  '3/4',
                  style: const TextStyle(
                    color: AppColors.espresso,
                    fontWeight: FontWeight.bold,
                    fontSize: 14,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 16),
          const Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'hazır',
                  style: TextStyle(
                    color: AppColors.white,
                    fontSize: 15,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                SizedBox(height: 6),
                Text(
                  '✓  Hane krokisi\n✓  Ailem katıldı\n✓  Tatbikat · 12 Ekim\n◌  6 aylık kontrol bekliyor',
                  style: TextStyle(
                    color: AppColors.muted,
                    fontSize: 11,
                    height: 1.45,
                  ),
                ),
              ],
            ),
          ),
          const Icon(Icons.chevron_right_rounded, color: AppColors.muted),
        ],
      ),
    );
  }

  Widget _sixMonthCheckCard() {
    return Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
            color: AppColors.espresso, borderRadius: BorderRadius.circular(15)),
        child: Row(children: [
          const Expanded(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                Text('Yönetici 6 aylık kontrol istedi',
                    style: TextStyle(
                        color: AppColors.background,
                        fontWeight: FontWeight.bold,
                        fontSize: 13)),
                SizedBox(height: 4),
                Text('Odalar ve kişiler hâlâ doğru mu?',
                    style: TextStyle(color: Color(0xFFD8CFC3), fontSize: 11))
              ])),
          FilledButton.tonal(
              onPressed: _openApartmentPeople, child: const Text('Kontrol et'))
        ]));
  }

  Widget _buildingCard(int registered, int total, int residents) {
    final percent = total == 0 ? 0 : (registered * 100 / total).round();
    return _homeCard(
      leading: Icons.apartment_rounded,
      title: 'Binam',
      subtitle: '$registered/$total daire kayıtlı · $residents kişi',
      trailing: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Text(
            '$percent%',
            style: const TextStyle(
              color: AppColors.signal,
              fontWeight: FontWeight.bold,
              fontSize: 17,
            ),
          ),
          const Text(
            'kayıtlı',
            style: TextStyle(color: AppColors.muted, fontSize: 9),
          ),
        ],
      ),
    );
  }

  Widget _householdCard() {
    return InkWell(
      borderRadius: BorderRadius.circular(16),
      onTap: _openApartmentPeople,
      child: Container(
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: Colors.white10),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(
                    color: AppColors.teal.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: const Icon(
                    Icons.groups_2_outlined,
                    color: AppColors.teal,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Hanem',
                        style: TextStyle(
                          color: AppColors.white,
                          fontSize: 13,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      SizedBox(height: 4),
                      Text(
                        _people.isEmpty
                            ? 'Krokiyi ve hane üyelerini düzenle'
                            : '${_people.length} kişi · Haneyi düzenle',
                        style: const TextStyle(
                            color: AppColors.muted, fontSize: 10),
                      ),
                    ],
                  ),
                ),
                const Icon(Icons.chevron_right_rounded, color: AppColors.muted),
              ],
            ),
            const SizedBox(height: 13),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(11),
              decoration: BoxDecoration(
                color: AppColors.background,
                borderRadius: BorderRadius.circular(12),
              ),
              child: const Row(
                children: [
                  Icon(
                    Icons.bedroom_parent_outlined,
                    size: 17,
                    color: AppColors.teal,
                  ),
                  SizedBox(width: 7),
                  Expanded(
                    child: Text(
                      '3. kat kuzey · 2+1',
                      style: TextStyle(color: AppColors.muted, fontSize: 10),
                    ),
                  ),
                  Icon(Icons.weekend_outlined,
                      size: 17, color: AppColors.signal),
                  SizedBox(width: 7),
                  Expanded(
                    child: Text(
                      'Yatak odası 1 · arka',
                      style: TextStyle(color: AppColors.muted, fontSize: 10),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _emergencyCard() {
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [AppColors.espresso, AppColors.card],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(19),
        border: Border.all(color: AppColors.teal.withValues(alpha: 0.28)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(
            Icons.health_and_safety_outlined,
            color: AppColors.teal,
            size: 27,
          ),
          const SizedBox(height: 12),
          const Text(
            'Deprem anında ne yapacağım?',
            style: TextStyle(
              color: AppColors.white,
              fontSize: 16,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 6),
          const Text(
            'Durumunu bildirerek yakınlarının ve yöneticinin bilgi almasına yardımcı ol.',
            style: TextStyle(
              color: AppColors.muted,
              fontSize: 12,
              height: 1.45,
            ),
          ),
          const SizedBox(height: 15),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: () => Navigator.push<void>(
                context,
                MaterialPageRoute(builder: (_) => const EarthquakeModeScreen()),
              ),
              icon: const Icon(Icons.campaign_outlined),
              label: const Text('Deprem modunu dene'),
              style: FilledButton.styleFrom(
                backgroundColor: AppColors.teal,
                foregroundColor: AppColors.background,
                padding: const EdgeInsets.symmetric(vertical: 13),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(13),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _homeCard({
    required IconData leading,
    required String title,
    required String subtitle,
    required Widget trailing,
  }) {
    return Container(
      padding: const EdgeInsets.all(15),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white10),
      ),
      child: Row(
        children: [
          Container(
            width: 42,
            height: 42,
            decoration: BoxDecoration(
              color: AppColors.teal.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(leading, color: AppColors.teal, size: 22),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(
                    color: AppColors.white,
                    fontSize: 13,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  subtitle,
                  style: const TextStyle(
                    color: AppColors.muted,
                    fontSize: 10,
                    height: 1.4,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          trailing,
        ],
      ),
    );
  }
}

// DEPREM MODU — ACİL DURUM YOKLAMASI
class EarthquakeModeScreen extends StatefulWidget {
  const EarthquakeModeScreen({super.key});

  /// Ekran açıkken bildirim / izleyici ikinci bir kopya açmasın.
  static bool isOpen = false;

  @override
  State<EarthquakeModeScreen> createState() => _EarthquakeModeScreenState();
}

/// Afet modu: binada yoklama sürerken kişi durumunu bildirir.
/// Sunucuya bağlıysa cevap POST /v1/buildings/{id}/check-ins ile gider; "Konumumla gönder"
/// açıksa o anki konum da eklenir. Sunucu / aktif olay yoksa ekran demo olduğunu söyler.
class _EarthquakeModeScreenState extends State<EarthquakeModeScreen> {
  String? _response; // safe | needs_help | not_in_building
  DateTime? _respondedAt;
  bool _sending = false;
  bool _delivered = false;
  bool _withLocation = true;
  bool _locationSent = false;
  String? _error;
  final _note = TextEditingController();
  String? _pendingId; // aynı cevabın tekrar gönderiminde aynı kimlik (iki kez sayılmaz)
  String? _pendingStatus;

  ActiveRollcall? get _rc => RollcallWatcher.instance.active.value;

  @override
  void initState() {
    super.initState();
    EarthquakeModeScreen.isOpen = true;
    RollcallWatcher.instance.active.addListener(_onActive);
    HapticFeedback.heavyImpact();
  }

  void _onActive() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    EarthquakeModeScreen.isOpen = false;
    RollcallWatcher.instance.active.removeListener(_onActive);
    _note.dispose();
    super.dispose();
  }

  String _newId() {
    final r = Random.secure();
    final b = List<int>.generate(16, (_) => r.nextInt(256));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    final h = b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();
    return '${h.substring(0, 8)}-${h.substring(8, 12)}-${h.substring(12, 16)}-'
        '${h.substring(16, 20)}-${h.substring(20)}';
  }

  Future<void> _respond(String status) async {
    final rc = _rc;
    setState(() {
      _response = status;
      _respondedAt = DateTime.now();
      _delivered = false;
      _error = null;
    });
    if (rc == null) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('Aktif yoklama yok ya da sunucuya bağlı değilsin: '
            'durumun yalnızca bu ekranda işaretlendi (demo).'),
        behavior: SnackBarBehavior.floating,
      ));
      return;
    }
    if (_pendingStatus != status) {
      _pendingId = _newId();
      _pendingStatus = status;
    }
    setState(() => _sending = true);
    GeoFix? fix;
    if (_withLocation) {
      try {
        fix = await currentFix();
      } on GeoError catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(
              content: Text('${e.message} Konumsuz gönderiliyor.')));
        }
      }
    }
    try {
      await ApiClient.instance.submitCheckIn(
        id: _pendingId!,
        buildingId: rc.buildingId,
        memberId: rc.memberId,
        status: status,
        note: status == 'needs_help' ? _note.text.trim() : null,
        latitude: fix?.latitude,
        longitude: fix?.longitude,
        accuracyM: fix?.accuracyM,
      );
      if (!mounted) return;
      setState(() {
        _delivered = true;
        _locationSent = fix != null;
        _pendingStatus = null; // sonraki değişiklik yeni bildirimdir
      });
    } on ApiOffline {
      if (mounted) setState(() => _error = 'Sunucuya ulaşılamadı. Tekrar dene.');
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    const ink = AppColors.espresso;
    const paper = AppColors.background;
    const orange = AppColors.signal;
    final rc = _rc;
    final banner = rc == null
        ? 'Aktif yoklama görünmüyor. (Sunucuya bağlı değilsen bu ekran demodur.)'
        : rc.kind == 'drill'
            ? 'TATBİKAT · ${rc.buildingName}'
            : rc.simulated
                ? 'DEMO DEPREM (simülasyon) · ${rc.buildingName}'
                : 'DEPREM YOKLAMASI · ${rc.buildingName}';
    return Scaffold(
      backgroundColor: paper,
      appBar: AppBar(
        backgroundColor: AppColors.help,
        foregroundColor: Colors.white,
        title: const Text('Afet modu', style: TextStyle(fontWeight: FontWeight.bold)),
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 14, 20, 30),
          children: [
            Container(
              padding: const EdgeInsets.all(18),
              decoration: BoxDecoration(
                color: const Color(0xFFFFE9DE),
                borderRadius: BorderRadius.circular(18),
                border: Border.all(color: orange.withValues(alpha: .24)),
              ),
              child: Row(children: [
                const Icon(Icons.campaign_rounded, color: orange, size: 30),
                const SizedBox(width: 13),
                Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                      Text(banner,
                          style: const TextStyle(
                              color: orange,
                              fontSize: 11,
                              fontWeight: FontWeight.bold,
                              letterSpacing: 1)),
                      const SizedBox(height: 5),
                      const Text('Güvenli bir yere geçince durumunu bildir.',
                          style: TextStyle(
                              color: ink,
                              fontSize: 14,
                              fontWeight: FontWeight.w600,
                              height: 1.4)),
                    ])),
              ]),
            ),
            const SizedBox(height: 20),
            const Text('İyi misin?',
                style: TextStyle(
                    color: ink,
                    fontSize: 29,
                    fontWeight: FontWeight.w800,
                    letterSpacing: -.6)),
            const SizedBox(height: 7),
            const Text(
                'Yanıtın bina yoklamasına eklenir. Mümkünse önce güvenli bir alana geç.',
                style: TextStyle(color: Color(0xFF75695F), fontSize: 14, height: 1.5)),
            const SizedBox(height: 12),
            Container(
              decoration: BoxDecoration(
                  color: Colors.white, borderRadius: BorderRadius.circular(14)),
              child: SwitchListTile(
                value: _withLocation,
                onChanged: (v) => setState(() => _withLocation = v),
                title: const Text('Konumumla gönder',
                    style: TextStyle(fontWeight: FontWeight.bold, color: ink)),
                subtitle: const Text(
                    'Bildirim anındaki konumun yöneticinin / ekibin haritasında görünür. '
                    'Yardım istersen yakındaki komşular da yerini isimsiz görür. '
                    'Kapalıysa binanın konumu kullanılır.',
                    style: TextStyle(fontSize: 12)),
                secondary: const Icon(Icons.my_location_rounded, color: orange),
              ),
            ),
            const SizedBox(height: 14),
            _emergencyChoice(
                status: 'safe',
                value: 'Güvendeyim',
                subtitle: 'Şu an güvendeyim, acil yardıma ihtiyacım yok.',
                icon: Icons.check_circle_rounded,
                color: AppColors.safe,
                ink: ink),
            const SizedBox(height: 12),
            _emergencyChoice(
                status: 'needs_help',
                value: 'Tehlikedeyim · yardım lazım',
                subtitle: 'Bir ekip üyesinin bana ulaşması gerekiyor.',
                icon: Icons.sos_rounded,
                color: AppColors.help,
                ink: ink),
            const SizedBox(height: 8),
            TextField(
              controller: _note,
              maxLength: 280,
              minLines: 1,
              maxLines: 3,
              decoration: const InputDecoration(
                  filled: true,
                  fillColor: Colors.white,
                  hintText: 'Yardım lazımsa kısa not (isteğe bağlı): örn. bacağım sıkıştı'),
            ),
            const SizedBox(height: 4),
            _emergencyChoice(
                status: 'not_in_building',
                value: 'Binada değilim',
                subtitle: 'Şu anda bu binada bulunmuyorum.',
                icon: Icons.directions_walk_rounded,
                color: AppColors.unknown,
                ink: ink),
            if (_response != null) ...[
              const SizedBox(height: 18),
              _deliveryState(ink),
            ],
            const SizedBox(height: 14),
            OutlinedButton.icon(
              onPressed: () => Navigator.push<void>(context,
                  MaterialPageRoute(builder: (_) => const NearbyHelpMapScreen())),
              icon: const Icon(Icons.volunteer_activism_rounded),
              label: const Text('Yakında yardım isteyenler'),
              style: OutlinedButton.styleFrom(
                  foregroundColor: ink,
                  minimumSize: const Size.fromHeight(52),
                  side: BorderSide(color: ink.withValues(alpha: .4))),
            ),
            const SizedBox(height: 18),
            const Text(
                'Bu ekran gerçek deprem algılamasıyla açılmaz: binada yoklama başlatılınca açılır.',
                textAlign: TextAlign.center,
                style: TextStyle(color: Color(0xFF82776C), fontSize: 11, height: 1.5)),
          ],
        ),
      ),
    );
  }

  Widget _deliveryState(Color ink) {
    final t = _respondedAt!;
    final hm = '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
    final (Color bg, IconData icon, String text) = _sending
        ? (const Color(0xFFF1E9DA), Icons.sync_rounded, 'Gönderiliyor…')
        : _error != null
            ? (const Color(0xFFFFE4E0), Icons.error_outline_rounded, _error!)
            : _delivered
                ? (
                    const Color(0xFFE2F1E5),
                    Icons.cloud_done_rounded,
                    'Sunucuya iletildi · $hm${_locationSent ? ' · konumla' : ''}'
                  )
                : (const Color(0xFFF1E9DA), Icons.info_outline_rounded,
                    'Yalnızca bu ekranda işaretlendi (demo) · $hm');
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(14)),
      child: Row(children: [
        Icon(icon, color: ink),
        const SizedBox(width: 10),
        Expanded(
            child: Text(text, style: TextStyle(color: ink, fontWeight: FontWeight.w600))),
        if (_error != null)
          TextButton(onPressed: () => _respond(_response!), child: const Text('Tekrar')),
      ]),
    );
  }

  Widget _emergencyChoice(
      {required String status,
      required String value,
      required String subtitle,
      required IconData icon,
      required Color color,
      required Color ink}) {
    final selected = _response == status;
    return Material(
      color: selected ? color.withValues(alpha: .09) : Colors.white,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: _sending ? null : () => _respond(status),
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              border: Border.all(
                  color: selected ? color : const Color(0xFFDED6C9),
                  width: selected ? 1.7 : 1)),
          child: Row(children: [
            Icon(icon, color: color, size: 30),
            const SizedBox(width: 13),
            Expanded(
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                  Text(value,
                      style: TextStyle(
                          color: ink, fontSize: 16, fontWeight: FontWeight.bold)),
                  const SizedBox(height: 4),
                  Text(subtitle,
                      style: const TextStyle(
                          color: Color(0xFF75695F), fontSize: 12, height: 1.4))
                ])),
            Icon(selected ? Icons.check_circle : Icons.chevron_right_rounded,
                color: color),
          ]),
        ),
      ),
    );
  }
}

// EKRAN 8 — SAKİN YOKLAMA
class BuildingStatusEntry {
  final int floor;
  final int apartment;
  String status;
  DateTime? updatedAt;
  bool reportedByMe;
  final List<BuildingResidentStatus> residents;

  BuildingStatusEntry({
    required this.floor,
    required this.apartment,
    required this.status,
    required this.residents,
    this.updatedAt,
    this.reportedByMe = false,
  });
}

class BuildingResidentStatus {
  final String name;
  final String room;
  final String directStatus;
  String? neighborObservation;
  DateTime? observedAt;

  BuildingResidentStatus({
    required this.name,
    required this.room,
    required this.directStatus,
    this.neighborObservation,
    this.observedAt,
  });
}

class DemoBuildingStatusStore {
  static final List<BuildingStatusEntry> entries = [
    _unit(1, 1, 'safe', ['Ece Yılmaz', 'Can Yılmaz']),
    _unit(1, 2, 'unknown', ['Mert Kaya', 'Duru Kaya']),
    _unit(2, 3, 'help', ['Zeynep Demir', 'Ali Demir', 'Ada Demir']),
    _unit(2, 4, 'unknown', ['Sakin 4A']),
    _unit(3, 5, 'probable', ['Deniz Arslan', 'Eylül Arslan']),
    _unit(3, 6, 'unknown', ['Sakin 6A', 'Sakin 6B']),
    _unit(4, 7, 'not_here', ['Sakin 7A']),
    _unit(4, 8, 'safe', ['Sakin 8A', 'Sakin 8B']),
    _unit(5, 9, 'unknown', ['Sakin 9A', 'Sakin 9B']),
    _unit(5, 10, 'safe', ['Sakin 10A']),
    _unit(6, 11, 'unknown', ['Sakin 11A', 'Sakin 11B']),
  ];

  static BuildingStatusEntry _unit(
      int floor, int apartment, String status, List<String> names) {
    return BuildingStatusEntry(
      floor: floor,
      apartment: apartment,
      status: status,
      residents: [
        for (var i = 0; i < names.length; i++)
          BuildingResidentStatus(
            name: names[i],
            room: i == 0
                ? 'Salon tarafı'
                : (i == 1 ? 'Yatak odası' : 'Diğer oda'),
            directStatus:
                status == 'safe' || status == 'help' || status == 'not_here'
                    ? status
                    : 'unknown',
            neighborObservation: status == 'probable' && i == 0 ? 'seen' : null,
          ),
      ],
    );
  }
}

class ResidentCheckInScreen extends StatefulWidget {
  final String currentAddress;
  final List<ApartmentPerson> household;
  const ResidentCheckInScreen({
    super.key,
    this.currentAddress = 'Ev',
    this.household = const [],
  });

  @override
  State<ResidentCheckInScreen> createState() => _ResidentCheckInScreenState();
}

class _ResidentCheckInScreenState extends State<ResidentCheckInScreen> {
  final _detailsController = TextEditingController();
  String? _selectedStatus;
  String? _submittedStatus;
  DateTime? _submittedAt;
  int? _selectedFloor;
  late final List<BuildingStatusEntry> _buildingStatuses;

  @override
  void initState() {
    super.initState();
    _buildingStatuses = DemoBuildingStatusStore.entries;
  }

  @override
  void dispose() {
    _detailsController.dispose();
    super.dispose();
  }

  void _submitCheckIn() {
    if (_selectedStatus == null) {
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Lütfen durumunu seç.')));
      return;
    }

    final now = DateTime.now();
    setState(() {
      _submittedStatus = _selectedStatus;
      _submittedAt = now;
      for (final person in widget.household) {
        if (person.checkInStatus != 'unknown') person.checkInAt ??= now;
      }
    });

    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Durumun ve hane bildirimin demo panosuna işlendi.'),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        foregroundColor: AppColors.white,
        title: const Text(
          'Yoklama',
          style: TextStyle(fontWeight: FontWeight.bold, fontSize: 17),
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 28),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 54,
                height: 54,
                decoration: BoxDecoration(
                  color: AppColors.teal.withValues(alpha: 0.13),
                  borderRadius: BorderRadius.circular(16),
                ),
                child: const Icon(
                  Icons.health_and_safety_outlined,
                  color: AppColors.teal,
                  size: 29,
                ),
              ),
              const SizedBox(height: 18),
              const Text(
                'Şu an nasılsın?',
                style: TextStyle(
                  color: AppColors.white,
                  fontSize: 25,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 7),
              const Text(
                'Durumunu seç. Bu bilgi, yakınlarının ve bina yöneticisinin sana ulaşmasına yardımcı olur.',
                style: TextStyle(
                  color: AppColors.muted,
                  fontSize: 13,
                  height: 1.5,
                ),
              ),
              const SizedBox(height: 20),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: AppColors.card,
                  borderRadius: BorderRadius.circular(15),
                  border: Border.all(color: Colors.white10),
                ),
                child: Row(
                  children: [
                    const Icon(
                      Icons.location_on_outlined,
                      color: AppColors.teal,
                      size: 21,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Bu gece için seçimin: ${widget.currentAddress}',
                        style: const TextStyle(
                          color: AppColors.white,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    const Text(
                      'Örnek',
                      style: TextStyle(color: AppColors.muted, fontSize: 10),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 22),
              _statusChoice(
                value: 'safe',
                title: 'Güvendeyim',
                subtitle: 'Şu anda iyiyim ve acil yardıma ihtiyacım yok.',
                icon: Icons.check_circle_outline_rounded,
                color: AppColors.safe,
              ),
              const SizedBox(height: 11),
              _statusChoice(
                value: 'need_help',
                title: 'Yardıma ihtiyacım var',
                subtitle:
                    'Bir ekip üyesinin benimle iletişime geçmesi gerekiyor.',
                icon: Icons.sos_outlined,
                color: AppColors.help,
              ),
              const SizedBox(height: 11),
              _statusChoice(
                value: 'not_in_building',
                title: 'Binada değilim',
                subtitle: 'Şu anda bu binada bulunmuyorum.',
                icon: Icons.directions_walk_outlined,
                color: AppColors.unknown,
              ),
              if (_selectedStatus == 'need_help') ...[
                const SizedBox(height: 16),
                const Text(
                  'Ek bilgi (isteğe bağlı)',
                  style: TextStyle(
                    color: AppColors.white,
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _detailsController,
                  maxLines: 3,
                  style: const TextStyle(color: AppColors.white, fontSize: 13),
                  decoration: InputDecoration(
                    hintText: 'Konumun veya ihtiyacın hakkında kısa bilgi yaz.',
                    hintStyle: const TextStyle(
                      color: AppColors.muted,
                      fontSize: 12,
                    ),
                    filled: true,
                    fillColor: AppColors.card,
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(13),
                      borderSide: BorderSide.none,
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 20),
              SizedBox(
                width: double.infinity,
                height: 54,
                child: FilledButton.icon(
                  onPressed: _submitCheckIn,
                  icon: const Icon(Icons.send_rounded),
                  label: const Text(
                    'Durumumu bildir',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                  style: FilledButton.styleFrom(
                    backgroundColor: AppColors.teal,
                    foregroundColor: AppColors.background,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(14),
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 16),
              if (_submittedStatus != null)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: AppColors.teal.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(
                        color: AppColors.teal.withValues(alpha: 0.25)),
                  ),
                  child: Text(
                    'Son demo bildirimin: ${_statusLabel(_submittedStatus!)} · ${_submittedAt!.hour.toString().padLeft(2, '0')}:${_submittedAt!.minute.toString().padLeft(2, '0')}',
                    style: const TextStyle(
                      color: AppColors.white,
                      fontSize: 12,
                    ),
                  ),
                ),
              const SizedBox(height: 22),
              const Text(
                'Hane üyelerim',
                style: TextStyle(
                    color: AppColors.espresso,
                    fontSize: 19,
                    fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 5),
              const Text(
                'Telefonu olmayan bebekler ve aile üyeleri için durumu sen bildirebilirsin.',
                style: TextStyle(
                    color: AppColors.muted, fontSize: 12, height: 1.4),
              ),
              const SizedBox(height: 10),
              if (widget.household.isEmpty)
                Container(
                  padding: const EdgeInsets.all(13),
                  decoration: BoxDecoration(
                      color: AppColors.card,
                      borderRadius: BorderRadius.circular(13)),
                  child: const Text(
                      'Önce “Hanem” ekranından birlikte yaşadığın kişileri ekle.',
                      style: TextStyle(color: AppColors.muted, fontSize: 12)),
                )
              else
                ...widget.household.map(_householdStatusCard),
              const SizedBox(height: 22),
              Row(children: [
                const Expanded(
                    child: Text('Binadaki durumlar',
                        style: TextStyle(
                            color: AppColors.espresso,
                            fontSize: 19,
                            fontWeight: FontWeight.bold))),
                Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    decoration: BoxDecoration(
                        color: const Color(0xFFFFE9DE),
                        borderRadius: BorderRadius.circular(20)),
                    child: const Text('DEMO',
                        style: TextStyle(
                            color: AppColors.signal,
                            fontSize: 9,
                            fontWeight: FontWeight.bold))),
              ]),
              const SizedBox(height: 5),
              const Text(
                  'Komşuların bildirimlerini gör; gördüğün kişiyi “Muhtemelen güvende” olarak işaretle.',
                  style: TextStyle(
                      color: AppColors.muted, fontSize: 12, height: 1.4)),
              const SizedBox(height: 10),
              _buildingStatusSummary(),
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(11),
                decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: const Color(0xFFD8D0C3))),
                child: Row(children: [
                  const Icon(Icons.home_work_outlined,
                      color: AppColors.espresso, size: 19),
                  const SizedBox(width: 8),
                  Expanded(
                      child: Text('Senin dairen · ${widget.currentAddress}',
                          style: const TextStyle(
                              color: AppColors.espresso,
                              fontWeight: FontWeight.w600,
                              fontSize: 11))),
                  Text(
                      _submittedStatus == null
                          ? 'Henüz bildirmedin'
                          : _statusLabel(_submittedStatus!),
                      style: TextStyle(
                          color: _submittedStatus == null
                              ? AppColors.muted
                              : _statusColor(_submittedStatus!),
                          fontSize: 10,
                          fontWeight: FontWeight.bold)),
                ]),
              ),
              const SizedBox(height: 10),
              Wrap(spacing: 6, runSpacing: 6, children: [
                FilterChip(
                    label: const Text('Tüm katlar'),
                    selected: _selectedFloor == null,
                    onSelected: (_) => setState(() => _selectedFloor = null)),
                for (var floor = 1; floor <= 6; floor++)
                  FilterChip(
                      label: Text('$floor. kat'),
                      selected: _selectedFloor == floor,
                      onSelected: (_) =>
                          setState(() => _selectedFloor = floor)),
              ]),
              const SizedBox(height: 8),
              GridView.builder(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: _buildingStatuses
                    .where((entry) =>
                        _selectedFloor == null || entry.floor == _selectedFloor)
                    .length,
                gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                    crossAxisCount: 2,
                    crossAxisSpacing: 8,
                    mainAxisSpacing: 8,
                    mainAxisExtent: 138),
                itemBuilder: (context, index) {
                  final visible = _buildingStatuses
                      .where((entry) =>
                          _selectedFloor == null ||
                          entry.floor == _selectedFloor)
                      .toList();
                  return _neighborStatusCard(visible[index]);
                },
              ),
              const SizedBox(height: 17),
              const Text(
                'Yanıt gelmemesi kişinin enkaz altında olduğunu kanıtlamaz. “Muhtemelen güvende” komşu beyanıdır; resmî ekip teyidi değildir. Bu demo verileri sunucuya gönderilmez.',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: AppColors.muted,
                  fontSize: 11,
                  height: 1.5,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  String _statusLabel(String value) {
    switch (value) {
      case 'safe':
        return 'Güvendeyim';
      case 'probable':
        return 'Muhtemelen güvende';
      case 'need_help':
      case 'help':
        return 'Yardıma ihtiyacım var';
      case 'not_in_building':
      case 'not_here':
        return 'Binada değilim';
      default:
        return 'Haber yok';
    }
  }

  Color _statusColor(String status) {
    switch (status) {
      case 'safe':
        return AppColors.safe;
      case 'probable':
        return const Color(0xFF3FB950);
      case 'help':
      case 'need_help':
        return AppColors.help;
      case 'not_here':
      case 'not_in_building':
        return AppColors.unknown;
      default:
        return AppColors.missing;
    }
  }

  Widget _householdStatusCard(ApartmentPerson person) {
    final color = _statusColor(person.checkInStatus);
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(13),
          border: Border.all(color: const Color(0xFFD8D0C3))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          CircleAvatar(
              backgroundColor: AppColors.background,
              child: Text(
                  person.name.isEmpty
                      ? '?'
                      : person.name.characters.first.toUpperCase(),
                  style: const TextStyle(
                      color: AppColors.espresso, fontWeight: FontWeight.bold))),
          const SizedBox(width: 9),
          Expanded(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                Text(person.name,
                    style: const TextStyle(
                        color: AppColors.espresso,
                        fontWeight: FontWeight.bold)),
                Text('${person.relation} · ${person.room}',
                    style:
                        const TextStyle(color: AppColors.muted, fontSize: 10))
              ])),
          if (person.phone.trim().isEmpty)
            const Icon(Icons.phone_disabled_outlined,
                color: AppColors.unknown, size: 18),
        ]),
        if (person.phone.trim().isEmpty)
          const Padding(
              padding: EdgeInsets.only(left: 48, top: 2),
              child: Text('Telefonu yok · bildirimi sen yapıyorsun',
                  style: TextStyle(color: AppColors.unknown, fontSize: 10))),
        const SizedBox(height: 8),
        Wrap(spacing: 4, runSpacing: 4, children: [
          _personStatusChip(person, 'safe', 'Güvende'),
          _personStatusChip(person, 'help', 'Yardım lazım'),
          _personStatusChip(person, 'not_here', 'Dışarıda'),
          _personStatusChip(person, 'unknown', 'Haber yok'),
        ]),
        const SizedBox(height: 3),
        Text(
            'Durum: ${_statusLabel(person.checkInStatus)}${person.checkInAt == null ? '' : ' · ${person.checkInAt!.hour.toString().padLeft(2, '0')}:${person.checkInAt!.minute.toString().padLeft(2, '0')}'}',
            style: TextStyle(
                color: color, fontSize: 10, fontWeight: FontWeight.w600)),
      ]),
    );
  }

  Widget _personStatusChip(
      ApartmentPerson person, String status, String label) {
    final selected = person.checkInStatus == status;
    final color = _statusColor(status);
    return ChoiceChip(
      visualDensity: VisualDensity.compact,
      label: Text(label,
          style: TextStyle(
              fontSize: 10,
              color: selected ? Colors.white : AppColors.espresso)),
      selected: selected,
      selectedColor: color,
      backgroundColor: AppColors.background,
      onSelected: (_) => setState(() {
        person.checkInStatus = status;
        person.checkInAt = DateTime.now();
      }),
    );
  }

  Widget _buildingStatusSummary() {
    final counts = <String, int>{
      'safe': 0,
      'probable': 0,
      'help': 0,
      'not_here': 0,
      'unknown': 0
    };
    for (final entry in _buildingStatuses) {
      final key = counts.containsKey(entry.status) ? entry.status : 'unknown';
      counts[key] = counts[key]! + 1;
    }
    return Wrap(spacing: 6, runSpacing: 6, children: [
      _summaryPill('Güvende', counts['safe']!, AppColors.safe),
      _summaryPill('Muhtemel', counts['probable']!, const Color(0xFF3FB950)),
      _summaryPill('Yardım', counts['help']!, AppColors.help),
      _summaryPill('Dışarıda', counts['not_here']!, AppColors.unknown),
      _summaryPill('Haber yok', counts['unknown']!, AppColors.missing),
    ]);
  }

  Widget _summaryPill(String label, int count, Color color) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
        decoration: BoxDecoration(
            color: color.withValues(alpha: .09),
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: color.withValues(alpha: .32))),
        child: Text('$label $count',
            style: TextStyle(
                color: color, fontSize: 10, fontWeight: FontWeight.bold)),
      );

  Widget _neighborStatusCard(BuildingStatusEntry entry) {
    final color = _statusColor(entry.status);
    final seenCount = entry.residents
        .where((resident) => resident.neighborObservation == 'seen')
        .length;
    final unseenCount = entry.residents
        .where((resident) => resident.neighborObservation == 'not_seen')
        .length;
    return Material(
      color: AppColors.card,
      borderRadius: BorderRadius.circular(13),
      child: InkWell(
        borderRadius: BorderRadius.circular(13),
        onTap: () => _openApartmentResidents(entry),
        child: Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(13),
              border: Border.all(
                  color: entry.status == 'unknown'
                      ? AppColors.missing
                      : color.withValues(alpha: .55))),
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(
                  child: Text('${entry.floor}. kat · Daire ${entry.apartment}',
                      style: const TextStyle(
                          color: AppColors.espresso,
                          fontSize: 11,
                          fontWeight: FontWeight.bold))),
              Icon(Icons.circle, size: 8, color: color)
            ]),
            const SizedBox(height: 5),
            Text(_statusLabel(entry.status),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                    color: color, fontSize: 11, fontWeight: FontWeight.w700)),
            const Spacer(),
            Text(
                '${entry.residents.length} kişi · $seenCount gördün · $unseenCount görmedin',
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: AppColors.muted, fontSize: 9)),
            const SizedBox(height: 4),
            const Row(children: [
              Text('Kişileri gör',
                  style: TextStyle(
                      color: AppColors.espresso,
                      fontSize: 9,
                      fontWeight: FontWeight.bold)),
              SizedBox(width: 3),
              Icon(Icons.chevron_right_rounded,
                  size: 13, color: AppColors.espresso),
            ]),
          ]),
        ),
      ),
    );
  }

  void _openApartmentResidents(BuildingStatusEntry entry) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppColors.background,
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (sheetContext) => StatefulBuilder(
        builder: (context, updateSheet) => SafeArea(
          child: Padding(
            padding: EdgeInsets.fromLTRB(
                18, 12, 18, 16 + MediaQuery.viewInsetsOf(context).bottom),
            child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Center(
                      child: Container(
                          width: 38,
                          height: 4,
                          decoration: BoxDecoration(
                              color: AppColors.muted.withValues(alpha: .35),
                              borderRadius: BorderRadius.circular(4)))),
                  const SizedBox(height: 14),
                  Text('${entry.floor}. kat · Daire ${entry.apartment}',
                      style: const TextStyle(
                          color: AppColors.espresso,
                          fontSize: 19,
                          fontWeight: FontWeight.bold)),
                  const SizedBox(height: 4),
                  const Text(
                      'Dairede kayıtlı kişiler. Komşu gözlemin, kişinin kendi bildiriminden ayrı tutulur.',
                      style: TextStyle(
                          color: AppColors.muted, fontSize: 12, height: 1.4)),
                  const SizedBox(height: 12),
                  Flexible(
                    child: ListView.separated(
                      shrinkWrap: true,
                      itemCount: entry.residents.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 8),
                      itemBuilder: (context, index) {
                        final resident = entry.residents[index];
                        return Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                              color: AppColors.card,
                              borderRadius: BorderRadius.circular(14),
                              border:
                                  Border.all(color: const Color(0xFFD8D0C3))),
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(resident.name,
                                    style: const TextStyle(
                                        color: AppColors.espresso,
                                        fontWeight: FontWeight.bold)),
                                const SizedBox(height: 2),
                                Text(
                                    '${resident.room} · ${_residentReportedStatus(resident)}',
                                    style: const TextStyle(
                                        color: AppColors.muted, fontSize: 10)),
                                const SizedBox(height: 8),
                                Wrap(spacing: 7, runSpacing: 6, children: [
                                  OutlinedButton.icon(
                                    onPressed: () {
                                      setState(() {
                                        resident.neighborObservation = 'seen';
                                        resident.observedAt = DateTime.now();
                                        entry.reportedByMe = true;
                                        entry.updatedAt = resident.observedAt;
                                        _refreshApartmentStatus(entry);
                                      });
                                      updateSheet(() {});
                                    },
                                    icon: const Icon(Icons.visibility_outlined,
                                        size: 15),
                                    label: const Text(
                                        'Gördüm · muhtemelen güvende',
                                        style: TextStyle(fontSize: 10)),
                                    style: OutlinedButton.styleFrom(
                                        foregroundColor: AppColors.safe,
                                        side: const BorderSide(
                                            color: AppColors.safe)),
                                  ),
                                  OutlinedButton.icon(
                                    onPressed: () {
                                      setState(() {
                                        resident.neighborObservation =
                                            'not_seen';
                                        resident.observedAt = DateTime.now();
                                        entry.reportedByMe = true;
                                        entry.updatedAt = resident.observedAt;
                                        _refreshApartmentStatus(entry);
                                      });
                                      updateSheet(() {});
                                    },
                                    icon: const Icon(
                                        Icons.visibility_off_outlined,
                                        size: 15),
                                    label: const Text(
                                        'Görmedim · teyit bekliyor',
                                        style: TextStyle(fontSize: 10)),
                                    style: OutlinedButton.styleFrom(
                                        foregroundColor: AppColors.missing,
                                        side: const BorderSide(
                                            color: AppColors.missing)),
                                  ),
                                ]),
                                if (resident.neighborObservation != null)
                                  Padding(
                                    padding: const EdgeInsets.only(top: 6),
                                    child: Text(
                                      '${resident.neighborObservation == 'seen' ? 'Sen gördün · muhtemelen güvende' : 'Sen görmedin · teyit gerekli'}${resident.observedAt == null ? '' : ' · ${resident.observedAt!.hour.toString().padLeft(2, '0')}:${resident.observedAt!.minute.toString().padLeft(2, '0')}'}',
                                      style: TextStyle(
                                          color: resident.neighborObservation ==
                                                  'seen'
                                              ? AppColors.safe
                                              : AppColors.missing,
                                          fontSize: 10,
                                          fontWeight: FontWeight.w600),
                                    ),
                                  ),
                              ]),
                        );
                      },
                    ),
                  ),
                  const SizedBox(height: 8),
                  const Text(
                      '“Görmedim” tehlike bildirimi değildir; yalnızca gözlem yapılmadığını kaydeder.',
                      style: TextStyle(
                          color: AppColors.muted, fontSize: 10, height: 1.4)),
                ]),
          ),
        ),
      ),
    );
  }

  String _residentReportedStatus(BuildingResidentStatus resident) {
    if (resident.directStatus == 'unknown') return 'Kendi bildirimi yok';
    return 'Kendi bildirimi: ${_statusLabel(resident.directStatus)}';
  }

  void _refreshApartmentStatus(BuildingStatusEntry entry) {
    if (entry.residents.any((resident) => resident.directStatus == 'help')) {
      entry.status = 'help';
    } else if (entry.residents
        .any((resident) => resident.directStatus == 'safe')) {
      entry.status = 'safe';
    } else if (entry.residents
        .any((resident) => resident.neighborObservation == 'seen')) {
      entry.status = 'probable';
    } else if (entry.residents
        .every((resident) => resident.directStatus == 'not_here')) {
      entry.status = 'not_here';
    } else {
      entry.status = 'unknown';
    }
  }

  Widget _statusChoice({
    required String value,
    required String title,
    required String subtitle,
    required IconData icon,
    required Color color,
  }) {
    final selected = _selectedStatus == value;
    return InkWell(
      borderRadius: BorderRadius.circular(16),
      onTap: () => setState(() => _selectedStatus = value),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 160),
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(
            color: selected ? color : Colors.white10,
            width: selected ? 1.4 : 1,
          ),
        ),
        child: Row(
          children: [
            Icon(icon, color: color, size: 27),
            const SizedBox(width: 13),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(
                      color: AppColors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    subtitle,
                    style: const TextStyle(
                      color: AppColors.muted,
                      fontSize: 11,
                      height: 1.4,
                    ),
                  ),
                ],
              ),
            ),
            Icon(
              selected ? Icons.radio_button_checked : Icons.radio_button_off,
              color: selected ? color : AppColors.muted,
              size: 20,
            ),
          ],
        ),
      ),
    );
  }
}

// EKRAN 9 — BİNALARIM
class MyBuildingsScreen extends StatefulWidget {
  const MyBuildingsScreen({super.key});

  @override
  State<MyBuildingsScreen> createState() => _MyBuildingsScreenState();
}

class _MyBuildingsScreenState extends State<MyBuildingsScreen> {
  // null: yükleniyor. Sunucuya ulaşılamazsa _offline = true ve örnek kart gösterilir.
  List<MyHousehold>? _households;
  bool _offline = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _households = null;
      _offline = false;
    });
    try {
      final list = await ApiClient.instance.myHouseholds();
      if (mounted) setState(() => _households = list);
    } catch (_) {
      if (mounted) {
        setState(() {
          _households = const [];
          _offline = true;
        });
      }
    }
  }

  void _showJoinDialog() {
    showDialog<MyHousehold>(
      context: context,
      builder: (_) => const _JoinCodeDialog(),
    ).then((joined) {
      if (joined == null || !mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('Kod doğrulandı: ${joined.buildingName} · '
            'Daire ${joined.apartmentNumber}'),
      ));
      _load();
    });
  }

  Widget _card({
    required String name,
    required String place,
    required String apartment,
    required String floor,
    required String status,
    required bool verified,
  }) {
    return Container(
      margin: const EdgeInsets.only(bottom: 13),
      padding: const EdgeInsets.all(17),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppColors.teal.withValues(alpha: 0.3)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 48,
                height: 48,
                decoration: BoxDecoration(
                  color: AppColors.teal.withValues(alpha: 0.13),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: const Icon(Icons.apartment_rounded,
                    color: AppColors.teal),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(name,
                        style: const TextStyle(
                            color: AppColors.white,
                            fontWeight: FontWeight.bold,
                            fontSize: 15)),
                    const SizedBox(height: 4),
                    Text(place,
                        style: const TextStyle(
                            color: AppColors.muted, fontSize: 11)),
                  ],
                ),
              ),
              Icon(
                verified ? Icons.verified_outlined : Icons.help_outline_rounded,
                color: verified ? AppColors.teal : AppColors.muted,
                size: 21,
              ),
            ],
          ),
          const SizedBox(height: 16),
          const Divider(color: Colors.white12, height: 1),
          const SizedBox(height: 14),
          Row(
            children: [
              Expanded(child: _BuildingInfo(label: 'Dairen', value: apartment)),
              Expanded(child: _BuildingInfo(label: 'Kat', value: floor)),
              Expanded(child: _BuildingInfo(label: 'Durum', value: status)),
            ],
          ),
        ],
      ),
    );
  }

  Widget _note(String text) {
    return Container(
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: AppColors.amber.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(13),
        border: Border.all(color: AppColors.amber.withValues(alpha: 0.2)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.info_outline_rounded,
              color: AppColors.amber, size: 19),
          const SizedBox(width: 9),
          Expanded(
            child: Text(text,
                style: const TextStyle(
                    color: AppColors.muted, fontSize: 11, height: 1.45)),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final households = _households;
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        foregroundColor: AppColors.white,
        title: const Text(
          'Binalarım',
          style: TextStyle(fontWeight: FontWeight.bold, fontSize: 17),
        ),
        actions: [
          IconButton(
            tooltip: 'Yenile',
            onPressed: _load,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 28),
          children: [
            const Text(
              'Bağlı binaların',
              style: TextStyle(
                color: AppColors.white,
                fontSize: 24,
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 6),
            const Text(
              'Katılım koduyla daire ve bina kartına bağlan.',
              style: TextStyle(color: AppColors.muted, fontSize: 13),
            ),
            const SizedBox(height: 20),
            if (households == null)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 24),
                child: Center(
                    child: CircularProgressIndicator(color: AppColors.teal)),
              )
            else if (_offline)
              _card(
                name: 'Güneş Apartmanı',
                place: 'Serdivan · Sakarya · örnek',
                apartment: '12',
                floor: '5',
                status: 'Örnek',
                verified: false,
              )
            else if (households.isEmpty)
              Padding(
                padding: const EdgeInsets.only(bottom: 13),
                child: _note('Henüz bir daireye bağlı değilsin. Bina '
                    'yöneticinden aldığın 8 karakterlik kodla katıl.'),
              )
            else
              for (final h in households)
                _card(
                  name: h.buildingName,
                  place: '${h.district} · ${h.province}',
                  apartment: h.apartmentNumber,
                  floor: h.floorText,
                  status: h.myRole == 'manager' ? 'Hane yöneticisi' : 'Katıldı',
                  verified: true,
                ),
            OutlinedButton.icon(
              onPressed: _offline || households == null ? null : _showJoinDialog,
              icon: const Icon(Icons.add_rounded),
              label: const Text('Katılım koduyla bina ekle'),
              style: OutlinedButton.styleFrom(
                foregroundColor: AppColors.teal,
                side: BorderSide(color: AppColors.teal.withValues(alpha: 0.5)),
                padding: const EdgeInsets.symmetric(vertical: 14),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
            ),
            const SizedBox(height: 18),
            const _PushStatusCard(),
            const SizedBox(height: 13),
            _note(_offline
                ? 'Sunucuya ulaşılamadı. Gösterilen bina örnek arayüz verisidir; '
                    'kod doğrulaması için sunucu gerekir (yenile).'
                : 'Kod sunucuda doğrulanır. Ek adres (iş, okul) eklemek seni '
                    'o binanın sakini yapmaz; sakinlik yalnızca daire koduyla olur.'),
          ],
        ),
      ),
    );
  }
}

/// Telefonun yoklama bildirimi durumu ve yerel ses denemesi.
class _PushStatusCard extends StatelessWidget {
  const _PushStatusCard();

  @override
  Widget build(BuildContext context) {
    final push = PushService.instance;
    return ValueListenableBuilder<PushState>(
      valueListenable: push.state,
      builder: (context, st, _) {
        final ok = st == PushState.ready;
        return Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: AppColors.card,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(
                color: (ok ? AppColors.safe : AppColors.muted).withValues(alpha: 0.35)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(children: [
                Icon(ok ? Icons.notifications_active_rounded : Icons.notifications_off_outlined,
                    color: ok ? AppColors.safe : AppColors.muted),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text('Deprem yoklaması bildirimi',
                      style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                ),
              ]),
              const SizedBox(height: 8),
              Text(pushStateText(st),
                  style: const TextStyle(color: AppColors.muted, height: 1.35)),
              const SizedBox(height: 10),
              TextButton.icon(
                onPressed: () async {
                  await push.showLocalTest();
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
                        content: Text('Yerel ses denemesi gösterildi (sunucudan gelmedi).')));
                  }
                },
                icon: const Icon(Icons.volume_up_rounded),
                label: const Text('Sesi dene'),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// Kodu sunucuda doğrular; başarılıysa katılınan haneyle kapanır.
class _JoinCodeDialog extends StatefulWidget {
  const _JoinCodeDialog();

  @override
  State<_JoinCodeDialog> createState() => _JoinCodeDialogState();
}

class _JoinCodeDialogState extends State<_JoinCodeDialog> {
  final _code = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final code = normalizeJoinCode(_code.text);
    if (code.length != 8) {
      setState(() => _error = '8 karakterli daire kodunu gir.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final h = await ApiClient.instance.joinApartment(code);
      if (mounted) Navigator.pop(context, h);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } on ApiOffline {
      if (mounted) setState(() => _error = 'Sunucuya ulaşılamadı; kod doğrulanamadı.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      backgroundColor: AppColors.card,
      title: const Text(
        'Katılım koduyla ekle',
        style: TextStyle(color: AppColors.white),
      ),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TextField(
            controller: _code,
            enabled: !_busy,
            autofocus: true,
            textCapitalization: TextCapitalization.characters,
            maxLength: 9,
            onChanged: (_) => setState(() => _error = null),
            onSubmitted: (_) => _submit(),
            style: const TextStyle(color: AppColors.white, letterSpacing: 1.5),
            decoration: InputDecoration(
              labelText: 'Daire katılım kodu',
              labelStyle: const TextStyle(color: AppColors.muted),
              hintText: 'Örn. AB12CD34',
              hintStyle: const TextStyle(color: AppColors.muted),
              filled: true,
              fillColor: AppColors.background,
              border:
                  OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
            ),
          ),
          if (_error != null)
            Text(_error!,
                style: const TextStyle(color: AppColors.missing, fontSize: 12)),
        ],
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.pop(context),
          child: const Text('Vazgeç'),
        ),
        FilledButton(
          onPressed: _busy ? null : _submit,
          child: Text(_busy ? 'Kontrol ediliyor…' : 'Kodu kontrol et'),
        ),
      ],
    );
  }
}

class _BuildingInfo extends StatelessWidget {
  final String label;
  final String value;

  const _BuildingInfo({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: const TextStyle(color: AppColors.muted, fontSize: 10),
        ),
        const SizedBox(height: 4),
        Text(
          value,
          style: const TextStyle(
            color: AppColors.white,
            fontSize: 12,
            fontWeight: FontWeight.w600,
          ),
        ),
      ],
    );
  }
}
