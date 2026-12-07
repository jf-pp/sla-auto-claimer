import logging
import random
import time
from typing import Callable, Dict, Optional, Tuple
import requests
from src.domain.entities import ClaimStatus, PlayerAccount, RedeemResult
from src.domain.ports import ICouponRedeemer
from src.domain.translations import ResponseTranslator

logger = logging.getLogger(__name__)


class NetmarbleClient(ICouponRedeemer):
    """Adaptador de Infraestructura para el portal oficial de cupones de Netmarble
    (https://coupon.netmarble.com/sololv).

    Implementa todas las precauciones Anti-Baneo:
    1. Warm-up de Sesión (GET /sololv para obtener cookies reales de navegador).
    2. Cabeceras idénticas a Chrome en Windows (Origin, Referer, Sec-Fetch-*).
    3. Flujo oficial en 2 pasos del portal:
       - Paso 1: GET /api/coupon/reward?gameCode=sololv&couponCode=...&langCd=ES_ES&pid=...
         (Pre-valida el cupón y obtiene el nombre del premio a reclamar).
       - Micro-pausa humana (1.5 a 3.2 seg) simulando clic en el modal de confirmación.
       - Paso 2: POST /api/coupon (ejecuta y deposita el canje en el buzón del juego).
    4. Circuit Breaker ante HTTP 403 / 429 o PID inválido para proteger IP y cuenta.
    5. Limpieza de sesión (reset_session) al cambiar entre múltiples cuentas (PIDs).
    """

    BASE_URL = "https://coupon.netmarble.com"
    LANDING_URL = "https://coupon.netmarble.com/sololv"
    REWARD_CHECK_URL = "https://coupon.netmarble.com/api/coupon/reward"
    CLAIM_POST_URL = "https://coupon.netmarble.com/api/coupon"

    def __init__(self, simulate_modal_delay: Tuple[float, float] = (1.5, 3.2)) -> None:
        self.simulate_modal_delay = simulate_modal_delay
        self.session = requests.Session()
        self._warmed_up = False
        self._configure_browser_headers()

    def _configure_browser_headers(self) -> None:
        self.session.headers.clear()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
                "Origin": self.BASE_URL,
                "Referer": self.LANDING_URL,
                "Sec-Ch-Ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"Windows"',
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin",
            }
        )

    def reset_session(self) -> None:
        """Reinicia las cookies y la sesión HTTP (obligatorio al cambiar de cuenta/PID)."""
        self.session.close()
        self.session = requests.Session()
        self._warmed_up = False
        self._configure_browser_headers()

    def _warmup_session(self, on_progress: Optional[Callable[[str], None]] = None) -> bool:
        """Visita la página principal /sololv una vez por sesión para recibir cookies legítimas del WAF."""
        if self._warmed_up:
            return True
        try:
            if on_progress:
                on_progress("Iniciando sesión segura con coupon.netmarble.com/sololv...")
            resp = self.session.get(self.LANDING_URL, timeout=12)
            if resp.status_code in (403, 429):
                logger.error("WAF/Rate-Limit detectado en warm-up: HTTP %s", resp.status_code)
                return False
            self._warmed_up = True
            time.sleep(random.uniform(0.8, 1.6))
            return True
        except Exception as exc:
            logger.warning("No se pudo completar el warm-up de sesión: %s", exc)
            return False

    def redeem_code(
        self,
        account: PlayerAccount,
        coupon_code: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> RedeemResult:
        """Ejecuta el flujo completo de validación (Paso 1) y canje (Paso 2) para un código y una cuenta."""
        clean_code = coupon_code.strip().upper()
        clean_pid = account.pid.strip().upper()

        if not self._warmup_session(on_progress):
            return RedeemResult(
                coupon_code=clean_code,
                account_pid=clean_pid,
                status=ClaimStatus.RATE_LIMITED,
                message="No se pudo establecer sesión limpia o WAF bloqueó la conexión. Circuit Breaker activado.",
                should_trip_circuit_breaker=True,
            )

        # --- PASO 1: GET /api/coupon/reward ---
        params = {
            "gameCode": account.game_code,
            "couponCode": clean_code,
            "langCd": account.lang_cd,
            "pid": clean_pid,
        }

        if on_progress:
            on_progress(f"[{account.alias}] Verificando código {clean_code} (GET /api/coupon/reward)...")

        try:
            step1_resp = self.session.get(self.REWARD_CHECK_URL, params=params, timeout=15)
        except Exception as exc:
            logger.warning("Error de red en Paso 1 (%s): %s", clean_code, exc)
            return RedeemResult(
                coupon_code=clean_code,
                account_pid=clean_pid,
                status=ClaimStatus.ERROR,
                message=f"Error de red en Paso 1: {exc}",
            )

        # Verificar si el WAF o Rate-Limit bloqueó la petición
        if step1_resp.status_code in (403, 429):
            return RedeemResult(
                coupon_code=clean_code,
                account_pid=clean_pid,
                status=ClaimStatus.RATE_LIMITED,
                raw_code=f"HTTP_{step1_resp.status_code}",
                message=f"Alerta Anti-Ban: Netmarble devolvió HTTP {step1_resp.status_code}. Abortando cola.",
                should_trip_circuit_breaker=True,
            )

        step1_data = self._safe_json(step1_resp)
        step1_eval = self._evaluate_netmarble_payload(step1_data, step1_resp.status_code, clean_code, clean_pid)

        # Si el Paso 1 ya devolvió un error (código expirado, ya usado, inválido o PID inválido),
        # NO enviamos el POST (exactamente igual que hace la página web oficial)
        if step1_eval.status != ClaimStatus.SUCCESS:
            return step1_eval

        if on_progress:
            reward_preview = f" -> Premio detectado: '{step1_eval.reward_name}'" if step1_eval.reward_name else ""
            on_progress(f"[{account.alias}] Código {clean_code} válido{reward_preview}. Confirmando canje...")

        # --- MICRO-PAUSA HUMANA (simulando clic en el modal de confirmación de la página) ---
        if self.simulate_modal_delay[1] > 0:
            modal_wait = random.uniform(self.simulate_modal_delay[0], self.simulate_modal_delay[1])
            time.sleep(modal_wait)

        # --- PASO 2: POST /api/coupon (Confirmación y envío real de la recompensa al buzón) ---
        if on_progress:
            on_progress(f"[{account.alias}] Reclamando recompensa para {clean_code} (POST /api/coupon)...")

        try:
            post_resp = self.session.post(self.CLAIM_POST_URL, json=params, timeout=15)
        except Exception as exc:
            logger.warning("Error de red en Paso 2 (%s): %s", clean_code, exc)
            return RedeemResult(
                coupon_code=clean_code,
                account_pid=clean_pid,
                status=ClaimStatus.ERROR,
                reward_name=step1_eval.reward_name,
                message=f"Validado en Paso 1, pero ocurrió error de red al confirmar Paso 2: {exc}",
            )

        if post_resp.status_code in (403, 429):
            return RedeemResult(
                coupon_code=clean_code,
                account_pid=clean_pid,
                status=ClaimStatus.RATE_LIMITED,
                raw_code=f"HTTP_{post_resp.status_code}",
                message=f"Alerta Anti-Ban en confirmación: HTTP {post_resp.status_code}. Abortando cola.",
                should_trip_circuit_breaker=True,
            )

        post_data = self._safe_json(post_resp)

        # Si el servidor en el POST pide form-urlencoded en lugar de JSON (raro en Netmarble pero por respaldo):
        if post_resp.status_code in (400, 415) and not post_data.get("errorCode"):
            try:
                post_resp = self.session.post(self.CLAIM_POST_URL, data=params, timeout=15)
                post_data = self._safe_json(post_resp)
            except Exception as exc:
                logger.warning("Fallback form-urlencoded en POST /api/coupon falló: %s", exc)

        post_eval = self._evaluate_netmarble_payload(post_data, post_resp.status_code, clean_code, clean_pid)

        # Conservar el nombre de la recompensa obtenido en el Paso 1 si el Paso 2 no lo repite
        if not post_eval.reward_name and step1_eval.reward_name:
            post_eval.reward_name = step1_eval.reward_name

        # Nota especial: Si el endpoint GET /api/coupon/reward ya había consumido el cupón directamente
        # y el POST responde "Cupón ya utilizado", entonces el canje fue EXITOSO en el Paso 1.
        if step1_eval.status == ClaimStatus.SUCCESS and post_eval.status == ClaimStatus.ALREADY_USED:
            return RedeemResult(
                coupon_code=clean_code,
                account_pid=clean_pid,
                status=ClaimStatus.SUCCESS,
                reward_name=step1_eval.reward_name or post_eval.reward_name or "Recompensa enviada al buzón",
                raw_code=step1_eval.raw_code,
                message="¡Código canjeado exitosamente y enviado al buzón!",
            )

        return post_eval

    @staticmethod
    def _safe_json(response: requests.Response) -> Dict:
        try:
            data = response.json()
            return data if isinstance(data, dict) else {"raw": str(data)}
        except Exception as exc:
            logger.debug("Respuesta no JSON de Netmarble (HTTP %s): %s", response.status_code, exc)
            return {"raw": response.text[:300]}

    @classmethod
    def _evaluate_netmarble_payload(
        cls, data: Dict, http_status: int, coupon_code: str, account_pid: str
    ) -> RedeemResult:
        """Interpreta los códigos de estado y mensajes JSON del backend de Netmarble (incluyendo coreano)."""
        raw_error_code = (
            data.get("errorCode")
            if data.get("errorCode") is not None
            else (
                data.get("resultCode")
                or data.get("resultCd")
                or data.get("code")
                or data.get("httpStatus")
                or http_status
            )
        )
        error_code = str(raw_error_code).strip().upper()

        error_msg = str(
            data.get("errorMessage")
            or data.get("message")
            or data.get("resultMessage")
            or ""
        ).strip()

        # Extraer nombre de la recompensa si viene en resultData / rewardTitle / rewardItem
        reward_name = ""
        result_data = data.get("resultData") or data.get("data") or data
        if isinstance(result_data, dict):
            reward_name = str(
                result_data.get("rewardTitle")
                or result_data.get("couponName")
                or result_data.get("itemName")
                or result_data.get("title")
                or ""
            ).strip()
        elif isinstance(result_data, list) and result_data and isinstance(result_data[0], dict):
            reward_name = str(
                result_data[0].get("rewardTitle")
                or result_data[0].get("itemName")
                or ""
            ).strip()

        combined_text = f"{error_code} {error_msg}".lower()
        translated_msg = ResponseTranslator.translate_message(error_msg)
        translated_reward = ResponseTranslator.translate_reward(reward_name)

        # 1. CASO ÉXITO:
        # Netmarble devuelve {"httpStatus": 200, "errorCode": 200, "errorMessage": "SUCCESS", "resultData": ...}
        # o {"resultCd": "00"} o {"errorCode": 0} o {"errorCode": "SUCCESS"}
        SUCCESS_CODES = {"200", "0", "00", "SUCCESS", "OK", "NONE", ""}
        if http_status == 200 and (
            error_code in SUCCESS_CODES or error_msg.upper() in ("SUCCESS", "OK")
        ):
            return RedeemResult(
                coupon_code=coupon_code,
                account_pid=account_pid,
                status=ClaimStatus.SUCCESS,
                reward_name=translated_reward or "Recompensa de cupón",
                raw_code=error_code,
                message="¡Recompensa reclamada con éxito y enviada al buzón!",
            )

        # 2. Caso Código Inválido / No existe (Evaluar ANTES que ALREADY_USED porque Netmarble devuelve errorCode 24004
        # con el texto "잘못된 쿠폰 번호입니다" cuando el código es incorrecto/inexistente!)
        if any(
            kw in combined_text
            for kw in (
                "invalid", "not found", "inválido", "invalido", "no existe",
                "incorrect", "24001", "유효하지", "잘못된", "존재하지", "쿠폰 번호를 확인",
            )
        ):
            return RedeemResult(
                coupon_code=coupon_code,
                account_pid=account_pid,
                status=ClaimStatus.INVALID,
                raw_code=error_code,
                message=translated_msg or "Código de cupón inválido o inexistente.",
                is_globally_dead_code=True,
            )

        # 3. Caso Código ya utilizado por esta cuenta (Incluye términos en coreano de Netmarble: 초과, 이미, 사용)
        if any(
            kw in combined_text
            for kw in (
                "already", "used", "utilizado", "usado", "canjeado", "exceed",
                "límite de uso", "limite", "24002", "24003", "24004", "duplicate",
                "초과", "이미", "사용된", "교환 횟수",
            )
        ):
            return RedeemResult(
                coupon_code=coupon_code,
                account_pid=account_pid,
                status=ClaimStatus.ALREADY_USED,
                reward_name=translated_reward,
                raw_code=error_code,
                message=translated_msg or "Este código ya fue reclamado anteriormente en esta cuenta.",
            )

        # 4. Caso Código Expirado / Caducado (Incluye términos en coreano: 기간, 만료, 종료)
        if any(
            kw in combined_text
            for kw in (
                "expired", "expirado", "caducado", "period", "periodo", "vigencia",
                "24005", "24006", "ended", "기간", "만료", "종료",
            )
        ):
            return RedeemResult(
                coupon_code=coupon_code,
                account_pid=account_pid,
                status=ClaimStatus.EXPIRED,
                raw_code=error_code,
                message=translated_msg or "El período de canje de este código ha expirado.",
                is_globally_dead_code=True,
            )

        # 5. Caso PID / Cuenta de usuario inválida (Incluye términos en coreano: 회원번호, 회원, 계정)
        if any(
            kw in combined_text
            for kw in (
                "member", "pid", "user not found", "usuario", "miembro",
                "2100", "1002", "account", "회원번호", "회원",
            )
        ):
            return RedeemResult(
                coupon_code=coupon_code,
                account_pid=account_pid,
                status=ClaimStatus.INVALID_PID,
                raw_code=error_code,
                message=translated_msg or "El ID de cuenta (PID) no es válido en Netmarble.",
                should_trip_circuit_breaker=True,
            )

        # 6. Si viene un código de error desconocido o bloqueo
        if http_status >= 400 or (error_code not in SUCCESS_CODES):
            return RedeemResult(
                coupon_code=coupon_code,
                account_pid=account_pid,
                status=ClaimStatus.INVALID if http_status == 400 else ClaimStatus.ERROR,
                raw_code=error_code,
                message=translated_msg or f"Respuesta inesperada de Netmarble (Código {error_code})",
                should_trip_circuit_breaker=(http_status in (403, 429, 503)),
            )

        return RedeemResult(
            coupon_code=coupon_code,
            account_pid=account_pid,
            status=ClaimStatus.SUCCESS,
            reward_name=translated_reward or "Recompensa de cupón",
            raw_code=error_code,
            message=translated_msg or "Código procesado correctamente.",
        )
