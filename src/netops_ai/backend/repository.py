"""Short-lived synchronous sessions. No live ORM objects leave this module."""

from dataclasses import asdict

from sqlalchemy import Connection, Engine, select
from sqlalchemy.orm import joinedload, sessionmaker

from netops_ai.backend.models import Device, DiagnosticRun
from netops_ai.backend.schemas import DeviceRead, HistoryQuery, Pagination, RunRead
from netops_ai.network import DeviceTarget, InventoryError


class Repository:
    def __init__(self, engine: Engine | Connection) -> None:
        self.sessions = sessionmaker(engine)

    def health(self) -> None:
        with self.sessions() as session:
            session.execute(select(Device.id).limit(1))
            session.execute(select(DiagnosticRun.id).limit(1))

    def import_devices(self, targets: dict[str, DeviceTarget]) -> int:
        with self.sessions.begin() as session:
            existing = {
                row.device_id: row.target()
                for row in session.scalars(select(Device).where(Device.device_id.in_(targets)))
            }
            for name, target in targets.items():
                if name not in existing:
                    session.add(Device(**asdict(target)))
                elif existing[name] != target:
                    raise InventoryError("A registered device differs from the import.")
            return len(targets) - len(existing)

    def devices(self, page: Pagination) -> list[DeviceRead]:
        query = select(Device).order_by(Device.id).offset(page.offset).limit(page.limit)
        with self.sessions() as session:
            return [DeviceRead.model_validate(row) for row in session.scalars(query)]

    def device(self, device_id: str) -> DeviceRead | None:
        with self.sessions() as session:
            row = session.scalar(select(Device).where(Device.device_id == device_id))
            return DeviceRead.model_validate(row) if row else None

    def target(self, device_id: str) -> tuple[int, DeviceTarget] | None:
        with self.sessions() as session:
            row = session.scalar(select(Device).where(Device.device_id == device_id))
            return (row.id, row.target()) if row else None

    def save(self, run: DiagnosticRun) -> RunRead:
        with self.sessions.begin() as session:
            session.add(run)
            session.flush()
            return RunRead.model_validate(run)

    def history(self, page: HistoryQuery) -> list[RunRead]:
        query = select(DiagnosticRun).options(joinedload(DiagnosticRun.device))
        if page.device_id is not None:
            query = query.join(DiagnosticRun.device).where(Device.device_id == page.device_id)
        if page.diagnostic_type:
            query = query.where(DiagnosticRun.diagnostic_type == page.diagnostic_type)
        if page.outcome:
            success = DiagnosticRun.status == "success"
            query = query.where(success if page.outcome == "success" else ~success)
        query = query.order_by(DiagnosticRun.id.desc()).offset(page.offset).limit(page.limit)
        with self.sessions() as session:
            return [RunRead.model_validate(row) for row in session.scalars(query)]

    def run(self, run_id: int) -> RunRead | None:
        with self.sessions() as session:
            row = session.get(DiagnosticRun, run_id)
            return RunRead.model_validate(row) if row else None

    def recent(self, device_id: str) -> list[RunRead] | None:
        """Return a bounded snapshot, distinguishing unknown devices from empty history."""
        with self.sessions() as session:
            pk = session.scalar(select(Device.id).where(Device.device_id == device_id))
            if pk is None:
                return None
            query = (
                select(DiagnosticRun)
                .where(DiagnosticRun.device_pk == pk)
                .options(joinedload(DiagnosticRun.device))
                .order_by(DiagnosticRun.completed_at.desc(), DiagnosticRun.id.desc())
                .limit(20)
            )
            return [RunRead.model_validate(row) for row in session.scalars(query)]
