// Yoklama bildirimi: telefonu sesli uyarır, dokununca yoklama ekranını açar.
//
// Nasıl çalışır:
// 1. Açılışta "rollcall_alarm" bildirim kanalı kurulur: en yüksek önem, kendi alarm sesimiz
//    (android/app/src/main/res/raw/rollcall_alarm.wav), titreşim. Sunucu FCM mesajında bu
//    kanalı ve sesi ister (backend/app/alerts/fcm.py).
// 2. Firebase yapılandırılmışsa (aşağıdaki FB_* derleme değerleri) bildirim izni istenir,
//    cihazın FCM belirteci alınır ve PUT /v1/me/push-token ile sunucuya bildirilir.
// 3. Uygulama kapalı / arka plandayken bildirimi Android kendisi gösterir. Uygulama açıkken
//    FCM bildirim göstermez; bunu biz aynı kanaldan gösteririz.
//
// Firebase yapılandırılmamışsa telefona uzaktan bildirim GELMEZ; uygulama bunu açıkça söyler.
// Bildirim içeriği sunucudan gelir ve kişisel veri içermez.
//
// Derleme:
//   flutter build apk --debug --dart-define=API_URL=http://<laptop-ip>:8000 \
//     --dart-define-from-file=firebase.env.json
// firebase.env.json repoya girmez; örneği: firebase.env.example.json.

import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import '../api/api_client.dart';

const kRollcallChannelId = 'rollcall_alarm'; // backend/app/alerts/fcm.py CHANNEL_ID
const _projectId = String.fromEnvironment('FB_PROJECT_ID');
const _apiKey = String.fromEnvironment('FB_API_KEY');
const _appId = String.fromEnvironment('FB_APP_ID');
const _senderId = String.fromEnvironment('FB_SENDER_ID');

bool get firebaseConfigured =>
    _projectId.isNotEmpty && _apiKey.isNotEmpty && _appId.isNotEmpty && _senderId.isNotEmpty;

/// Telefonun bildirim durumu (ekranda dürüstçe göstermek için).
enum PushState {
  starting,
  notConfigured, // Firebase değerleri derlemeye verilmedi: uzaktan bildirim gelmez
  permissionDenied, // kullanıcı bildirim iznini vermedi
  tokenFailed, // Firebase belirteci alınamadı (Google Play hizmetleri / ağ)
  notRegistered, // belirteç alındı ama sunucuya kaydedilemedi (sunucu kapalı vb.)
  ready, // belirteç sunucuda kayıtlı
}

class PushService {
  PushService._();
  static final instance = PushService._();

  final _local = FlutterLocalNotificationsPlugin();
  final state = ValueNotifier<PushState>(PushState.starting);
  final _opened = StreamController<Map<String, String>>.broadcast();
  String? _token;
  bool _started = false;

  /// Bildirime dokunulunca verisi (event_id, building_id, kind...) buradan gelir.
  Stream<Map<String, String>> get opened => _opened.stream;

  /// Uygulama bildirime dokunularak açıldıysa ilk bildirimin verisi.
  Map<String, String>? launchData;

  static const _channel = AndroidNotificationChannel(
    kRollcallChannelId,
    'Deprem yoklaması',
    description: 'Binanda yoklama başladığında sesli uyarı',
    importance: Importance.max,
    sound: RawResourceAndroidNotificationSound('rollcall_alarm'),
    audioAttributesUsage: AudioAttributesUsage.alarm,
    enableVibration: true,
  );

  static const _details = NotificationDetails(
    android: AndroidNotificationDetails(
      kRollcallChannelId,
      'Deprem yoklaması',
      channelDescription: 'Binanda yoklama başladığında sesli uyarı',
      importance: Importance.max,
      priority: Priority.max,
      sound: RawResourceAndroidNotificationSound('rollcall_alarm'),
      audioAttributesUsage: AudioAttributesUsage.alarm,
      category: AndroidNotificationCategory.alarm,
      visibility: NotificationVisibility.public,
      ticker: 'Deprem yoklaması',
    ),
  );

