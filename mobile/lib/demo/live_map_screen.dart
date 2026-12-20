// Yönetici canlı yoklama haritası: gerçek harita (OpenStreetMap) üzerinde ısı haritası.
//
// Veri: GET /v1/buildings/{id}/roll-call/map (3 sn'de bir). İsim, telefon, sağlık bilgisi
// gelmez; yalnızca daire / kat, durum, kaynak ve (kişi paylaştıysa) konum.
// - Kişi "konumumla gönder" dediyse nokta o an telefonun yeridir (iğne ile işaretlenir).
// - Paylaşmadıysa nokta binanın kayıtlı konumudur.
// "Tehlikede" (danger) kişinin kendi cevabı değildir: süre dolup hiç bilgi gelmeyince sistem
// gösterir, doğrulanmamıştır.

import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../api/api_client.dart';
import 'geo.dart';

const _ink = Color(0xFF3D281E);
const _muted = Color(0xFF75695F);
const _paper = Color(0xFFF4F1EA);
const _card = Color(0xFFEBE6DC);

Color statusColor(String s) => switch (s) {
      'safe' => const Color(0xFF15803D),
      'probably_safe' => const Color(0xFF65A30D),
      'needs_help' => const Color(0xFFC4271B),
      'danger' => const Color(0xFFB42318),
      'not_in_building' => const Color(0xFF2563EB),
      _ => const Color(0xFF687280), // no_response
    };

String statusText(String s) => switch (s) {
      'safe' => 'Güvende',
      'probably_safe' => 'Muhtemelen güvende',
      'needs_help' => 'Yardım lazım',
      'danger' => 'Tehlikede (sistem)',
      'not_in_building' => 'Binada değil',
      _ => 'Yanıt yok',
    };

/// Isı yoğunluğu: yardım / tehlike en sıcak, güvende en soğuk.
double _heatWeight(String s) => switch (s) {
      'needs_help' => 1.0,
      'danger' => 0.9,
      'no_response' => 0.45,
      'probably_safe' => 0.25,
      'safe' => 0.2,
      _ => 0.15,
    };

class ManagerLiveMapScreen extends StatefulWidget {
  const ManagerLiveMapScreen(
      {super.key, required this.buildingId, required this.buildingName});
  final String buildingId;
  final String buildingName;

  @override
  State<ManagerLiveMapScreen> createState() => _ManagerLiveMapScreenState();
}

class _ManagerLiveMapScreenState extends State<ManagerLiveMapScreen> {
  final _map = MapController();
  Map<String, dynamic>? _data;
  String? _error;
  Timer? _timer;
  bool _centered = false;
  bool _closing = false;
  bool _starting = false;

