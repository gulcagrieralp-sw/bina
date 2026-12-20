// Binada yoklama (deprem olayı) başladı mı? Sunucuya birkaç saniyede bir sorar.
//
// Neden: Firebase (FCM) yapılandırılmadan da demo çalışsın. Uygulama açıkken (ya da arka
// planda kısa süre) olay başlayınca telefon alarm sesiyle bildirim gösterir ve afet moduna
// geçer. Uygulama tamamen kapalıysa bu yol çalışmaz; o durum için FCM gerekir (docs/push.md).

import 'dart:async';

import 'package:flutter/foundation.dart';

import '../api/api_client.dart';
import '../push/push_service.dart';

/// Kişinin binasında süren yoklama.
class ActiveRollcall {
  const ActiveRollcall({
    required this.buildingId,
    required this.buildingName,
    required this.eventId,
    required this.memberId,
    required this.simulated,
    required this.kind,
  });
  final String buildingId;
  final String buildingName;
  final String eventId;
  final String memberId; // yoklamada "kendim"
  final bool simulated; // demo / simülasyon olayı
  final String kind; // earthquake | drill
}

class RollcallWatcher {
  RollcallWatcher._();
  static final instance = RollcallWatcher._();

  static const interval = Duration(seconds: 3);

  final active = ValueNotifier<ActiveRollcall?>(null);

  /// Yeni bir olay ilk görüldüğünde (afet moduna geçmek için).
  final _started = StreamController<ActiveRollcall>.broadcast();
  Stream<ActiveRollcall> get started => _started.stream;

  final _seen = <String>{};
  Timer? _timer;
  List<MyHousehold> _households = const [];
  DateTime _householdsAt = DateTime.fromMillisecondsSinceEpoch(0);
  bool _busy = false;

  void start() {
    _timer ??= Timer.periodic(interval, (_) => _tick());
    _tick();
  }

  /// Katılımdan hemen sonra hane listesini yenilemek için.
  void refreshHouseholds() {
    _householdsAt = DateTime.fromMillisecondsSinceEpoch(0);
    _tick();
  }

  Future<void> _tick() async {
    if (_busy) return;
    _busy = true;
    try {
      final api = ApiClient.instance;
      if (DateTime.now().difference(_householdsAt) > const Duration(seconds: 20)) {
        _households = await api.myHouseholds();
        _householdsAt = DateTime.now();
      }
      ActiveRollcall? found;
      for (final h in _households) {
        final ev = await api.activeEvent(h.buildingId);
        if (ev == null || ev['status'] != 'active') continue;
        found = ActiveRollcall(
          buildingId: h.buildingId,
          buildingName: h.buildingName,
          eventId: ev['id'] as String,
          memberId: h.myMemberId,
          simulated: ev['is_simulated'] as bool? ?? false,
          kind: ev['kind'] as String? ?? 'earthquake',
        );
        break;
      }
      active.value = found;
      if (found != null && _seen.add(found.eventId)) {
        await PushService.instance.showRollcallAlarm(
          eventId: found.eventId,
          buildingId: found.buildingId,
          drill: found.kind == 'drill',
          simulated: found.simulated,
        );
        _started.add(found);
      }
    } catch (_) {
      // Sunucuya ulaşılamadı ya da cihaz bir binaya bağlı değil: sessizce sonra tekrar dene.
    } finally {
      _busy = false;
    }
  }
}
