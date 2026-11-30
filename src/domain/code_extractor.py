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
    }

    # Encabezados típicos donde @NomidorLeveling u otros creadores listan los códigos
    SECTION_HEADERS = (
        r"c[oó]digos?\s*(?:activos?|nuevos?|del?\s*juego|de\s*regalo|disponibles?|sla)?",
        r"cupones?\s*(?:activos?|nuevos?|disponibles?)?",
        r"active\s*codes?",
        r"redeem\s*codes?",
        r"coupon\.netmarble\.com/sololv",
    )

    # Encabezados o patrones que marcan el fin de la sección de códigos
    SECTION_ENDERS = (
        r"redes\s*sociales",
        r"s[ií]gueme\s*en",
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
        # buscar en toda la descripción con modo estricto
        if not codes:
            codes = cls._parse_candidates_from_lines(lines, strict_mode=True)

        return codes

    @classmethod
    def _isolate_code_section(cls, lines: List[str]) -> List[str]:
        """Busca el bloque de líneas inmediatamente posterior a 'Códigos:' o 'coupon.netmarble.com/sololv'."""
        header_regex = re.compile("|".join(cls.SECTION_HEADERS), re.IGNORECASE)
        ender_regex = re.compile("|".join(cls.SECTION_ENDERS), re.IGNORECASE)

        in_section = False
        section_lines: List[str] = []

        for line in lines:
            if not in_section:
                if header_regex.search(line):
                    in_section = True
                    # Si en la misma línea después de ":" hay un código, la conservamos
                    if ":" in line:
                        after_colon = line.split(":", 1)[1].strip()
                        if after_colon:
                            section_lines.append(after_colon)
                    continue
            else:
                if ender_regex.search(line):
                    # Si encontramos otra sección de códigos más abajo, seguimos; si es final de bloque, salimos
                    if not header_regex.search(line):
                        in_section = False
                        continue
                section_lines.append(line)
                # Limitar ventana de sección a máximo 25 líneas para no tragar toda la descripción
                if len(section_lines) >= 25:
                    in_section = False

        return section_lines

    @classmethod
    def _parse_candidates_from_lines(cls, lines: List[str], strict_mode: bool) -> List[str]:
        """Extrae tokens que cumplen el formato de código de Solo Leveling: ARISE."""
        found_codes: List[str] = []
        seen: Set[str] = set()

        for line in lines:
            # Patrón A: Línea que empieza con viñeta, guion, flecha o contiene "Código: XXXXX"
            # Ej: "- HUNT3RGU1DE (10 tickets)" o "• SLARISE2026 - 1000 Piedras" o "HUNT3RGU1DE"
            cleaned_line = re.sub(r"^[\-\*\•\>\👉\✅\🎁\🔥\⚡\d\.\)\s]+", "", line).strip()

            # Si tiene guion separador de recompensa (ej. "CODE123 - 500 Essence Stones" o "CODE123 : 500")
            first_segment = re.split(r"\s+[\-\–\—\:\(\|]\s+|\s*\(", cleaned_line)[0].strip()

            candidates_in_line: List[str] = []

            # Si el primer segmento es una sola palabra en MAYÚSCULAS/NÚMEROS de 6 a 18 caracteres:
            if re.fullmatch(r"[A-Z0-9]{6,18}", first_segment):
                candidates_in_line.append(first_segment)
            elif not strict_mode:
                # Buscar tokens en mayúsculas/números dentro de la línea de la sección de códigos
                tokens = re.findall(r"\b[A-Z0-9]{6,18}\b", cleaned_line)
                candidates_in_line.extend(tokens)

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

        # No puede ser puramente numérico (ej. años o cantidades "1000000")
        if token.isdigit():
            return False

        # No puede estar en la lista negra de palabras comunes
        if token in cls.STOPWORDS:
            return False

        # No puede ser un PID de jugador (32 caracteres hexadecimales, ya filtrado por longitud <= 18,
        # pero por seguridad descartamos cadenas hexadecimales largas de >= 16 chars)
        if len(token) >= 16 and re.fullmatch(r"[0-9A-F]+", token):
            return False

        # En modo estricto (fuera de una sección explícita de "Códigos:"),
        # exigimos que tenga al menos un número o que sea de longitud >= 7 sin vocales típicas en español
        if strict:
            has_digit = any(ch.isdigit() for ch in token)
            if not has_digit and len(token) < 8:
                return False

        return True
