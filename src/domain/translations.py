from typing import Dict


class ResponseTranslator:
    """Archivo y servicio de traducción de respuestas de la API de Netmarble al español.

    Regla principal:
    - Revisa el diccionario exacto de frases recibidas en el historial de consultas (coreano/inglés).
    - Si no hay coincidencia exacta, verifica patrones conocidos en el diccionario de fragmentos.
    - Si aparece una respuesta nueva que NO se encuentra en el archivo de traducción,
      la devuelve TAL CUAL (intacta) para no ocultar información del servidor.
    """

    # 1. Traducciones exactas de mensajes recibidos en el historial de consultas de Netmarble
    EXACT_MESSAGE_TRANSLATIONS: Dict[str, str] = {
        # --- Mensajes reales extraídos de tu historial de consultas en SQLite ---
        "해당 쿠폰의 교환 횟수를 초과하였습니다.": "Has superado el límite de canjes para este cupón (Ya fue reclamado).",
        "해당 쿠폰의 교환 횟수를 초과하였습니다": "Has superado el límite de canjes para este cupón (Ya fue reclamado).",
        "잘못된 쿠폰 번호입니다. 쿠폰을 다시 확인한 후 입력해 주세요.": "Número de cupón incorrecto o inexistente. Por favor, verifica el código e inténtalo de nuevo.",
        "잘못된 쿠폰 번호입니다. 쿠폰을 다시 확인한 후 입력해 주세요": "Número de cupón incorrecto o inexistente. Por favor, verifica el código e inténtalo de nuevo.",
        "이미 쿠폰을 사용하였거나, 유효기간이 지난 쿠폰입니다. 쿠폰을 다시 확인한 후 입력해 주세요": "Este cupón ya fue utilizado o su fecha de validez ha expirado. Verifica el código.",
        "이미 쿠폰을 사용하였거나, 유효기간이 지난 쿠폰입니다. 쿠폰을 다시 확인한 후 입력해 주세요.": "Este cupón ya fue utilizado o su fecha de validez ha expirado. Verifica el código.",

        # --- Otras respuestas oficiales del portal coupon.netmarble.com/sololv ---
        "이미 사용된 쿠폰입니다.": "Este cupón ya ha sido utilizado.",
        "이미 사용한 쿠폰입니다.": "Ya has utilizado este cupón anteriormente.",
        "유효기간이 만료된 쿠폰입니다.": "Este cupón ha expirado (fuera del período de validez).",
        "쿠폰 사용 기간이 아닙니다.": "Este cupón no se encuentra dentro del período de canje activo.",
        "유효하지 않은 쿠폰 번호입니다.": "El código de cupón ingresado no es válido.",
        "존재하지 않는 쿠폰입니다.": "El código de cupón no existe.",
        "회원번호를 다시 확인해 주세요.": "Por favor, verifica nuevamente tu ID de Miembro (PID).",
        "유효하지 않은 회원번호입니다.": "El ID de Miembro (PID) no es válido.",
        "회원 정보를 찾을 수 없습니다.": "No se encontró información de la cuenta (PID inexistente).",
        "쿠폰 보상이 지급되었습니다.": "La recompensa del cupón ha sido enviada a tu buzón del juego.",
        "정상적으로 처리되었습니다.": "Procesado correctamente. Revisa el buzón de tu juego.",
        "잠시 후 다시 시도해 주세요.": "Demasiadas peticiones. Por favor, inténtalo de nuevo en unos momentos.",
        "SUCCESS": "¡Recompensa reclamada con éxito y enviada al buzón!",
        "OK": "¡Recompensa reclamada con éxito!",
    }

    # 2. Traducción de etiquetas de estado para mostrar en la interfaz (Frontend)
    STATUS_LABELS_ES: Dict[str, str] = {
        "SUCCESS": "RECLAMADO",
        "ALREADY_USED": "YA USADO",
        "EXPIRED": "EXPIRADO",
        "INVALID": "CÓDIGO INVÁLIDO",
        "INVALID_PID": "PID INVÁLIDO",
        "RATE_LIMITED": "LÍMITE WAF",
        "SKIPPED_LOCAL": "OMITIDO (CACHÉ)",
        "ERROR": "ERROR",
    }

    # 3. Traducción de nombres de recompensas comunes de Solo Leveling: ARISE
    REWARD_TRANSLATIONS: Dict[str, str] = {
        "Custom Draw Ticket": "Ticket de Selección Personalizada",
        "Rate Up Draw Ticket": "Ticket de Selección Especial",
        "Weapon Custom Draw Ticket": "Ticket de Selección de Arma",
        "Essence Stone": "Piedras de Esencia",
        "Essence Stones": "Piedras de Esencia",
        "Gold": "Oro",
        "Mana Power Elixir": "Elixir de Poder de Maná",
        "Artifact Enhancement Chip": "Chip de Mejora de Artefacto",
        "Weapon Enhancement Gear": "Engranaje de Mejora de Arma",
        "Rune Fragment": "Fragmento de Runa",
        "Blessing Powder": "Polvo de Bendición",
        "Shadow Trace": "Rastro de Sombra",
    }

    @classmethod
    def translate_message(cls, raw_message: str) -> str:
        """Traduce un mensaje de respuesta de Netmarble al español.
        Si el mensaje no está en el diccionario de traducciones, lo devuelve TAL CUAL.
        """
        if not raw_message:
            return ""

        clean_msg = raw_message.strip()

        # 1. Búsqueda exacta en el diccionario de respuestas conocidas
        if clean_msg in cls.EXACT_MESSAGE_TRANSLATIONS:
            return cls.EXACT_MESSAGE_TRANSLATIONS[clean_msg]

        # Búsqueda ignorando punto final
        without_dot = clean_msg.rstrip(".")
        if without_dot in cls.EXACT_MESSAGE_TRANSLATIONS:
            return cls.EXACT_MESSAGE_TRANSLATIONS[without_dot]

        # 2. Si no está registrado en el archivo de traducción, devolverlo TAL CUAL
        return raw_message

    @classmethod
    def translate_reward(cls, raw_reward: str) -> str:
        """Traduce nombres de recompensas conocidos manteniendo cantidades (ej. 'x10');
        si aparece uno nuevo no registrado, lo devuelve tal cual.
        """
        if not raw_reward:
            return ""

        translated = raw_reward.strip()
        for eng, esp in cls.REWARD_TRANSLATIONS.items():
            if eng.lower() in translated.lower():
                # Reemplazar conservando sufijos como "x10" o "+500"
                import re
                translated = re.sub(re.escape(eng), esp, translated, flags=re.IGNORECASE)
        return translated

    @classmethod
    def get_frontend_dictionary(cls) -> Dict[str, Dict[str, str]]:
        """Exporta el diccionario completo para que el Frontend (JS) también pueda
        traducir en tiempo real o mostrar el texto original si no existe traducción.
        """
        return {
            "messages": cls.EXACT_MESSAGE_TRANSLATIONS,
            "statuses": cls.STATUS_LABELS_ES,
            "rewards": cls.REWARD_TRANSLATIONS,
        }
