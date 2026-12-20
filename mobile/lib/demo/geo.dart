// Telefonun konumu ve gerçek harita (OpenStreetMap) parçaları.
//
// Konum yalnızca kişi istediğinde alınır: yöneticinin bina konumunu seçmesi ve sakinin
// "konumumla gönder" demesi. Arka planda konum izlenmez.

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';

class GeoFix {
  const GeoFix(this.latitude, this.longitude, this.accuracyM);
  final double latitude;
  final double longitude;
  final double? accuracyM;
  LatLng get latLng => LatLng(latitude, longitude);
}

class GeoError implements Exception {
  GeoError(this.message);
  final String message;
  @override
  String toString() => message;
}

/// Telefonun şu anki konumu. İzin yoksa ister; alınamazsa [GeoError].
Future<GeoFix> currentFix() async {
  if (!await Geolocator.isLocationServiceEnabled()) {
    throw GeoError('Telefonun konum servisi kapalı.');
  }
  var perm = await Geolocator.checkPermission();
  if (perm == LocationPermission.denied) {
    perm = await Geolocator.requestPermission();
  }
  if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
    throw GeoError('Konum izni verilmedi.');
  }
  try {
    // Android'de doğrudan GPS (LocationManager): Google'ın "Konum Doğruluğu" onayını
    // açtırmaz, konum Google'a gönderilmez.
    final settings = defaultTargetPlatform == TargetPlatform.android
        ? AndroidSettings(
            accuracy: LocationAccuracy.high,
            forceLocationManager: true,
            timeLimit: const Duration(seconds: 12))
        : const LocationSettings(
            accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 12));
    final p = await Geolocator.getCurrentPosition(locationSettings: settings);
    return GeoFix(p.latitude, p.longitude, p.accuracy);
  } catch (_) {
    final last = await Geolocator.getLastKnownPosition(forceAndroidLocationManager: true);
    if (last != null) return GeoFix(last.latitude, last.longitude, last.accuracy);
    throw GeoError('Konum alınamadı. Açık alanda tekrar dene.');
  }
}

/// OpenStreetMap karo katmanı + zorunlu atıf. (Kullanım politikası: düşük hacim, uygulama
/// kimliği User-Agent'ta; demo için uygundur, üretimde kendi karo sağlayıcınız gerekir.)
List<Widget> osmLayers() => [
      TileLayer(
        urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        userAgentPackageName: 'com.example.bina_karti',
        maxZoom: 19,
      ),
    ];

Widget osmAttribution() => SimpleAttributionLayer.singleLink(
      text: '© OpenStreetMap katkıcıları',
      backgroundColor: const Color(0xCCFFFFFF),
    );
