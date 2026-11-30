import re
from typing import List, Set


class CodeExtractor:
    """Servicio de Dominio que extrae códigos de cupón de Solo Leveling: ARISE
    desde la descripción de un video de YouTube, aplicando filtros estrictos anti-basura
    para NUNCA enviar palabras comunes como si fueran códigos a Netmarble.
    """

    # Palabras en mayúsculas comunes en descripciones de YouTube / @NomidorLeveling
    # que NO son códigos de canje.
    STOPWORDS: Set[str] = {
        "SOLOLEVELING", "ARISE", "NETMARBLE", "NOMIDOR", "NOMIDORLEVELING",
        "YOUTUBE", "DISCORD", "TWITCH", "TWITTER", "INSTAGRAM", "TIKTOK",
        "FACEBOOK", "PATREON", "PAYPAL", "CODIGOS", "CODIGO", "CUPONES",
        "CUPON", "ACTIVOS", "NUEVOS", "RECOMPENSAS", "GRATIS", "JUEGO",
        "CANAL", "SUSCRIBETE", "MIEMBRO", "DIRECTO", "STREAM", "VIDEO",
        "VIDEOS", "GUIAS", "GUIA", "TIERLIST", "BUILD", "BUILDS", "JINWOO",
        "SUNGJINWOO", "HUNTER", "HUNTERS", "CAZADOR", "CAZADORES", "SHADOW",
        "SOMBRAS", "GACHA", "BANNER", "UPDATE", "PARCHE", "EVENTO", "GLOBAL",
        "ANDROID", "WINDOWS", "IPHONE", "GOOGLE", "APPLE", "STORE", "STEAM",
        "HTTPS", "HTTP", "SOLOLV", "COUPON", "REWARD", "GAMECODE", "LANGCD",
        "ES_ES", "EN_US", "CONTACTO", "NEGOCIOS", "EMAIL", "GMAIL", "COM",
        # Palabras de títulos de videos recomendados en la descripción de @NomidorLeveling
        "RULETA", "DIARIA", "SEMANAL", "COMPLETA", "NOVIEMBRE", "DICIEMBRE",
        "OCTUBRE", "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO",
        "JULIO", "AGOSTO", "SEPTIEMBRE", "KAMISH", "THALIA", "GREMIO",
        "OSCURIDAD", "PARTNER", "ESTRATEGIA", "ESTRATEGIAS", "ARMAS", "FUEGO",
    }

    # Encabezados típicos donde @NomidorLeveling u otros creadores listan los códigos
    SECTION_HEADERS = (
        r"v[aá]lidos?\s*hasta\s*el",
        r"c[oó]digos?\s*(?:activos?|nuevos?|del?\s*juego|de\s*regalo|disponibles?|sla)",
        r"cupones?\s*(?:activos?|nuevos?|disponibles?)",
        r"active\s*codes?",
        r"redeem\s*codes?",
    )

    # Encabezados o patrones que marcan el fin de la sección de códigos
    SECTION_ENDERS = (
        r"quieres\s*m[aá]s\s*contenido",
        r"mira\s*estos\s*videos",
        r"gu[ií]a\s*completa",
        r"redes\s*sociales",
        r"s[ií]gueme\s*en",
        r"publicidad",
        r"contacto",
        r"cap[ií]tulos",
        r"marcas\s*de\s*tiempo",
        r"timestamps",
        r"m[uú]sica",
        r"tags",
        r"#sololeveling",
    )

    @classmethod
    def extract_codes(cls, description: str) -> List[str]:
        """Extrae una lista única y ordenada de códigos válidos desde la descripción."""
        if not description or not description.strip():
            return []

        # 1. Eliminar URLs para no confundir IDs de videos de YouTube o rutas con códigos
        cleaned_text = re.sub(r"https?://\S+", " ", description)
        # Eliminar hashtags (#SOLOLEVELING, etc.)
        cleaned_text = re.sub(r"#\w+", " ", cleaned_text)

        lines = [line.strip() for line in cleaned_text.splitlines() if line.strip()]

        # 2. Intentar aislar primero la sección específica de códigos si existe en la descripción
        target_lines = cls._isolate_code_section(lines)
        codes = cls._parse_candidates_from_lines(target_lines, strict_mode=False)

        # 3. Si no había un encabezado explícito o no se hallaron códigos ahí,
        # buscar en toda la descripción en modo estricto (solo líneas que contienen 1 código puro)
        if not codes:
            codes = cls._parse_candidates_from_lines(lines, strict_mode=True)

        return codes

    @classmethod
    def _isolate_code_section(cls, lines: List[str]) -> List[str]:
        """Busca el bloque de líneas inmediatamente posterior a '(Valido hasta el...)' o 'Códigos:'."""
        header_regex = re.compile("|".join(cls.SECTION_HEADERS), re.IGNORECASE)
        ender_regex = re.compile("|".join(cls.SECTION_ENDERS), re.IGNORECASE)

        in_section = False
        section_lines: List[str] = []

        for line in lines:
            if not in_section:
                if header_regex.search(line):
                    in_section = True
                    if ":" in line:
                        after_colon = line.split(":", 1)[1].strip()
                        if after_colon:
                            section_lines.append(after_colon)
                    continue
            else:
                if ender_regex.search(line):
                    if not header_regex.search(line):
                        in_section = False
                        continue
                section_lines.append(line)
                if len(section_lines) >= 25:
                    in_section = False

        return section_lines

    @classmethod
    def _parse_candidates_from_lines(cls, lines: List[str], strict_mode: bool) -> List[str]:
        """Extrae tokens que cumplen el formato de código de Solo Leveling: ARISE."""
        found_codes: List[str] = []
        seen: Set[str] = set()

        for line in lines:
            # Limpiar SOLO viñetas o emojis al inicio (NUNCA borrar dígitos iniciales como en '25THANNIV'!)
            cleaned_line = re.sub(r"^[\-\*\•\>\👉\✅\🎁\🔥\⚡\s]+", "", line).strip()
            # Si empieza con numeración de lista tipo "1. CODE" o "2) CODE" (un dígito seguido de punto/paréntesis y espacio)
            cleaned_line = re.sub(r"^\d{1,2}[\.\)]\s+", "", cleaned_line).strip()

            # Si tiene guion separador de recompensa (ej. "CODE123 - 500 Essence Stones" o "CODE123 (10 tickets)")
            first_segment = re.split(r"\s+[\-\–\—\:\(\|]\s+|\s*\(", cleaned_line)[0].strip()

            candidates_in_line: List[str] = []

            # un código de SLA en @NomidorLeveling siempre viene como un token único en su segmento
            if re.fullmatch(r"[A-Z0-9]{6,18}", first_segment):
                candidates_in_line.append(first_segment)

            for candidate in candidates_in_line:
                if cls.is_valid_coupon_format(candidate, strict=strict_mode) and candidate not in seen:
                    seen.add(candidate)
                    found_codes.append(candidate)

        return found_codes

    @classmethod
    def is_valid_coupon_format(cls, token: str, strict: bool = False) -> bool:
        """Valida si un token en mayúsculas tiene estructura real de código de Netmarble."""
        token = token.strip().upper()

        # Longitud oficial habitual de códigos de SLA: entre 6 y 18 caracteres
        if not (6 <= len(token) <= 18):
            return False

        # Solo letras A-Z y dígitos 0-9
        if not re.fullmatch(r"[A-Z0-9]+", token):
            return False

        # No puede ser puramente numérico
        if token.isdigit():
            return False

        # No puede estar en la lista negra de palabras comunes
        if token in cls.STOPWORDS:
            return False

        # Descartar cadenas hexadecimales largas (>= 16 chars)
        if len(token) >= 16 and re.fullmatch(r"[0-9A-F]+", token):
            return False

        if strict:
            has_digit = any(ch.isdigit() for ch in token)
            if not has_digit and len(token) < 8:
                return False

        return True
