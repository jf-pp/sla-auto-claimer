from dataclasses import asdict
from typing import Dict, List, Optional
from src.domain.entities import AccountSummary, PlayerAccount
from src.domain.ports import IStorageRepository


class AccountService:
    """Caso de Uso / Servicio de Aplicación para gestionar las cuentas de jugador.
    Permite administrar 1 cuenta principal hoy o N cuentas en el futuro, incluyendo:
    - Validación estricta Anti-Ban del Member ID (PID) de Netmarble.
    - Edición por ID (alias, PID, idioma, notas, estado activo).
    - Estadísticas individuales por cuenta (AccountSummary).
    - Limpieza de errores temporales por cuenta.
    - Exportación e importación de cuentas en formato JSON.
    """

    DEFAULT_INITIAL_PID = "4406E06539DD4EB1B8764B08A675A43F"

    def __init__(self, repo: IStorageRepository, default_pid: Optional[str] = None) -> None:
        self.repo = repo
        self.default_pid = (default_pid or self.DEFAULT_INITIAL_PID).strip().upper()
        self._ensure_initial_account()

    def _ensure_initial_account(self) -> None:
        """Si la base de datos está vacía, registra automáticamente la cuenta principal inicial."""
        accounts = self.repo.get_accounts(only_active=False)
        if not accounts and self.default_pid:
            initial = PlayerAccount(
                pid=self.default_pid,
                alias="Cuenta Principal",
                lang_cd="ES_ES",
                game_code="sololv",
                is_active=True,
                notes="Cuenta principal configurada por defecto",
            )
            self.repo.save_account(initial)

    def list_accounts(self, only_active: bool = False) -> List[PlayerAccount]:
        return self.repo.get_accounts(only_active=only_active)

    def list_account_summaries(self) -> List[AccountSummary]:
        """Devuelve todas las cuentas enriquecidas con contadores de éxitos, usados, errores y último canje."""
        return self.repo.get_account_summaries()

    def upsert_account(
        self,
        pid: str,
        alias: str = "Cuenta SLA",
        lang_cd: str = "ES_ES",
        is_active: bool = True,
        notes: str = "",
    ) -> PlayerAccount:
        clean_pid = (pid or "").strip().upper()
        if not PlayerAccount.validate_pid_format(clean_pid):
            raise ValueError(
                "Formato de PID inválido. El Member ID de Netmarble debe tener 32 caracteres "
                "hexadecimales (0-9, A-F) copiados de Ajustes > Cuenta dentro del juego."
            )
        valid_lang = PlayerAccount.validate_language(lang_cd)
        account = PlayerAccount(
            pid=clean_pid,
            alias=(alias or "").strip() or f"Cuenta {clean_pid[:6]}",
            lang_cd=valid_lang,
            game_code="sololv",
            is_active=is_active,
            notes=(notes or "").strip(),
        )
        return self.repo.save_account(account)

    def update_account(
        self,
        account_id: int,
        pid: str,
        alias: str,
        lang_cd: str = "ES_ES",
        is_active: bool = True,
        notes: str = "",
    ) -> PlayerAccount:
        clean_pid = (pid or "").strip().upper()
        if not PlayerAccount.validate_pid_format(clean_pid):
            raise ValueError(
                "Formato de PID inválido. El Member ID de Netmarble debe tener 32 caracteres hexadecimales."
            )
        existing = self.repo.get_account_by_id(account_id)
        if not existing:
            raise ValueError(f"No existe una cuenta con ID {account_id}.")

        # Verificar que el nuevo PID no colisione con otra cuenta distinta
        other = self.repo.get_account_by_pid(clean_pid)
        if other and other.id != existing.id:
            raise ValueError(f"Ya existe otra cuenta registrada con el PID {clean_pid} ({other.alias}).")

        updated_entity = PlayerAccount(
            id=account_id,
            pid=clean_pid,
            alias=(alias or "").strip() or existing.alias,
            lang_cd=PlayerAccount.validate_language(lang_cd),
            game_code="sololv",
            is_active=is_active,
            notes=(notes or "").strip(),
            created_at=existing.created_at,
        )
        result = self.repo.update_account_by_id(account_id, updated_entity)
        if not result:
            raise ValueError("No se pudo actualizar la cuenta.")
        return result

    def set_account_active(self, pid: str, is_active: bool) -> bool:
        return self.repo.toggle_account(pid, is_active)

    def remove_account(self, pid: str, delete_history: bool = False) -> bool:
        return self.repo.delete_account(pid, delete_history=delete_history)

    def reset_account_errors(self, pid: str) -> int:
        """Limpia estados ERROR / RATE_LIMITED / INVALID_PID del historial de una cuenta."""
        return self.repo.clear_account_errors(pid)

    def export_accounts_payload(self) -> Dict:
        """Exporta todas las cuentas en una estructura JSON portátil para backup."""
        accounts = self.repo.get_accounts(only_active=False)
        return {
            "version": "1.0",
            "game_code": "sololv",
            "count": len(accounts),
            "accounts": [
                {
                    "pid": a.pid,
                    "alias": a.alias,
                    "lang_cd": a.lang_cd,
                    "is_active": a.is_active,
                    "notes": a.notes,
                }
                for a in accounts
            ],
        }

    def import_accounts_payload(self, items: List[Dict]) -> Dict[str, int]:
        """Importa una lista de cuentas validando cada PID con reglas Anti-Ban."""
        imported = 0
        skipped = 0
        for item in items:
            raw_pid = str(item.get("pid") or "").strip().upper()
            if not PlayerAccount.validate_pid_format(raw_pid):
                skipped += 1
                continue
            self.upsert_account(
                pid=raw_pid,
                alias=str(item.get("alias") or f"Cuenta {raw_pid[:6]}"),
                lang_cd=str(item.get("lang_cd") or "ES_ES"),
                is_active=bool(item.get("is_active", True)),
                notes=str(item.get("notes") or ""),
            )
            imported += 1
        return {"imported": imported, "skipped": skipped}
