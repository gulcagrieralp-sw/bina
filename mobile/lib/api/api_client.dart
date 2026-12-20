// Bina Kartı sunucusuyla (FastAPI, /v1/auth) konuşan tek parça.
//
// Sunucu adresi derleme sırasında verilir:
//   flutter run --dart-define=API_URL=http://192.168.1.20:8000
// Verilmezse: web/masaüstü için http://localhost:8000, Android emülatörde
// http://10.0.2.2:8000 (emülatörün laptopa ulaştığı adres).
//
// Güvenlik:
// - Yenileme belirteci telefonun güvenli deposunda saklanır (Android Keystore /
//   iOS Keychain). Erişim belirteci yalnızca bellekte tutulur.
// - Şifre hiçbir yerde saklanmaz; yalnızca giriş isteğinde sunucuya gider.
// - Gerçek kullanımda sunucu adresi https:// olmalıdır.

import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

const _definedUrl = String.fromEnvironment('API_URL');

String defaultApiUrl() {
  if (_definedUrl.isNotEmpty) return _definedUrl;
  if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
    return 'http://10.0.2.2:8000';
  }
  return 'http://localhost:8000';
}

/// Sunucudan gelen anlamlı hata (ör. "E-posta ya da şifre hatalı.").
class ApiException implements Exception {
  ApiException(this.statusCode, this.message);
  final int statusCode;
  final String message;
  @override
  String toString() => message;
}

/// Sunucuya hiç ulaşılamadı (kapalı, yanlış adres, ağ yok).
class ApiOffline implements Exception {
  @override
  String toString() => 'Sunucuya ulaşılamadı.';
}

class ApiUser {
  ApiUser({required this.id, required this.role, this.email, this.displayName});
  factory ApiUser.fromJson(Map<String, dynamic> j) => ApiUser(
        id: j['id'] as String,
        role: j['role'] as String,
        email: j['email'] as String?,
        displayName: j['display_name'] as String?,
      );
  final String id;
  final String role; // resident | building_manager | rescue_team
  final String? email;
  final String? displayName;
}

/// Sakinin bağlı olduğu hane (POST /v1/join, GET /v1/me/households).
/// Yalnızca kendi hanesi; başka kişinin bilgisi yoktur.
class MyHousehold {
  MyHousehold({
    required this.householdId,
    required this.myMemberId,
    required this.myRole,
    required this.buildingId,
    required this.buildingName,
    required this.district,
    required this.province,
    required this.apartmentNumber,
    required this.floorNumber,
    this.floorLabel,
    required this.memberCount,
  });

  factory MyHousehold.fromJson(Map<String, dynamic> j) {
    final b = j['building'] as Map<String, dynamic>;
    final a = j['apartment'] as Map<String, dynamic>;
    final addr = b['address'] as Map<String, dynamic>;
    return MyHousehold(
      householdId: j['household_id'] as String,
      myMemberId: j['my_member_id'] as String,
      myRole: j['my_role'] as String,
      buildingId: b['id'] as String,
      buildingName: b['name'] as String,
      district: addr['district'] as String,
      province: addr['province'] as String,
      apartmentNumber: a['apartment_number'] as String,
      floorNumber: a['floor_number'] as int,
      floorLabel: a['floor_label'] as String?,
      memberCount: j['member_count'] as int,
    );
  }

  final String householdId;
  final String myMemberId; // yoklamada "kendim" için
  final String myRole; // manager (hane yöneticisi) | member | dependent
  final String buildingId;
  final String buildingName;
  final String district;
  final String province;
  final String apartmentNumber;
  final int floorNumber;
  final String? floorLabel;
  final int memberCount;

  /// "Zemin", "Bodrum" gibi etiket varsa o; yoksa "3. kat".
  String get floorText => floorLabel ?? (floorNumber == 0 ? 'Zemin' : '$floorNumber. kat');
}

/// Daire kodunu sunucuya göndermeden önce düzenler: boşluk ve tire atılır,
/// büyük harfe çevrilir. Sunucu da aynı düzenlemeyi yapar.
String normalizeJoinCode(String raw) =>
    raw.replaceAll(RegExp(r'[\s-]'), '').toUpperCase();

/// Belirteç deposu. Uygulamada telefonun güvenli deposu; testlerde bellek.
abstract class TokenStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

class SecureTokenStore implements TokenStore {
  const SecureTokenStore();
  static const _s = FlutterSecureStorage();
  @override
  Future<String?> read(String key) => _s.read(key: key);
  @override
  Future<void> write(String key, String value) => _s.write(key: key, value: value);
  @override
  Future<void> delete(String key) => _s.delete(key: key);
}