  bool get _android => !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  /// main() içinde runApp'ten önce çağrılır. Hata uygulamayı durdurmaz.
  Future<void> start() async {
    if (_started) return;
    _started = true;
    if (!_android) {
      state.value = PushState.notConfigured;
      return;
    }
    try {
      await _local.initialize(
        settings: const InitializationSettings(
            android: AndroidInitializationSettings('@mipmap/ic_launcher')),
        onDidReceiveNotificationResponse: (r) => _emit(_decode(r.payload)),
      );
      await _local
          .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
          ?.createNotificationChannel(_channel);
      final launch = await _local.getNotificationAppLaunchDetails();
      if (launch?.didNotificationLaunchApp ?? false) {
        launchData = _decode(launch!.notificationResponse?.payload);
      }
    } catch (e) {
      debugPrint('Yerel bildirim kurulamadı: $e');
    }

    if (!firebaseConfigured) {
      state.value = PushState.notConfigured;
      return;
    }
    try {
      await Firebase.initializeApp(
        options: const FirebaseOptions(
          apiKey: _apiKey,
          appId: _appId,
          messagingSenderId: _senderId,
          projectId: _projectId,
        ),
      );
      final fm = FirebaseMessaging.instance;
      final perm = await fm.requestPermission(alert: true, sound: true, badge: true);
      if (perm.authorizationStatus == AuthorizationStatus.denied) {
        state.value = PushState.permissionDenied;
        return;
      }
      FirebaseMessaging.onMessage.listen(_showForeground);
      FirebaseMessaging.onMessageOpenedApp.listen((m) => _emit(m.data.cast()));
      final initial = await fm.getInitialMessage();
      if (initial != null) launchData = Map<String, String>.from(initial.data);
      // Belirteç (registration token) API'si: sunucu FCM HTTP v1'de `message.token` ile
      // gönderir. Yeni FID kaydı (register/onRegistered) Android'de varsayılan kapalı ve
      // açılınca bu API çalışmaz; geçiş sunucu tarafıyla birlikte yapılmalı.
      // ignore: deprecated_member_use
      fm.onTokenRefresh.listen(_register);
      // ignore: deprecated_member_use
      final token = await fm.getToken();
      if (token == null) {
        state.value = PushState.tokenFailed;
        return;
      }
      await _register(token);
    } catch (e) {
      debugPrint('Firebase bildirimi başlatılamadı: $e');
      state.value = PushState.tokenFailed;
    }
  }

  /// Sunucu kapalıyken alınan belirteci sonra tekrar bildirmek için (ör. katılımdan sonra).
  Future<void> retryRegister() async {
    final t = _token;
    if (t != null && state.value != PushState.ready) await _register(t);
  }

  Future<void> _register(String token) async {
    _token = token;
    try {
      await ApiClient.instance.registerPushToken(token);
      state.value = PushState.ready;
    } catch (e) {
      debugPrint('Bildirim belirteci sunucuya kaydedilemedi: $e');
      state.value = PushState.notRegistered;
    }
  }

  Future<void> _showForeground(RemoteMessage m) async {
    final n = m.notification;
    if (n == null) return;
    await _local.show(
      id: (m.data['event_id'] ?? m.messageId ?? '').hashCode,
      title: n.title,
      body: n.body,
      notificationDetails: _details,
      payload: _encode(m.data.map((k, v) => MapEntry(k, '$v'))),
    );
  }

  /// Sunucuda olay başladığı görülünce (RollcallWatcher) alarm sesli bildirim. Metin sunucunun
  /// FCM mesajıyla aynıdır (backend/app/alerts/messages.py); kişisel veri yok. Aynı olay için
  /// FCM bildirimi de gelirse aynı kimlikle gösterildiği için ikinci kez çalmaz.
  Future<void> showRollcallAlarm({
    required String eventId,
    required String buildingId,
    bool drill = false,
    bool simulated = false,
  }) async {
    final title = drill
        ? 'Tatbikat: yoklama başladı'
        : simulated
            ? 'Demo deprem: yoklama başladı'
            : 'Yoklama başladı';
    await _local.show(
      id: eventId.hashCode,
      title: title,
      body: 'Binanızda yoklama açıldı. Güvende misiniz? Durumunuzu uygulamadan bildirin.',
      notificationDetails: _details,
      payload: _encode({
        'type': 'rollcall_started',
        'event_id': eventId,
        'building_id': buildingId,
      }),
    );
  }

  /// Telefonda sesi ve kanalı denemek için YEREL bildirim. Sunucudan gelmez.
  Future<void> showLocalTest() async {
    await _local
        .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
        ?.requestNotificationsPermission();
    await _local.show(
      id: 7,
      title: 'Ses denemesi',
      body: 'Yoklama bildirimi bu sesle gelir. (Yerel deneme; sunucudan gelmedi.)',
      notificationDetails: _details,
      payload: _encode({'type': 'local_test'}),
    );
  }

  void _emit(Map<String, String>? data) {
    if (data != null && data['type'] != 'local_test') _opened.add(data);
  }

  static String _encode(Map<String, String> d) =>
      d.entries.map((e) => '${Uri.encodeComponent(e.key)}=${Uri.encodeComponent(e.value)}').join('&');

  static Map<String, String>? _decode(String? p) =>
      (p == null || p.isEmpty) ? null : Uri.splitQueryString(p);
}

/// Ekranda gösterilecek kısa durum metni.
String pushStateText(PushState s) => switch (s) {
      PushState.starting => 'Bildirim hazırlanıyor…',
      PushState.notConfigured =>
        'Uzaktan bildirim yapılandırılmadı: deprem yoklaması telefona bildirim olarak gelmez.',
      PushState.permissionDenied =>
        'Bildirim izni verilmedi: yoklama başladığında telefon ötmez. Ayarlardan izin verebilirsin.',
      PushState.tokenFailed =>
        'Bildirim kaydı alınamadı (Google Play hizmetleri ya da ağ). Telefon ötmeyebilir.',
      PushState.notRegistered =>
        'Bildirim kaydı sunucuya iletilemedi. Sunucuya bağlanınca tekrar denenecek.',
      PushState.ready => 'Bildirimler açık: yoklama başlayınca telefon sesli uyarır.',
    };
