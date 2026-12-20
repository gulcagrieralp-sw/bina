// Yakında yardım isteyenler: herkesin (kayıtsız kullanıcı dahil) gördüğü komşu haritası.
//
// Veri: POST /v1/help-map/nearby (telefonun konumu gövdede gider, sunucuda saklanmaz).
// - Yalnızca aktif yoklaması olan yakındaki binalar gelir.
// - Nokta yalnızca "yardım lazım" diyen kişiler içindir; isim, not, daire, telefon yok.
//   Kat numarası gelir. Güvende / yanıtsız kişiler yalnızca sayıdır.
// - "Yardım lazım" kişinin kendi (ya da hanesinin) bildirimidir; resmî doğrulama değildir.

import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../api/api_client.dart';
import 'geo.dart';
import 'live_map_screen.dart' show statusColor, statusText;

const _ink = Color(0xFF3D281E);
const _muted = Color(0xFF75695F);
const _paper = Color(0xFFF4F1EA);
const _card = Color(0xFFEBE6DC);
const _red = Color(0xFFC4271B);
const _me = Color(0xFF2563EB);

const _radiusM = 1000;

class NearbyHelpMapScreen extends StatefulWidget {
  const NearbyHelpMapScreen({super.key});

  @override
  State<NearbyHelpMapScreen> createState() => _NearbyHelpMapScreenState();
}

class _NearbyHelpMapScreenState extends State<NearbyHelpMapScreen> {
  final _map = MapController();
  GeoFix? _fix;
  DateTime? _fixAt;
  Map<String, dynamic>? _data;
  String? _error;
  Timer? _timer;
  bool _centered = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _tick();
    _timer = Timer.periodic(const Duration(seconds: 5), (_) => _tick());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _tick() async {
    if (_busy) return;
    _busy = true;
    try {
      final stale = _fixAt == null ||
          DateTime.now().difference(_fixAt!) > const Duration(seconds: 30);
      if (stale) {
        try {
          _fix = await currentFix();
          _fixAt = DateTime.now();
        } on GeoError catch (e) {
          if (_fix == null) {
            if (mounted) setState(() => _error = e.message);
            return;
          }
        }
      }
      final f = _fix!;
      final d = await ApiClient.instance.nearbyHelp(f.latitude, f.longitude, radiusM: _radiusM);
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
    } finally {
      _busy = false;
    }
  }

  List<Map<String, dynamic>> get _buildings =>
      [for (final b in (_data?['buildings'] as List? ?? const [])) b as Map<String, dynamic>];

  LatLng _ll(Map<String, dynamic> m) =>
      LatLng((m['latitude'] as num).toDouble(), (m['longitude'] as num).toDouble());

  LatLng? get _meLL => _fix == null ? null : LatLng(_fix!.latitude, _fix!.longitude);

  int get _helpCount =>
      _buildings.fold(0, (n, b) => n + (b['help_points'] as List).length);

  void _centerOnce() {
    if (_centered || _meLL == null) return;
    final pts = [
      _meLL!,
      for (final b in _buildings) ...[
        _ll(b),
        for (final p in b['help_points'] as List) _ll(p as Map<String, dynamic>),
      ],
    ];
    _centered = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (pts.length == 1) {
        _map.move(pts.first, 16);
      } else {
        _map.fitCamera(CameraFit.coordinates(
            coordinates: pts, padding: const EdgeInsets.all(60), maxZoom: 18));
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: _paper,
      appBar: AppBar(
        backgroundColor: _paper,
        foregroundColor: _ink,
        title: const Text('Yakında yardım isteyenler',
            style: TextStyle(fontWeight: FontWeight.bold)),
      ),
      body: Column(children: [
        _banner(),
        if (_error != null)
          Container(
            width: double.infinity,
            color: const Color(0xFFFFE9DE),
            padding: const EdgeInsets.all(8),
            child: Text(_error!, style: const TextStyle(color: _ink, fontSize: 12)),
          ),
        Expanded(flex: 5, child: _mapView()),
        Expanded(flex: 4, child: _list()),
      ]),
    );
  }

