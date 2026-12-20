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
  ApiUser? staffUser;
  ApiUser? deviceUser;

  // --- Sakin: şifresiz cihaz kaydı ---------------------------------------------

  /// Uygulama açılışında çağrılır. Daha önce kayıt olunduysa oturumu yeniler,
  /// yoksa yeni cihaz hesabı açar. Kişisel veri gönderilmez.
  Future<ApiUser> ensureDevice() async {
    final saved = await _storage.read(_deviceKey);
    if (saved != null) {
      try {
        final t = await _post('/v1/auth/refresh', {'refresh_token': saved});
        await _storage.write(_deviceKey, t['refresh_token'] as String);
        return deviceUser = ApiUser.fromJson(t['user'] as Map<String, dynamic>);
      } on ApiException catch (e) {
        if (e.statusCode != 401) rethrow;
        await _storage.delete(_deviceKey); // oturum geçersiz: yeniden kaydol
      }
    }
    final t = await _post('/v1/auth/device', null);
    await _storage.write(_deviceKey, t['refresh_token'] as String);
    return deviceUser = ApiUser.fromJson(t['user'] as Map<String, dynamic>);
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
    _staffAccess ??= await _refreshStaff();
    try {
      return await _send(method, path, body, _staffAccess);
    } on ApiException catch (e) {
      if (e.statusCode != 401) rethrow;
      _staffAccess = await _refreshStaff();
      return _send(method, path, body, _staffAccess);
    }
  }

  Future<String> _refreshStaff() async {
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

  Future<Map<String, dynamic>> _send(
      String method, String path, Map<String, dynamic>? body, String? access) async {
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
    if (res.statusCode >= 200 && res.statusCode < 300) {
      return data is Map<String, dynamic> ? data : <String, dynamic>{};
    }
    throw ApiException(res.statusCode, _message(res.statusCode, data));
  }

  static String _message(int status, Object? data) {
    if (data is Map && data['detail'] is String) return data['detail'] as String;
    if (status == 422) return 'Girilen bilgiler geçersiz.';
    if (status == 429) return 'Çok fazla deneme. Biraz sonra yeniden deneyin.';
    return 'Sunucu hatası ($status).';
  }
}
