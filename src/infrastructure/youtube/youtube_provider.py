import logging
import re
import xml.etree.ElementTree as ET
from typing import List, Optional
import requests
from src.domain.entities import VideoMetadata
from src.domain.ports import IVideoProvider

logger = logging.getLogger(__name__)


class YouTubeProvider(IVideoProvider):
    """Adaptador de Infraestructura para obtener videos de @NomidorLeveling
    aplicando las mejores prácticas Anti-Baneo:
    1. Usa prioritariamente el Feed RSS/Atom oficial de YouTube (0% riesgo de bloqueo de IP o CAPTCHA),
       el cual entrega los últimos 15 videos y su <media:description> completo en 1 sola petición XML limpia.
    2. Si aún no conoce el channel_id o si el RSS falla, utiliza yt-dlp en modo solo-metadatos
       (skip_download=True) y guarda el channel_id en caché para futuras consultas RSS.
    3. Permite seleccionar cualquier video por ID o URL (reutilizando la caché RSS sin tráfico extra).
    """

    DEFAULT_CHANNEL_URL = "https://www.youtube.com/@NomidorLeveling/videos"

    def __init__(self, channel_url: str = DEFAULT_CHANNEL_URL, channel_id: Optional[str] = None) -> None:
        self.channel_url = channel_url
        self.channel_id = channel_id
        self._recent_cache: List[VideoMetadata] = []
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        }

    @staticmethod
    def extract_video_id(video_ref: str) -> Optional[str]:
        """Extrae el ID de 11 caracteres de YouTube desde una URL o un ID directo."""
        if not video_ref:
            return None
        clean = video_ref.strip()
        # ID directo de YouTube (11 caracteres alfanuméricos, guiones o guion bajo)
        if re.fullmatch(r"[a-zA-Z0-9_-]{11}", clean):
            return clean

        patterns = (
            r"(?:v=|/v/|/embed/|/shorts/|/live/)([a-zA-Z0-9_-]{11})",
            r"youtu\.be/([a-zA-Z0-9_-]{11})",
        )
        for pat in patterns:
            match = re.search(pat, clean)
            if match:
                return match.group(1)
        return None

    def get_latest_video(self) -> Optional[VideoMetadata]:
        """Obtiene el último video priorizando RSS XML y con respaldo en yt-dlp (solo metadatos)."""
        recent = self.get_recent_videos(limit=5)
        if not recent:
            return None
        for video in recent[:3]:
            if video.video_id and video.description:
                return video
        return recent[0]

    def get_recent_videos(self, limit: int = 15) -> List[VideoMetadata]:
        """Obtiene hasta los últimos 15 videos del canal en una sola petición RSS XML (Anti-Ban)."""
        safe_limit = max(1, min(int(limit), 15))

        # 1. Si no tenemos el channel_id aún, intentar resolverlo una sola vez para usar el RSS XML oficial
        if not self.channel_id:
            resolved_id = self._resolve_channel_id_light()
            if resolved_id:
                self.channel_id = resolved_id

        # 2. Consultar el Feed RSS XML público (entrega hasta 15 videos + descripciones en 1 sola llamada)
        if self.channel_id:
            videos = self._fetch_list_from_rss(self.channel_id, limit=safe_limit)
            if videos:
                self._recent_cache = videos
                return videos

        # 3. Respaldo seguro con yt-dlp (solo metadatos, sin descargar video)
        videos = self._fetch_list_via_ytdlp(limit=min(safe_limit, 10))
        if videos:
            self._recent_cache = videos
            return videos

        return self._recent_cache[:safe_limit]

    def get_video_by_id_or_url(self, video_ref: str) -> Optional[VideoMetadata]:
        """Obtiene un video específico por ID o URL reutilizando primero la caché/RSS (0 peticiones extra)."""
        video_id = self.extract_video_id(video_ref)
        if not video_id:
            return None

        # 1. Buscar primero en memoria (caché reciente) -> 0 peticiones de red
        for cached in self._recent_cache:
            if cached.video_id == video_id:
                return cached

        # 2. Consultar el RSS XML del canal (cubre los últimos 15 videos sin tocar yt-dlp)
        recent = self.get_recent_videos(limit=15)
        for item in recent:
            if item.video_id == video_id:
                return item

        # 3. Si es un video más antiguo pegado por URL/ID, obtener solo sus metadatos vía yt-dlp
        return self._fetch_single_video_via_ytdlp(video_id)

    def _fetch_list_from_rss(self, channel_id: str, limit: int = 15) -> List[VideoMetadata]:
        """Consulta el feed Atom XML público de YouTube para obtener los últimos videos y sus descripciones."""
        rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        try:
            resp = requests.get(rss_url, headers=self._headers, timeout=12)
            if resp.status_code != 200:
                logger.warning("Feed RSS devolvió HTTP %s para channel_id=%s", resp.status_code, channel_id)
                return []

            root = ET.fromstring(resp.text)
            ns = {
                "atom": "http://www.w3.org/2005/Atom",
                "yt": "http://www.youtube.com/xml/schemas/2015",
                "media": "http://search.yahoo.com/mrss/",
            }

            author_el = root.find("atom:author/atom:name", ns)
            channel_name = author_el.text if author_el is not None and author_el.text else "NomidorLeveling"

            entries = root.findall("atom:entry", ns)
            results: List[VideoMetadata] = []
            for entry in entries[:limit]:
                video_id_el = entry.find("yt:videoId", ns)
                title_el = entry.find("atom:title", ns)
                published_el = entry.find("atom:published", ns)
                desc_el = entry.find("media:group/media:description", ns)

                video_id = video_id_el.text.strip() if video_id_el is not None and video_id_el.text else ""
                if not video_id:
                    continue

                title = title_el.text.strip() if title_el is not None and title_el.text else "Sin título"
                published_at = published_el.text.strip() if published_el is not None and published_el.text else ""
                description = desc_el.text if desc_el is not None and desc_el.text else ""

                results.append(
                    VideoMetadata(
                        video_id=video_id,
                        title=title,
                        published_at=published_at,
                        description=description,
                        video_url=f"https://www.youtube.com/watch?v={video_id}",
                        channel_name=channel_name,
                    )
                )
            return results
        except Exception as exc:
            logger.warning("Error al leer RSS de YouTube: %s", exc)
            return []

    def _fetch_list_via_ytdlp(self, limit: int = 10) -> List[VideoMetadata]:
        """Usa yt-dlp en modo solo-metadatos (skip_download=True) como respaldo del canal."""
        try:
            import yt_dlp  # type: ignore

            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "playlistend": limit,
                "extract_flat": False,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.channel_url, download=False)
                if not info:
                    return []

                if info.get("channel_id"):
                    self.channel_id = info["channel_id"]

                entries = info.get("entries") or [info]
                results: List[VideoMetadata] = []
                for item in entries:
                    if not item:
                        continue
                    if item.get("channel_id") and not self.channel_id:
                        self.channel_id = item["channel_id"]
                    video_id = item.get("id", "")
                    if not video_id:
                        continue
                    results.append(
                        VideoMetadata(
                            video_id=video_id,
                            title=item.get("title", "Sin título"),
                            published_at=item.get("upload_date", ""),
                            description=item.get("description", ""),
                            video_url=item.get("webpage_url") or f"https://www.youtube.com/watch?v={video_id}",
                            channel_name=item.get("channel") or item.get("uploader") or "NomidorLeveling",
                        )
                    )
                return results
        except Exception as exc:
            logger.warning("Fallback yt-dlp no disponible o falló: %s", exc)
            return []

    def _fetch_single_video_via_ytdlp(self, video_id: str) -> Optional[VideoMetadata]:
        """Obtiene solo los metadatos de un video específico por su ID cuando no está en el RSS reciente."""
        try:
            import yt_dlp  # type: ignore

            url = f"https://www.youtube.com/watch?v={video_id}"
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "extract_flat": False,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                item = ydl.extract_info(url, download=False)
                if not item:
                    return None
                return VideoMetadata(
                    video_id=item.get("id") or video_id,
                    title=item.get("title", "Sin título"),
                    published_at=item.get("upload_date", ""),
                    description=item.get("description", ""),
                    video_url=item.get("webpage_url") or url,
                    channel_name=item.get("channel") or item.get("uploader") or "NomidorLeveling",
                )
        except Exception as exc:
            logger.warning("No se pudo obtener metadatos del video %s vía yt-dlp: %s", video_id, exc)
            return None

    def _resolve_channel_id_light(self) -> Optional[str]:
        """Obtiene el channel_id UC... una única vez para activar el RSS XML."""
        try:
            cookies = {"CONSENT": "YES+cb.20210328-17-p0.en+FX+410"}
            resp = requests.get(self.channel_url, headers=self._headers, cookies=cookies, timeout=12)
            if resp.status_code == 200:
                match = re.search(r'"externalId"\s*:\s*"(UC[a-zA-Z0-9_-]{22})"', resp.text)
                if not match:
                    match = re.search(r'channel_id=(UC[a-zA-Z0-9_-]{22})', resp.text)
                if match:
                    return match.group(1)
        except Exception as exc:
            logger.warning("No se pudo resolver el channel_id ligero: %s", exc)
        return None