class MemoryTokenStore implements TokenStore {
  final Map<String, String> values = {};
  @override
  Future<String?> read(String key) async => values[key];
  @override
  Future<void> write(String key, String value) async => values[key] = value;
  @override
  Future<void> delete(String key) async => values.remove(key);
}

class ApiClient {
  ApiClient({String? baseUrl, http.Client? httpClient, TokenStore? storage})
      : baseUrl = baseUrl ?? defaultApiUrl(),
        _http = httpClient ?? http.Client(),
        _storage = storage ?? const SecureTokenStore();

  static final ApiClient instance = ApiClient();

  static const _timeout = Duration(seconds: 8);
  // Sakin cihazı ve yönetici/ekip oturumu ayrı saklanır: aynı telefon ikisi de olabilir.
  static const _deviceKey = 'bk_device_refresh';
  static const _staffKey = 'bk_staff_refresh';

  final String baseUrl;
  final http.Client _http;
  final TokenStore _storage;

  String? _staffAccess;
  String? _deviceAccess;
  ApiUser? staffUser;
  ApiUser? deviceUser;

  // --- Sakin: şifresiz cihaz kaydı ---------------------------------------------

  Future<ApiUser>? _deviceInFlight;

  /// Uygulama açılışında çağrılır. Daha önce kayıt olunduysa oturumu yeniler,
  /// yoksa yeni cihaz hesabı açar. Kişisel veri gönderilmez.
  ///
  /// Aynı anda birden çok istek oturum yenilemek isterse tek yenileme yapılır: yenileme
  /// belirteci her kullanımda değişir; ikinci yenileme reddedilir ve telefon yanlışlıkla
  /// yeni (hanesiz) bir cihaz hesabı açardı.
  Future<ApiUser> ensureDevice() =>
      _deviceInFlight ??= _ensureDevice().whenComplete(() => _deviceInFlight = null);

  Future<ApiUser> _ensureDevice() async {
    final saved = await _storage.read(_deviceKey);
    if (saved != null) {
      try {
        final t = await _post('/v1/auth/refresh', {'refresh_token': saved});
        await _storage.write(_deviceKey, t['refresh_token'] as String);
        _deviceAccess = t['access_token'] as String;
        return deviceUser = ApiUser.fromJson(t['user'] as Map<String, dynamic>);
      } on ApiException catch (e) {
        if (e.statusCode != 401) rethrow;
        await _storage.delete(_deviceKey); // oturum geçersiz: yeniden kaydol
      }
    }
    final t = await _post('/v1/auth/device', null);
    await _storage.write(_deviceKey, t['refresh_token'] as String);
    _deviceAccess = t['access_token'] as String;
    return deviceUser = ApiUser.fromJson(t['user'] as Map<String, dynamic>);
  }

  // --- Sakin: daire koduyla katılma ----------------------------------------------

  /// Daire kodunu sunucuda doğrular ve kişiyi o dairenin hanesine ekler.
  /// Yanlış / süresi dolmuş kod: ApiException(404); çok deneme: 429;
  /// zaten üyeyse: 409. Kişisel veri gönderilmez (isim isteğe bağlı).
  Future<MyHousehold> joinApartment(String code, {String? displayName}) async {
    final j = await _asResident('POST', '/v1/join', {
      'code': normalizeJoinCode(code),
      if (displayName != null && displayName.trim().isNotEmpty)
        'display_name': displayName.trim(),
    });
    return MyHousehold.fromJson(j as Map<String, dynamic>);
  }

  /// Bu cihazın bağlı olduğu haneler.
  Future<List<MyHousehold>> myHouseholds() async {
    final j = await _asResident('GET', '/v1/me/households');
    return [
      for (final h in j as List) MyHousehold.fromJson(h as Map<String, dynamic>)
    ];
  }

  /// Bu telefonun FCM bildirim belirtecini sunucuya kaydeder (PUT /v1/me/push-token).
  /// Döner: sunucuda gerçek push sağlayıcısı yapılandırılmış mı.
  Future<bool> registerPushToken(String token) async {
    final j = await _asResident('PUT', '/v1/me/push-token',
        {'token': token, 'platform': 'android'}) as Map<String, dynamic>;
    return j['push_configured'] as bool? ?? false;
  }

  /// Sakin cihazı oturumuyla istek. Oturum yoksa ya da süresi dolduysa
  /// cihaz oturumunu yenileyip bir kez daha dener.
  Future<Object?> _asResident(String method, String path,
      [Map<String, dynamic>? body]) async {
    if (_deviceAccess == null) await ensureDevice();
    final used = _deviceAccess;
    try {
      return await _request(method, path, body, used);
    } on ApiException catch (e) {
      if (e.statusCode != 401) rethrow;
      // Başka bir istek oturumu bu arada yenilediyse yeniden yenileme.
      if (_deviceAccess == used) await ensureDevice();
      return _request(method, path, body, _deviceAccess);
    }
  }

