"""B. Yoklama birleştirme — Bölüm 1.1-1.4'teki güncel kural.

Kural:
  1. Önce kaynak seviyesi: ekip (4) > kendisi (3) > hane / komşu (2) > dışarıdan (1).
  2. Aynı seviyede farklı cihazlar çelişirse KÖTÜ olan kazanır (son gelen değil).
  3. Seviye 2 ve 1'den gelen "güvende" en fazla "muhtemelen güvende" yazılır; tek istisna
     telefonsuz kişi kuralıdır (aynı haneden, kendisi güvende olan üye "Yanımda" dedi).
  4. Eşitlikte cihaz kimliği sırası belirler.

Bir cihazın aynı kişi hakkındaki yeni bildirimi kendi eski bildiriminin yerine geçer
(kişi "yardım lazım" dedikten sonra kurtarılınca "güvendeyim" diyebilmeli). Çelişki
kuralı yalnızca FARKLI cihazlar arasında uygulanır.

Sonuç yalnızca bildirim KÜMESİNE bağlıdır: kayıtlar hangi sırayla ve kaç kez gelirse
gelsin her telefon aynı tabloyu bulur (değişmeli, birleşmeli, tekrara dayanıklı).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime

from .config import SOURCE_LEVEL, STATUS_SEVERITY
from ..models.domain import Mark, Person, PersonState, Report, Role, Status


def level_of(report: Report) -> int:
    return SOURCE_LEVEL[report.reporter_role.value]


def effective_status(report: Report, subject: Person) -> Status:
    """Bildirimin kaynağına göre yazılabilecek en iyi durum (Bölüm 1.2)."""
    if report.reporter_role in (Role.TEAM, Role.SELF):
        return report.status
    if report.status != Status.SAFE:
        return report.status
    phoneless_rule = (
        report.reporter_role == Role.HOUSEHOLD
        and not subject.has_phone
        and report.reporter_self_status == Status.SAFE
    )
    return Status.SAFE if phoneless_rule else Status.PROBABLY_SAFE


def _latest_per_device(reports: Iterable[Report]) -> list[Report]:
    unique = {r.id: r for r in reports}  # aynı UUID iki kez gelirse tek sayılır
    latest: dict[tuple[str, str], Report] = {}
    for r in unique.values():
        key = (r.subject_person_id, r.reporter_device_id)
        cur = latest.get(key)
        if cur is None or (r.ts, r.id) > (cur.ts, cur.id):
            latest[key] = r
    return list(latest.values())


def merge(reports: Iterable[Report], people: Mapping[str, Person]) -> dict[str, PersonState]:
    """Her kişi için tek ve tutarlı durum. Kaydı hiç gelmeyen kişi 'haber yok'."""
    best: dict[str, tuple[tuple, Report, Status]] = {}
    for r in _latest_per_device(reports):
        subject = people.get(r.subject_person_id)
        if subject is None:
            continue
        eff = effective_status(r, subject)
        key = (level_of(r), STATUS_SEVERITY[eff.value], r.reporter_device_id)
        cur = best.get(r.subject_person_id)
        if cur is None or key > cur[0]:
            best[r.subject_person_id] = (key, r, eff)

    result: dict[str, PersonState] = {}
    for pid in people:
        if pid in best:
            _, r, eff = best[pid]
            result[pid] = PersonState(pid, eff, r, eff == Status.PROBABLY_SAFE)
        else:
            result[pid] = PersonState(pid, Status.NO_NEWS)
    return result


def rollcall_reports(
    reporter: Person,
    reporter_device_id: str,
    self_status: Status,
    marks: Mapping[str, Mark],
    people: Mapping[str, Person],
    ts: datetime,
    make_id: Callable[[str], str],
    reporter_name: str | None = None,
    reporter_unit: str | None = None,
) -> list[Report]:
    """Yoklama ekranındaki tek gönderimi bildirimlere çevirir (Bölüm 1.1, 1.3).

    - Kişi önce kendi durumunu seçer: güvende / yardım lazım / binada değildim (outside).
    - Hanesindeki diğerleri için: Yanımda → kendi durumunu alır; Dışarıda → outside;
      Görmedim → bildirim üretilmez. İşaretlenmeyen kişi de bildirimsiz kalır ve
      birleştirmede 'haber yok' sayılır; kimse sessizce listeden düşmez.
    """
    if self_status not in (Status.SAFE, Status.NEEDS_HELP, Status.OUTSIDE):
        raise ValueError("Kendi durumu güvende, yardım lazım ya da binada değildim olmalı")

    out = [
        Report(
            id=make_id(reporter.id),
            subject_person_id=reporter.id,
            reporter_device_id=reporter_device_id,
            reporter_role=Role.SELF,
            status=self_status,
            ts=ts,
            reporter_self_status=self_status,
            reporter_name=reporter_name,
            reporter_unit=reporter_unit,
        )
    ]
    for pid, mark in marks.items():
        subject = people.get(pid)
        if subject is None or pid == reporter.id:
            continue
        if not subject.shares_household(reporter):
            raise ValueError("Yoklamada yalnızca kendi hanendeki kişiler işaretlenir")
        if mark == Mark.NOT_SEEN:
            continue
        status = self_status if mark == Mark.WITH_ME else Status.OUTSIDE
        out.append(
            Report(
                id=make_id(pid),
                subject_person_id=pid,
                reporter_device_id=reporter_device_id,
                reporter_role=Role.HOUSEHOLD,
                status=status,
                ts=ts,
                reporter_self_status=self_status,
                reporter_name=reporter_name,
                reporter_unit=reporter_unit,
            )
        )
    return out


def source_label(state: PersonState, show_name: bool = True) -> str:
    """Komşu ekranı için kaynak satırı (Bölüm 1.5): 'Muhtemelen güvende · 3K'dan Ahmet bildirdi · 04:21'.

    Değişiklik notu 2: isim yalnızca aynı hanedekilere gösterilir. show_name=False iken
    'Muhtemelen güvende · 3K'dan bildirildi · 04:21' yazılır. Saat, ts'nin kendi saat
    diliminde yazılır; çağıran yerel saate çevirmiş olmalıdır."""
    names = {
        Status.SAFE: "Güvende",
        Status.PROBABLY_SAFE: "Muhtemelen güvende",
        Status.NO_NEWS: "Haber yok",
        Status.OUTSIDE: "Dışarıda",
        Status.NEEDS_HELP: "Yardım lazım",
    }
    head = names[state.status]
    r = state.source
    if r is None:
        return head
    if r.reporter_role == Role.SELF:
        who = "kendisi bildirdi"
    elif r.reporter_role == Role.TEAM:
        who = "ekip bildirdi"
    else:
        name = r.reporter_name if show_name else None
        if r.reporter_unit:
            who = f"{r.reporter_unit}'dan {name} bildirdi" if name else f"{r.reporter_unit}'dan bildirildi"
        else:
            who = f"{name} bildirdi" if name else "bir kişi bildirdi"
    return f"{head} · {who} · {r.ts:%H:%M}"
