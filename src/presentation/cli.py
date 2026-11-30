from typing import List
from src.application.account_service import AccountService
from src.application.claim_service import AutoClaimService


def run_cli_sync(claim_service: AutoClaimService, force: bool = False) -> None:
    """Modo Consola (CLI) para sincronizar con @NomidorLeveling y canjear códigos nuevos."""
    print("=" * 72)
    print("  SOLO LEVELING: ARISE — AUTO-CLAIMER (MODO CLI ANTI-BAN)")
    print("=" * 72)
    report = claim_service.sync_and_claim_from_youtube(
        force_recheck_video=force,
        on_log=lambda msg: print(f"  {msg}"),
    )
    print("-" * 72)
    print(f"  Códigos detectados : {', '.join(report.extracted_codes) or 'Ninguno'}")
    print(f"  Canjes ejecutados  : {len(report.claims_executed)}")
    print(f"  Omitidos (Caché)   : {report.skipped_count}")
    print("=" * 72)


def run_cli_manual(claim_service: AutoClaimService, codes: List[str]) -> None:
    """Modo Consola (CLI) para canjear códigos pasados por argumento."""
    print("=" * 72)
    print("  SOLO LEVELING: ARISE — CANJE MANUAL (MODO CLI ANTI-BAN)")
    print("=" * 72)
    claim_service.redeem_manual_codes(
        raw_codes=codes,
        on_log=lambda msg: print(f"  {msg}"),
    )
    print("=" * 72)


def run_cli_status(account_service: AccountService, claim_service: AutoClaimService) -> None:
    """Muestra el estado de cuentas e historial en consola."""
    summary = claim_service.get_dashboard_summary()
    print("=" * 72)
    print("  ESTADO DEL SISTEMA SLA AUTO-CLAIMER")
    print("=" * 72)
    print("  Cuentas configuradas:")
    for acc in account_service.list_accounts():
        state = "ACTIVA" if acc.is_active else "PAUSADA"
        print(f"    - [{state}] {acc.alias}: {acc.pid} ({acc.lang_cd})")
    print("-" * 72)
    stats = summary["stats"]
    print(f"  Total registros : {stats['total_claims']}")
    print(f"  Exitosos        : {stats['success_count']}")
    print(f"  Ya usados/Exp.  : {stats['already_used_count'] + stats['expired_or_invalid_count']}")
    print("=" * 72)
