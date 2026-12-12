import re
from typing import List, Set, Tuple
from src.domain.entities import CodeCandidate


class CodeExtractor:
    """Servicio de Dominio que extrae códigos de cupón de Solo Leveling: ARISE
    desde la descripción de un video de YouTube mediante análisis heurístico por confianza:
    - Tier HIGH: códigos validados para canje automático protegido.
    - Tier REVIEW: candidatos atípicos o fuera de sección para revisión manual (nunca auto-enviados).
    """

    COUPON_MIN_LENGTH = 6
    COUPON_MAX_LENGTH = 24
    HIGH_CONFIDENCE_THRESHOLD = 70
    REVIEW_CONFIDENCE_THRESHOLD = 45
    MAX_SECTION_LINES = 50
    MAX_REVIEW_CANDIDATES = 8

    COUPON_PATTERN = re.compile(r"^[A-Z0-9]+(?:_[A-Z0-9]+)*$")
    HYPHEN_COUPON_PATTERN = re.compile(r"^[A-Z0-9]+(?:[_-][A-Z0-9]+)*$")

    # Palabras en mayúsculas comunes en descripciones de YouTube / @NomidorLeveling
    # que NO son códigos de canje.
    STOPWORDS: Set[str] = {
        "SOLOLEVELING", "SOLOLEVELINGARISE", "ARISE", "NETMARBLE", "NOMIDOR", "NOMIDORLEVELING",
        "YOUTUBE", "DISCORD", "TWITCH", "TWITTER", "INSTAGRAM", "TIKTOK",
        "FACEBOOK", "PATREON", "PAYPAL", "CODIGOS", "CODIGO", "CUPONES",
        "CUPON", "ACTIVOS", "NUEVOS", "NUEVO", "NUEVA", "RECOMPENSAS", "GRATIS", "JUEGO",
        "CANAL", "SUSCRIBETE", "MIEMBRO", "DIRECTO", "STREAM", "VIDEO",
        "VIDEOS", "GUIAS", "GUIA", "TIERLIST", "BUILD", "BUILDS", "JINWOO",
        "SUNGJINWOO", "HUNTER", "HUNTERS", "CAZADOR", "CAZADORES", "SHADOW",
        "SOMBRAS", "GACHA", "BANNER", "UPDATE", "PARCHE", "EVENTO", "GLOBAL",
        "ANDROID", "WINDOWS", "IPHONE", "GOOGLE", "APPLE", "STORE", "STEAM",
        "HTTPS", "HTTP", "SOLOLV", "COUPON", "REWARD", "GAMECODE", "LANGCD",
        "ES_ES", "EN_US", "EN_GB", "PT_BR", "KO_KR", "JA_JP", "FR_FR", "DE_DE", "ZH_TW", "TH_TH",
        "CONTACTO", "NEGOCIOS", "EMAIL", "GMAIL", "COM", "OFICIAL", "COMUNIDAD",
        # Palabras frecuentes en títulos/notas de videos de @NomidorLeveling
        "RULETA", "DIARIA", "SEMANAL", "COMPLETA", "NOVIEMBRE", "DICIEMBRE",
        "OCTUBRE", "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO",
        "JULIO", "AGOSTO", "SEPTIEMBRE", "KAMISH", "THALIA", "GREMIO",
        "OSCURIDAD", "PARTNER", "ESTRATEGIA", "ESTRATEGIAS", "ARMAS", "FUEGO",
        "GAMEPLAY", "GAMEPLAYS", "STRIKER", "STRIKERS", "ESTATUA", "BENDICIONES",
        "RUNAS", "ESENCIAS", "ACTUALIZACION", "DESARROLLADOR", "NOTAS", "CAPITULOS",
        "MUCHO", "MUCHISIMO",
    }

    # Encabezados típicos donde @NomidorLeveling u otros creadores listan los códigos
    SECTION_HEADERS = (
        r"v[aá]lidos?\s*hasta\s*el",
        r"c[oó]digos?\s*(?:activos?|nuevos?|del?\s*juego|de\s*regalo|de\s*canje|disponibles?|sla)",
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
        """Extrae una lista única y ordenada de códigos válidos de alta confianza."""
        high_codes, _ = cls.analyze_description(description)
        return high_codes

    @classmethod
    def analyze_description(cls, description: str) -> Tuple[List[str], List[CodeCandidate]]:
        """Analiza la descripción y devuelve (codigos_alta_confianza, candidatos_revision_manual)."""
        if not description or not description.strip():
            return [], []

        cleaned_text = cls._clean_description_noise(description)
        lines = [line.strip() for line in cleaned_text.splitlines() if line.strip()]
        section_lines, pre_ender_outside_lines = cls._isolate_code_section(lines)

        high_codes: List[str] = []
        high_seen: Set[str] = set()
        review_candidates: List[CodeCandidate] = []
        review_seen: Set[str] = set()

        def _add_high(code: str) -> None:
            if code not in high_seen:
                high_seen.add(code)
                high_codes.append(code)

        def _add_review(candidate: CodeCandidate) -> None:
            if candidate.code not in high_seen and candidate.code not in review_seen:
                review_seen.add(candidate.code)
                review_candidates.append(candidate)

        # 1. Analizar líneas dentro de la sección explícita de códigos
        for line in section_lines:
            cleaned_line = cls._strip_line_prefixes(line)
            segments = cls._extract_line_segments(cleaned_line)
            matched_segment = False

            for seg in segments:
                if seg != seg.upper():
                    continue
                if cls.is_valid_coupon_format(seg, strict=False, allow_hyphen=False):
                    matched_segment = True
                    score, reasons = cls._score_section_candidate(seg, is_dedicated=True)
                    if score >= cls.HIGH_CONFIDENCE_THRESHOLD:
                        _add_high(seg)
                    elif score >= cls.REVIEW_CONFIDENCE_THRESHOLD:
                        _add_review(
                            CodeCandidate(code=seg, confidence=score, tier="REVIEW", reasons=reasons)
                        )
                elif "-" in seg and cls.is_valid_coupon_format(seg, strict=True, allow_hyphen=True):
                    if any(ch.isdigit() for ch in seg):
                        matched_segment = True
                        _add_review(
                            CodeCandidate(
                                code=seg,
                                confidence=60,
                                tier="REVIEW",
                                reasons=["Formato atípico con guion medio en sección de códigos"],
                            )
                        )

            if not matched_segment:
                for tok in cls._extract_embedded_uppercase_tokens(cleaned_line):
                    if cls._has_strong_signal(tok) and cls.is_valid_coupon_format(
                        tok, strict=True, allow_hyphen=True
                    ):
                        _add_review(
                            CodeCandidate(
                                code=tok,
                                confidence=58,
                                tier="REVIEW",
                                reasons=["Detectado dentro de texto en la sección de códigos"],
                            )
                        )

        # 2. Si no hubo códigos HIGH en sección explícita, buscar líneas dedicadas estrictas en todo el texto
        if not high_codes:
            for line in lines:
                cleaned_line = cls._strip_line_prefixes(line)
                for seg in cls._extract_line_segments(cleaned_line):
                    if seg == seg.upper() and cls.is_valid_coupon_format(
                        seg, strict=True, allow_hyphen=False
                    ):
                        _add_high(seg)

        # 3. Buscar candidatos de revisión fuera de la sección (antes de bloques de cierre/capítulos)
        for line in pre_ender_outside_lines:
            cleaned_line = cls._strip_line_prefixes(line)
            for tok in cls._extract_embedded_uppercase_tokens(cleaned_line):
                if not cls._has_strong_signal(tok):
                    continue
                if not cls.is_valid_coupon_format(tok, strict=True, allow_hyphen=True):
                    continue
                score, reasons = cls._score_outside_review_candidate(tok)
                if score >= cls.REVIEW_CONFIDENCE_THRESHOLD:
                    _add_review(
                        CodeCandidate(code=tok, confidence=score, tier="REVIEW", reasons=reasons)
                    )

        # Remover cualquier candidato de revisión que luego haya quedado promovido a HIGH
        filtered_reviews = [c for c in review_candidates if c.code not in high_seen]
        filtered_reviews.sort(key=lambda item: item.confidence, reverse=True)
        return high_codes, filtered_reviews[: cls.MAX_REVIEW_CANDIDATES]

    @staticmethod
    def _clean_description_noise(description: str) -> str:
        """Elimina URLs, correos, menciones, marcas de tiempo y hashtags para evitar falsos positivos."""
        cleaned = re.sub(r"https?://\S+", " ", description)
        cleaned = re.sub(r"\S+@\S+", " ", cleaned)
        cleaned = re.sub(r"@\w+", " ", cleaned)
        cleaned = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", cleaned)
        cleaned = re.sub(r"#\w+", " ", cleaned)
        return cleaned

    @classmethod
    def _isolate_code_section(cls, lines: List[str]) -> Tuple[List[str], List[str]]:
        """Aísla las líneas de la sección de códigos y las líneas externas anteriores al cierre."""
        header_regex = re.compile("|".join(cls.SECTION_HEADERS), re.IGNORECASE)
        ender_regex = re.compile("|".join(cls.SECTION_ENDERS), re.IGNORECASE)

        in_section = False
        past_ender = False
        section_lines: List[str] = []
        pre_ender_outside_lines: List[str] = []

        for line in lines:
            if not in_section:
                if header_regex.search(line):
                    in_section = True
                    if ":" in line:
                        after_colon = line.split(":", 1)[1].strip()
                        if after_colon:
                            section_lines.append(after_colon)
                    continue
                if ender_regex.search(line):
                    past_ender = True
                    continue
                if not past_ender:
                    pre_ender_outside_lines.append(line)
            else:
                if header_regex.search(line):
                    if ":" in line:
                        after_colon = line.split(":", 1)[1].strip()
                        if after_colon:
                            section_lines.append(after_colon)
                    continue
                if ender_regex.search(line):
                    in_section = False
                    past_ender = True
                    continue
                section_lines.append(line)
                if len(section_lines) >= cls.MAX_SECTION_LINES:
                    in_section = False

        return section_lines, pre_ender_outside_lines

    @staticmethod
    def _strip_line_prefixes(line: str) -> str:
        """Limpia viñetas, numeración de listas y etiquetas explícitas de código al inicio."""
        cleaned = re.sub(r"^[\-\*\•\>\👉\✅\🎁\🔥\⚡\s]+", "", line).strip()
        cleaned = re.sub(r"^\d{1,2}[\.\)]\s+", "", cleaned).strip()
        cleaned = re.sub(
            r"^(?:c[oó]digos?|cupones?|codes?)\s*[:\-]\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        return cleaned

    @staticmethod
    def _extract_line_segments(cleaned_line: str) -> List[str]:
        """Extrae uno o varios códigos de una línea limpiando notas finales de recompensa."""
        first_segment = re.split(r"\s+[\-\–\—\:\(\|]\s+|\s*\(", cleaned_line)[0].strip()
        if not first_segment:
            return []
        if any(sep in first_segment for sep in (",", ";", "|", "/")):
            return [part.strip() for part in re.split(r"\s*[,;|/]\s*", first_segment) if part.strip()]
        return [first_segment]

    @classmethod
    def _extract_embedded_uppercase_tokens(cls, line: str) -> List[str]:
        """Extrae tokens completos en mayúsculas incrustados dentro de texto libre."""
        pattern = re.compile(rf"(?<![A-Z0-9_-])[A-Z0-9_-]{{{cls.COUPON_MIN_LENGTH},{cls.COUPON_MAX_LENGTH}}}(?![A-Z0-9_-])")
        return pattern.findall(line)

    @staticmethod
    def _has_strong_signal(token: str) -> bool:
        """Indica si el token tiene dígitos o separador interno (con dígito si usa guion medio)."""
        has_digit = any(ch.isdigit() for ch in token)
        if has_digit or "_" in token:
            return True
        return "-" in token and has_digit

    @classmethod
    def _score_section_candidate(cls, token: str, is_dedicated: bool) -> Tuple[int, List[str]]:
        score = 60
        reasons = ["Ubicado en sección de códigos"]
        if is_dedicated:
            score += 20
            reasons.append("Formato de línea o lista limpia")
        if any(ch.isdigit() for ch in token):
            score += 15
            reasons.append("Combina letras y dígitos")
        if "_" in token:
            score += 10
            reasons.append("Incluye guion bajo interno válido")
        if len(token) >= 8:
            score += 10
        return min(score, 100), reasons

    @staticmethod
    def _score_outside_review_candidate(token: str) -> Tuple[int, List[str]]:
        score = 55
        reasons = ["Detectado fuera de la sección de códigos"]
        has_digit = any(ch.isdigit() for ch in token)
        has_alpha = any(ch.isalpha() for ch in token)
        if has_digit and has_alpha:
            score += 5
            reasons.append("Combina letras y dígitos")
        if "_" in token or "-" in token:
            score += 5
            reasons.append("Incluye separador interno")
        return min(score, 65), reasons

    @classmethod
    def is_valid_coupon_format(
        cls,
        token: str,
        strict: bool = False,
        allow_hyphen: bool = False,
    ) -> bool:
        """Valida si un token en mayúsculas tiene estructura real de código de Netmarble."""
        token = token.strip().upper()

        if not (cls.COUPON_MIN_LENGTH <= len(token) <= cls.COUPON_MAX_LENGTH):
            return False

        pattern = cls.HYPHEN_COUPON_PATTERN if allow_hyphen else cls.COUPON_PATTERN
        if not pattern.fullmatch(token):
            return False

        # Exigir al menos una letra para descartar números o fechas como '2026_12_11'
        if not any(ch.isalpha() for ch in token):
            return False

        if token in cls.STOPWORDS:
            return False

        # Descartar cadenas hexadecimales largas sin separador (>= 16 chars)
        if len(token) >= 16 and "_" not in token and "-" not in token and re.fullmatch(r"[0-9A-F]+", token):
            return False

        if strict:
            has_digit = any(ch.isdigit() for ch in token)
            if not has_digit and len(token) < 8:
                return False
            if "_" in token and not has_digit:
                if any(len(part) < 3 for part in token.split("_")):
                    return False

        return True