  // --- Yönetici / ekip: e-posta + şifre ----------------------------------------

  Future<ApiUser> registerManager({
    required String email,
    required String password,
    String? displayName,
  }) async {
    final t = await _post('/v1/auth/register', {
      'email': email.trim(),
      'password': password,
      if (displayName != null && displayName.trim().isNotEmpty)
        'display_name': displayName.trim(),
    });
    return _saveStaff(t);
  }

  Future<ApiUser> login({required String email, required String password}) async {
    final t = await _post('/v1/auth/login', {'email': email.trim(), 'password': password});
    return _saveStaff(t);
  }

  Future<void> logout() async {
    final access = _staffAccess;
    _staffAccess = null;
    staffUser = null;
    await _storage.delete(_staffKey);
    if (access != null) {
      try {
        await _send('POST', '/v1/auth/logout', null, access);
      } catch (_) {/* sunucuya ulaşılamasa da telefondan çıkış yapılmış olur */}
    }
  }

  /// Giriş yapmış yöneticinin bilgisi; belirteç süresi dolduysa kendisi yeniler.
  Future<ApiUser> me() async {
    final j = await authorized('GET', '/v1/auth/me');
    return staffUser = ApiUser.fromJson(j);
  }

  /// Yönetici/ekip oturumuyla istek. 401 gelirse bir kez yenileyip tekrar dener.
  Future<Map<String, dynamic>> authorized(String method, String path,
      [Map<String, dynamic>? body]) async {
    final data = await _asStaff(method, path, body);
    return data is Map<String, dynamic> ? data : <String, dynamic>{};
  }

  /// Yönetici / ekip oturumuyla istek; liste dönen uçlar için de çalışır.
  Future<Object?> _asStaff(String method, String path,
      [Map<String, dynamic>? body]) async {
    _staffAccess ??= await _refreshStaff();
    final used = _staffAccess;
    try {
      return await _request(method, path, body, used);
    } on ApiException catch (e) {
      if (e.statusCode != 401) rethrow;
      if (_staffAccess == used) _staffAccess = await _refreshStaff();
      return _request(method, path, body, _staffAccess);
    }
  }

  // --- Demo akışı: yönetici ------------------------------------------------------

  /// Binayı katları ve daireleriyle tek istekte oluşturur (POST /v1/buildings).
  Future<Map<String, dynamic>> createBuilding(Map<String, dynamic> body) =>
      authorized('POST', '/v1/buildings', body);

  /// Kodu olmayan tüm dairelere katılım kodu üretir. Her öğe:
  /// {apartment_id, apartment_number, code: "ABCD-EFGH", expires_at}
  Future<List<Map<String, dynamic>>> issueJoinCodes(String buildingId) async {
    final j = await _asStaff('POST', '/v1/buildings/$buildingId/join-codes',
        {'only_missing': true});
    return [for (final x in j as List) x as Map<String, dynamic>];
  }

  /// Yöneticinin binaları (GET /v1/buildings/mine).
  Future<List<Map<String, dynamic>>> myBuildings() async {
    final j = await _asStaff('GET', '/v1/buildings/mine');
    return [for (final x in j as List) x as Map<String, dynamic>];
  }

  /// Dairelerin kayıt durumu (registered: o daireye biri katıldı mı).
  Future<List<Map<String, dynamic>>> buildingApartments(String buildingId) async {
    final j = await _asStaff('GET', '/v1/buildings/$buildingId/apartments');
    return [for (final x in j as List) x as Map<String, dynamic>];
  }

  /// Demo deprem: sunucu geliştirme modundaysa "simüle resmî tetikleme"
  /// (is_simulated: true). Değilse yönetici olayı elle başlatır. Aktif olay
  /// varsa sunucu 409 döner; o zaman mevcut olay kullanılır.
  Future<Map<String, dynamic>> startDemoQuake(String buildingId) async {
    try {
      return await authorized(
          'POST', '/v1/dev/buildings/$buildingId/simulated-trigger', {
        'kind': 'earthquake',
        'external_ref': 'demo-${DateTime.now().millisecondsSinceEpoch}',
      });
    } on ApiException catch (e) {
      if (e.statusCode != 404) rethrow;
    }
    try {
      return await authorized(
          'POST', '/v1/buildings/$buildingId/events', {'kind': 'earthquake'});
    } on ApiException catch (e) {
      if (e.statusCode != 409) rethrow;
      final a = await authorized('GET', '/v1/buildings/$buildingId/events/active');
      return a['event'] as Map<String, dynamic>;
    }
  }

  Future<void> closeEvent(String buildingId, String eventId) =>
      authorized('POST', '/v1/buildings/$buildingId/events/$eventId/close');