  Future<void> _startQuake() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Demo deprem başlatılsın mı?'),
        content: const Text('Gerçek deprem algılaması değildir. Sakinlerin telefonlarında '
            'yoklama başlar ve alarm çalar.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Vazgeç')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Başlat')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() => _starting = true);
    try {
      await ApiClient.instance.startDemoQuake(widget.buildingId);
      await _load();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e')));
      }
    } finally {
      if (mounted) setState(() => _starting = false);
    }
  }

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(const Duration(seconds: 3), (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final d = await ApiClient.instance.rollCallMap(widget.buildingId);
      if (!mounted) return;
      setState(() {
        _data = d;
        _error = null;
      });
      _centerOnce();
    } on ApiOffline {
      if (mounted) setState(() => _error = 'Sunucuya ulaşılamadı. Tekrar deneniyor…');
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  LatLng? get _buildingLatLng {
    final b = _data?['building'] as Map<String, dynamic>?;
    if (b == null || b['latitude'] == null) return null;
    return LatLng((b['latitude'] as num).toDouble(), (b['longitude'] as num).toDouble());
  }

  List<Map<String, dynamic>> get _points =>
      [for (final p in (_data?['points'] as List? ?? const [])) p as Map<String, dynamic>];

  void _centerOnce() {
    if (_centered) return;
    final pts = [
      if (_buildingLatLng != null) _buildingLatLng!,
      for (final p in _points)
        LatLng((p['latitude'] as num).toDouble(), (p['longitude'] as num).toDouble()),
    ];
    if (pts.isEmpty) return;
    _centered = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (pts.length == 1) {
        _map.move(pts.first, 17);
      } else {
        _map.fitCamera(CameraFit.coordinates(
            coordinates: pts, padding: const EdgeInsets.all(60), maxZoom: 18));
      }
    });
  }

  Future<void> _closeEvent() async {
    final ev = _data?['event'] as Map<String, dynamic>?;
    if (ev == null) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Olayı kapat?'),
        content: const Text('Yoklama kapanır; sakinler yeni bildirim gönderemez.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Vazgeç')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Kapat')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() => _closing = true);
    try {
      await ApiClient.instance.closeEvent(widget.buildingId, ev['id'] as String);
      await _load();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e')));
      }
    } finally {
      if (mounted) setState(() => _closing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ev = _data?['event'] as Map<String, dynamic>?;
    final summary = (_data?['summary'] as Map<String, dynamic>?) ?? const {};
    final active = ev != null && ev['status'] == 'active';
    return Scaffold(
      backgroundColor: _paper,
      floatingActionButton: (_data != null && !active)
          ? FloatingActionButton.extended(
              onPressed: _starting ? null : _startQuake,
              backgroundColor: const Color(0xFFC4271B),
              foregroundColor: Colors.white,
              icon: const Icon(Icons.warning_amber_rounded),
              label: Text(_starting ? 'Başlatılıyor…' : 'Demo deprem başlat'),
            )
          : null,
      appBar: AppBar(
        backgroundColor: _paper,
        foregroundColor: _ink,
        title: Text(widget.buildingName,
            style: const TextStyle(fontWeight: FontWeight.bold)),
        actions: [
          if (active)
            TextButton(
                onPressed: _closing ? null : _closeEvent,
                child: const Text('Olayı kapat')),
        ],
      ),
      body: Column(children: [
        _banner(ev),
        if (_error != null)
          Container(
            width: double.infinity,
            color: const Color(0xFFFFE9DE),
            padding: const EdgeInsets.all(8),
            child: Text(_error!, style: const TextStyle(color: _ink, fontSize: 12)),
          ),
        _counts(summary),
        Expanded(flex: 5, child: _mapView()),
        Expanded(flex: 4, child: _list()),
      ]),
    );
  }

  Widget _banner(Map<String, dynamic>? ev) {
    final active = ev != null && ev['status'] == 'active';
    final simulated = ev?['is_simulated'] == true;
    final text = ev == null
        ? 'Aktif olay yok'
        : active
            ? (simulated
                ? 'DEMO DEPREM (simülasyon) · yoklama sürüyor'
                : ev['kind'] == 'drill'
                    ? 'TATBİKAT · yoklama sürüyor'
                    : 'DEPREM YOKLAMASI · elle başlatıldı')
            : 'Olay kapandı';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
      color: active ? const Color(0xFFC4271B) : _card,
      child: Row(children: [
        Icon(active ? Icons.warning_amber_rounded : Icons.info_outline_rounded,
            color: active ? Colors.white : _muted),
        const SizedBox(width: 8),
        Expanded(
          child: Text(text,
              style: TextStyle(
                  color: active ? Colors.white : _ink,
                  fontWeight: FontWeight.bold,
                  letterSpacing: .3)),
        ),
      ]),
    );
  }

  Widget _counts(Map<String, dynamic> s) {
    Widget chip(String key) {
      final n = (s[key] as num?)?.toInt() ?? 0;
      return Container(
        margin: const EdgeInsets.only(right: 6),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: statusColor(key).withValues(alpha: n > 0 ? .15 : .06),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: statusColor(key).withValues(alpha: .4)),
        ),
        child: Text('${statusText(key)}: $n',
            style: TextStyle(
                color: statusColor(key), fontWeight: FontWeight.w700, fontSize: 12)),
      );
    }

    return SizedBox(
      height: 46,
      child: ListView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        children: [
          chip('needs_help'),
          chip('danger'),
          chip('safe'),
          chip('no_response'),
          chip('probably_safe'),
          chip('not_in_building'),
        ],
      ),
    );
  }

  Widget _mapView() {
    final b = _buildingLatLng;
    final pts = _points;
    if (_data == null) return const Center(child: CircularProgressIndicator());
    if (b == null && pts.isEmpty) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text(
              'Binanın konumu kayıtlı değil ve kimse konum paylaşmadı; haritada gösterilecek '
              'nokta yok.',
              textAlign: TextAlign.center,
              style: TextStyle(color: _muted)),
        ),
      );
    }
    final circles = <CircleMarker>[];
    for (final p in pts) {
      final at = LatLng((p['latitude'] as num).toDouble(), (p['longitude'] as num).toDouble());
      final st = p['status'] as String;
      final c = statusColor(st);
      final w = _heatWeight(st);
      // Isı lekesi: içe doğru koyulaşan halkalar. Üst üste binen noktalar daha "sıcak".
      for (final (r, a) in [(60.0, .10), (38.0, .16), (20.0, .26)]) {
        circles.add(CircleMarker(
            point: at,
            radius: r * (0.6 + w),
            useRadiusInMeter: true,
            color: c.withValues(alpha: a * (0.5 + w))));
      }
    }
    final markers = <Marker>[
      if (b != null)
        Marker(
          point: b,
          width: 34,
          height: 34,
          child: const Icon(Icons.apartment_rounded, color: _ink, size: 30),
        ),
      for (final p in pts.where((p) => p['location_source'] == 'shared'))
        Marker(
          point: LatLng((p['latitude'] as num).toDouble(), (p['longitude'] as num).toDouble()),
          width: 36,
          height: 36,
          alignment: Alignment.topCenter,
          child: Icon(Icons.location_on_rounded,
              color: statusColor(p['status'] as String), size: 36),
        ),
    ];
    return FlutterMap(
      mapController: _map,
      options: MapOptions(initialCenter: b ?? const LatLng(40.7569, 30.3781), initialZoom: 16),
      children: [
        ...osmLayers(),
        CircleLayer(circles: circles),
        MarkerLayer(markers: markers),
        osmAttribution(),
      ],
    );
  }

  Widget _list() {
    final pts = [..._points]..sort((a, b) =>
        _heatWeight(b['status'] as String).compareTo(_heatWeight(a['status'] as String)));
    final unplaced = (_data?['unplaced'] as num?)?.toInt() ?? 0;
    return Container(
      color: _paper,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 20),
        children: [
          const Text('Kişiler (isimsiz)',
              style: TextStyle(color: _ink, fontWeight: FontWeight.bold, fontSize: 15)),
          const SizedBox(height: 6),
          if (pts.isEmpty && _data != null)
            const Text('Binada kayıtlı sakin yok.', style: TextStyle(color: _muted)),
          for (final p in pts) _row(p),
          if (unplaced > 0)
            Text('$unplaced kişinin konumu bilinmiyor (bina konumu kayıtlı değil).',
                style: const TextStyle(color: _muted, fontSize: 12)),
          const SizedBox(height: 8),
          const Text(
              'Konum yalnızca kişi "konumumla gönder" dediyse paylaşılır; diğerleri binanın '
              'konumunda gösterilir. "Tehlikede", süre dolup hiç bilgi gelmediği için sistemin '
              'gösterdiği doğrulanmamış bir uyarıdır; enkaz anlamına gelmez.',
              style: TextStyle(color: _muted, fontSize: 11, height: 1.4)),
        ],
      ),
    );
  }

  Widget _row(Map<String, dynamic> p) {
    final st = p['status'] as String;
    final shared = p['location_source'] == 'shared';
    final at = p['last_update_at'] as String?;
    final t = at == null ? '' : DateTime.parse(at).toLocal();
    final time = t is DateTime
        ? ' · ${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}'
        : '';
    final floor = (p['floor_number'] as num).toInt();
    final source = switch (p['source']) {
      'self' => 'kendisi',
      'household' => 'hanesi',
      'neighbor' => 'komşu (doğrulanmamış)',
      'rescue_team' => 'ekip',
      'system' => 'sistem',
      _ => null,
    };
    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: _card,
        borderRadius: BorderRadius.circular(12),
        border: Border(left: BorderSide(color: statusColor(st), width: 4)),
      ),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Daire ${p['apartment_number']} · ${floor == 0 ? 'Zemin' : '$floor. kat'}',
                style: const TextStyle(color: _ink, fontWeight: FontWeight.w600)),
            const SizedBox(height: 2),
            Text(
                '${statusText(st)}${source == null ? '' : ' · $source'}$time'
                '${shared ? ' · konum paylaşıldı' : ''}',
                style: TextStyle(color: statusColor(st), fontSize: 12)),
          ]),
        ),
        if (shared)
          IconButton(
            tooltip: 'Haritada göster',
            icon: const Icon(Icons.my_location_rounded, color: _ink),
            onPressed: () => _map.move(
                LatLng((p['latitude'] as num).toDouble(), (p['longitude'] as num).toDouble()),
                18),
          ),
      ]),
    );
  }
}
