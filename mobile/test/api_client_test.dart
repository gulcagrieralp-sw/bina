// ApiClient'ı ÇALIŞAN sunucuya karşı dener (uygulamanın kendi kodu, gerçek HTTP).
// Sunucu kapalıysa testler atlanır. Çalıştırma:
//   (repo kökünde sunucuyu başlat) ardından mobile klasöründe: flutter test
// Başka adres için: flutter test --dart-define=API_URL=http://IP:8000

import 'dart:io';
import 'dart:math';

import 'package:bina_karti/api/api_client.dart';
import 'package:flutter_test/flutter_test.dart';

const _url = String.fromEnvironment('API_URL', defaultValue: 'http://localhost:8000');

Future<bool> _serverUp() async {
  try {
    final c = HttpClient()..connectionTimeout = const Duration(seconds: 2);
    final res = await (await c.getUrl(Uri.parse('$_url/health'))).close();
    c.close();
    return res.statusCode == 200;
  } catch (_) {
    return false;
  }
}

void main() {
  late bool up;
  setUpAll(() async => up = await _serverUp());

  ApiClient client([MemoryTokenStore? store]) =>
      ApiClient(baseUrl: _url, storage: store ?? MemoryTokenStore());
  String email() => 'flutter-test-${Random().nextInt(1 << 31)}@ornek.test';
  const pw = 'test-sifresi-123';

  test('sakin: cihaz kaydı, sonra aynı cihazla yeniden açılış', () async {
    if (!up) return markTestSkipped('sunucu kapalı');
    final store = MemoryTokenStore();
    final first = await client(store).ensureDevice();
    expect(first.role, 'resident');
    expect(first.email, isNull);
    final again = await client(store).ensureDevice(); // uygulama yeniden açıldı
    expect(again.id, first.id);
  });

  test('yönetici: kayıt, /me, çıkış, giriş', () async {
    if (!up) return markTestSkipped('sunucu kapalı');
    final e = email();
    final api = client();
    final u = await api.registerManager(email: e, password: pw, displayName: 'Test Yönetici');
    expect(u.role, 'building_manager');
    expect((await api.me()).email, e);
    await api.logout();
    await expectLater(api.me(), throwsA(isA<ApiException>()));
    final again = await client().login(email: e.toUpperCase(), password: pw);
    expect(again.id, u.id);
  });

  test('yanlış şifre ve kayıtlı e-posta sunucunun mesajıyla döner', () async {
    if (!up) return markTestSkipped('sunucu kapalı');
    final e = email();
    await client().registerManager(email: e, password: pw);
    await expectLater(
        client().login(email: e, password: 'yanlis-sifre'),
        throwsA(isA<ApiException>()
            .having((x) => x.message, 'message', 'E-posta ya da şifre hatalı.')));
    await expectLater(
        client().registerManager(email: e, password: pw),
        throwsA(isA<ApiException>().having((x) => x.statusCode, 'status', 409)));
  });

  test('uygulama yeniden açılınca yönetici oturumu kayıtlı belirteçle sürer', () async {
    if (!up) return markTestSkipped('sunucu kapalı');
    final store = MemoryTokenStore();
    final u = await client(store).registerManager(email: email(), password: pw);
    expect((await client(store).me()).id, u.id); // yeni ApiClient: yalnızca depodaki belirteç
  });

  test('daire kodu düzenleme: tire, boşluk, küçük harf', () {
    expect(normalizeJoinCode('abcd-2345'), 'ABCD2345');
    expect(normalizeJoinCode(' AbCd 2345 '), 'ABCD2345');
  });

  test('sakin: daire kodu sunucuda doğrulanır, hane listelenir', () async {
    if (!up) return markTestSkipped('sunucu kapalı');
    // Yönetici bina açar ve 1 numaralı daire için kod üretir
    final mgr = client();
    await mgr.registerManager(email: email(), password: pw);
    final b = await mgr.authorized('POST', '/v1/buildings', {
      'name': 'Test Apt.', 'province': 'Sakarya', 'district': 'Serdivan',
      'neighborhood': 'Kemalpaşa Mah.', 'street': 'Deneme Sk.',
      'door_no': '${Random().nextInt(1 << 20)}',
      'floors': [
        {'floor_number': 0, 'label': 'Zemin', 'apartment_count': 2},
        {'floor_number': 1, 'apartment_count': 1},
      ],
    });
    final apt = ((b['floors'] as List)[0]['apartments'] as List)[0];
    final code = (await mgr.authorized('POST',
        '/v1/buildings/${b['id']}/apartments/${apt['id']}/join-code'))['code'] as String;

    final resident = client();
    // Yanlış kod: sunucunun mesajı
    await expectLater(
        resident.joinApartment('ZZZZ-ZZZZ'),
        throwsA(isA<ApiException>()
            .having((x) => x.statusCode, 'status', 404)
            .having((x) => x.message, 'message', 'Kod geçersiz ya da süresi dolmuş.')));
    expect(await resident.myHouseholds(), isEmpty);
    // Doğru kod (küçük harf + tire de olur); ilk katılan hane yöneticisi olur
    final h = await resident.joinApartment(code.toLowerCase());
    expect(h.buildingName, 'Test Apt.');
    expect(h.apartmentNumber, apt['apartment_number']);
    expect(h.floorText, 'Zemin');
    expect(h.myRole, 'manager');
    expect((await resident.myHouseholds()).single.householdId, h.householdId);
    // Aynı kodla ikinci kez
    await expectLater(resident.joinApartment(code),
        throwsA(isA<ApiException>().having((x) => x.statusCode, 'status', 409)));
  });

  test('açılışta aynı anda gelen istekler cihaz oturumunu kaybetmez', () async {
    if (!up) return markTestSkipped('sunucu kapalı');
    final store = MemoryTokenStore();
    final first = await client(store).ensureDevice();
    // Uygulama yeniden açıldı: yoklama izleyicisi, bildirim kaydı, ekran aynı anda istek atar
    final reopened = client(store);
    await Future.wait([
      reopened.myHouseholds(),
      reopened.myHouseholds(),
      reopened.myHouseholds(),
    ]);
    expect(reopened.deviceUser?.id, first.id);
    expect((await client(store).ensureDevice()).id, first.id);
  });

  test('bildirim belirteci cihaz oturumuyla sunucuya kaydedilir', () async {
    final api = client();
    // Sunucuda gerçek push sağlayıcısı yok (BK_PUSH_PROVIDER=none): kayıt olur, sunucu
    // "yapılandırılmamış" der.
    final token = 'fcm-dart-test-${DateTime.now().microsecondsSinceEpoch}-xxxxxxxx';
    expect(await api.registerPushToken(token), isFalse);
    expect(await api.registerPushToken(token), isFalse); // tekrar: aynı kayıt güncellenir
  });

  test('sunucuya ulaşılamazsa ApiOffline', () async {
    final api = ApiClient(baseUrl: 'http://127.0.0.1:1', storage: MemoryTokenStore());
    await expectLater(api.ensureDevice(), throwsA(isA<ApiOffline>()));
  });
}