  /// Yönetici / ekip haritası: isimsiz kişi noktaları + özet.
  Future<Map<String, dynamic>> rollCallMap(String buildingId) =>
      authorized('GET', '/v1/buildings/$buildingId/roll-call/map');

  // --- Demo akışı: sakin ---------------------------------------------------------

  /// Yakındaki binalarda (aktif olay) yardım isteyenler. İsimsiz; konum saklanmaz.
  Future<Map<String, dynamic>> nearbyHelp(double latitude, double longitude,
      {int radiusM = 1000}) async {
    final j = await _asResident('POST', '/v1/help-map/nearby',
        {'latitude': latitude, 'longitude': longitude, 'radius_m': radiusM});
    return j as Map<String, dynamic>;
  }

  /// Binadaki aktif olay (yoksa null). Sakin cihazı oturumuyla.
  Future<Map<String, dynamic>?> activeEvent(String buildingId) async {
    final j = await _asResident('GET', '/v1/buildings/$buildingId/events/active')
        as Map<String, dynamic>;
    return j['event'] as Map<String, dynamic>?;
  }

  /// Yoklama bildirimi. [location] yalnızca kişi "konumumla gönder" seçtiyse.
  /// [id] telefonda üretilir; aynı bildirim tekrar gönderilirse iki kez sayılmaz.
  Future<Map<String, dynamic>> submitCheckIn({
    required String id,
    required String buildingId,
    required String memberId,
    required String status, // safe | needs_help | not_in_building
    String? note,
    double? latitude,
    double? longitude,
    double? accuracyM,
  }) async {
    final j = await _asResident('POST', '/v1/buildings/$buildingId/check-ins', {
      'id': id,
      'subject_member_id': memberId,
      'status': status,
      if (note != null && note.isNotEmpty) 'note': note,
      if (latitude != null && longitude != null)
        'location': {
          'latitude': latitude,
          'longitude': longitude,
          if (accuracyM != null) 'accuracy_m': accuracyM,
        },
      'reported_at': DateTime.now().toUtc().toIso8601String(),
    });
    return j as Map<String, dynamic>;
  }

  Future<String>? _staffInFlight;

  /// Yönetici oturumu yenileme; aynı anda gelen istekler tek yenilemeyi bekler.
  Future<String> _refreshStaff() =>
      _staffInFlight ??= _doRefreshStaff().whenComplete(() => _staffInFlight = null);

  Future<String> _doRefreshStaff() async {
    final saved = await _storage.read(_staffKey);
    if (saved == null) throw ApiException(401, 'Giriş yapmanız gerekiyor.');
    try {
      final t = await _post('/v1/auth/refresh', {'refresh_token': saved});
      _saveStaff(t);
      return t['access_token'] as String;
    } on ApiException catch (e) {
      if (e.statusCode == 401) await _storage.delete(_staffKey);
      rethrow;
    }
  }

  ApiUser _saveStaff(Map<String, dynamic> t) {
    _staffAccess = t['access_token'] as String;
    unawaited(_storage.write(_staffKey, t['refresh_token'] as String));
    return staffUser = ApiUser.fromJson(t['user'] as Map<String, dynamic>);
  }

  // --- HTTP ----------------------------------------------------------------------

  Future<Map<String, dynamic>> _post(String path, Map<String, dynamic>? body) =>
      _send('POST', path, body, null);

  Future<Map<String, dynamic>> _send(String method, String path,
      Map<String, dynamic>? body, String? access) async {
    final data = await _request(method, path, body, access);
    return data is Map<String, dynamic> ? data : <String, dynamic>{};
  }

  Future<Object?> _request(String method, String path,
      Map<String, dynamic>? body, String? access) async {
    final req = http.Request(method, Uri.parse('$baseUrl$path'));
    req.headers['Accept'] = 'application/json';
    if (access != null) req.headers['Authorization'] = 'Bearer $access';
    if (body != null) {
      req.headers['Content-Type'] = 'application/json';
      req.body = jsonEncode(body);
    }
    final http.Response res;
    try {
      res = await http.Response.fromStream(await _http.send(req).timeout(_timeout));
    } on TimeoutException {
      throw ApiOffline();
    } on http.ClientException {
      throw ApiOffline();
    }
    final text = utf8.decode(res.bodyBytes);
    final data = text.isEmpty ? <String, dynamic>{} : jsonDecode(text);
    if (res.statusCode >= 200 && res.statusCode < 300) return data;
    throw ApiException(res.statusCode, _message(res.statusCode, data));
  }

  static String _message(int status, Object? data) {
    if (data is Map && data['detail'] is String) return data['detail'] as String;
    if (status == 422) return 'Girilen bilgiler geçersiz.';
    if (status == 429) return 'Çok fazla deneme. Biraz sonra yeniden deneyin.';
    return 'Sunucu hatası ($status).';
  }
}
