from datetime import datetime, timedelta
import logging
import random
import threading
import time
from typing import Optional
from src.application.claim_service import AutoClaimService

logger = logging.getLogger(__name__)


class SchedulerService:
    """Programador automático en segundo plano (Capa de Aplicación).
    Consulta periódicamente el canal @NomidorLeveling aplicando variación aleatoria (Jitter de horario)
    para no comportarse como un cron robótico que ejecuta al segundo exacto.
    """

    def __init__(
        self,
        claim_service: AutoClaimService,
        interval_hours: float = 6.0,
        jitter_minutes: float = 25.0,
    ) -> None:
        self.claim_service = claim_service
        self.interval_hours = max(1.0, interval_hours)
        self.jitter_minutes = max(0.0, jitter_minutes)

        self.enabled: bool = False
        self.next_run_at: Optional[str] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self, interval_hours: Optional[float] = None) -> None:
        if interval_hours is not None:
            self.interval_hours = max(1.0, float(interval_hours))

        if self.enabled and self._thread and self._thread.is_alive():
            return

        self.enabled = True
        self._stop_event.clear()
        self._schedule_next_timestamp()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.enabled = False
        self.next_run_at = None
        self._stop_event.set()

    def _schedule_next_timestamp(self) -> float:
        base_seconds = self.interval_hours * 3600.0
        jitter_sec = random.uniform(-self.jitter_minutes * 60.0, self.jitter_minutes * 60.0)
        wait_seconds = max(1800.0, base_seconds + jitter_sec)  # Mínimo 30 min por seguridad anti-ban
        next_dt = datetime.now() + timedelta(seconds=wait_seconds)
        self.next_run_at = next_dt.strftime("%Y-%m-%d %H:%M:%S")
        return wait_seconds

    def _loop(self) -> None:
        while not self._stop_event.is_set() and self.enabled:
            wait_seconds = self._schedule_next_timestamp()
            # Esperar en bloques pequeños para responder rápido si el usuario apaga el scheduler
            elapsed = 0.0
            while elapsed < wait_seconds and not self._stop_event.is_set() and self.enabled:
                time.sleep(2.0)
                elapsed += 2.0

            if self._stop_event.is_set() or not self.enabled:
                break

            if not self.claim_service.is_running:
                try:
                    self.claim_service.sync_and_claim_from_youtube(force_recheck_video=False)
                except Exception:
                    logger.exception("Error inesperado durante la ejecución programada del scheduler.")