  Widget _banner() {
    final n = _helpCount;
    final any = _buildings.isNotEmpty;
    final text = _data == null
        ? 'Konumun alınıyor…'
        : n > 0
            ? '$n kişi yakında yardım istiyor'
            : any
                ? 'Yakındaki binalarda yoklama sürüyor · yardım isteyen yok'
                : '1 km içinde aktif yoklama yok';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
      color: n > 0 ? _red : _card,
      child: Row(children: [
        Icon(n > 0 ? Icons.sos_rounded : Icons.info_outline_rounded,
            color: n > 0 ? Colors.white : _muted),
        const SizedBox(width: 8),
        Expanded(
            child: Text(text,
                style: TextStyle(
                    color: n > 0 ? Colors.white : _ink, fontWeight: FontWeight.bold))),
      ]),
    );
  }

  Widget _mapView() {
    final me = _meLL;
    if (me == null) {
      return Center(
        child: _error != null
            ? Padding(
                padding: const EdgeInsets.all(24),
                child: Text(_error!, textAlign: TextAlign.center,
                    style: const TextStyle(color: _muted)),
              )
            : const CircularProgressIndicator(),
      );
    }
    final circles = <CircleMarker>[
      CircleMarker(
          point: me,
          radius: _radiusM.toDouble(),
          useRadiusInMeter: true,
          color: _me.withValues(alpha: .04),
          borderColor: _me.withValues(alpha: .35),
          borderStrokeWidth: 1.5),
    ];
    final markers = <Marker>[];
    for (final b in _buildings) {
      markers.add(Marker(
          point: _ll(b),
          width: 34,
          height: 34,
          child: const Icon(Icons.apartment_rounded, color: _ink, size: 30)));
      for (final p in (b['help_points'] as List).cast<Map<String, dynamic>>()) {
        final at = _ll(p);
        for (final (r, a) in [(70.0, .12), (42.0, .2), (22.0, .32)]) {
          circles.add(CircleMarker(
              point: at, radius: r, useRadiusInMeter: true, color: _red.withValues(alpha: a)));
        }
        if (p['location_source'] == 'shared') {
          markers.add(Marker(
              point: at,
              width: 36,
              height: 36,
              alignment: Alignment.topCenter,
              child: const Icon(Icons.location_on_rounded, color: _red, size: 36)));
        }
      }
    }
    markers.add(Marker(
      point: me,
      width: 22,
      height: 22,
      child: Container(
        decoration: BoxDecoration(
            color: _me,
            shape: BoxShape.circle,
            border: Border.all(color: Colors.white, width: 3),
            boxShadow: const [BoxShadow(blurRadius: 4, color: Colors.black26)]),
      ),
    ));
    return FlutterMap(
      mapController: _map,
      options: MapOptions(initialCenter: me, initialZoom: 16),
      children: [
        ...osmLayers(),
        CircleLayer(circles: circles),
        MarkerLayer(markers: markers),
        osmAttribution(),
      ],
    );
  }

  Widget _list() {
    if (_data == null) return const SizedBox.shrink();
    final bs = _buildings;
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        if (bs.isEmpty)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 12),
            child: Text('Şu an çevrende yoklaması süren kayıtlı bina yok. Ekran 5 saniyede bir '
                'yenilenir.', style: TextStyle(color: _muted)),
          ),
        for (final b in bs) _buildingCard(b),
        const SizedBox(height: 10),
        const Text(
            'Yalnızca "yardım lazım" diyenlerin yeri gösterilir; isim, not ve daire numarası '
            'gösterilmez. Kişi konum paylaşmadıysa binanın konumu kullanılır. Bu bildirimler '
            'kişilerin kendi beyanıdır, resmî doğrulama değildir. Kendini tehlikeye atma; '
            'acil durumda 112\'yi ara.',
            style: TextStyle(color: _muted, fontSize: 11, height: 1.45)),
      ],
    );
  }

  Widget _buildingCard(Map<String, dynamic> b) {
    final ev = b['event'] as Map<String, dynamic>;
    final s = b['summary'] as Map<String, dynamic>;
    final pts = (b['help_points'] as List).cast<Map<String, dynamic>>();
    final tag = ev['is_simulated'] == true
        ? 'DEMO DEPREM (simülasyon)'
        : ev['kind'] == 'drill'
            ? 'TATBİKAT'
            : 'DEPREM YOKLAMASI';
    String chip(String k) => '${statusText(k)}: ${(s[k] as num?)?.toInt() ?? 0}';
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: _card, borderRadius: BorderRadius.circular(14)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(
            child: Text(b['name'] as String,
                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16, color: _ink)),
          ),
          Text('${b['distance_m']} m',
              style: const TextStyle(fontWeight: FontWeight.w700, color: _ink)),
        ]),
        Text('${b['street']} No ${b['door_no']} · $tag',
            style: const TextStyle(color: _muted, fontSize: 12)),
        const SizedBox(height: 6),
        Text('${chip('needs_help')} · ${chip('safe')} · ${chip('no_response')}'
            '${((s['danger'] as num?) ?? 0) > 0 ? ' · ${chip('danger')}' : ''}',
            style: const TextStyle(color: _ink, fontSize: 12)),
        for (final p in pts) ...[
          const SizedBox(height: 8),
          InkWell(
            onTap: () => _map.move(_ll(p), 18),
            child: Row(children: [
              Icon(Icons.sos_rounded, color: statusColor('needs_help')),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                    'Yardım lazım · ${p['floor_number']}. kat · '
                    '${p['location_source'] == 'shared' ? 'konumunu paylaştı' : 'binanın konumu'}'
                    '${_since(p['since'] as String?)}',
                    style: const TextStyle(
                        color: _red, fontWeight: FontWeight.w600, fontSize: 13)),
              ),
              const Icon(Icons.my_location_rounded, color: _ink, size: 20),
            ]),
          ),
        ],
      ]),
    );
  }

  String _since(String? iso) {
    if (iso == null) return '';
    final t = DateTime.tryParse(iso)?.toLocal();
    if (t == null) return '';
    return ' · ${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
  }
}
