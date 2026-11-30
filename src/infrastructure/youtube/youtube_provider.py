import logging
import re
import xml.etree.ElementTree as ET
from typing import Optional
import requests
from src.domain.entities import VideoMetadata
from src.domain.ports import IVideoProvider

logger = logging.getLogger(__name__)


class YouTubeProvider(IVideoProvider):
    """Adaptador de Infraestructura para obtener el último video de @NomidorLeveling
    aplicando las mejores prácticas Anti-Baneo:
    1. Usa prioritariamente el Feed RSS/Atom oficial de YouTube (0% riesgo de bloqueo de IP o CAPTCHA),
       el cual entrega el <media:description> completo en XML limpio.
    2. Si aún no conoce el channel_id o si el RSS falla, utiliza yt-dlp en modo solo-metadatos
       (skip_download=True, playlistend=1) y guarda el channel_id en caché.
    """

    DEFAULT_CHANNEL_URL = "https://www.youtube.com/@NomidorLeveling/videos"

    def __init__(self, channel_url: str = DEFAULT_CHANNEL_URL, channel_id: Optional[str] = None) -> None:
        self.channel_url = channel_url
        self.channel_id = channel_id
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        }

    def get_latest_video(self) -> Optional[VideoMetadata]:
        """Obtiene el último video priorizando RSS XML y con respaldo en yt-dlp (solo metadatos)."""
        # 1. Si ya tenemos el channel_id, vamos directo al Feed RSS público (Cero scraping HTML)
        if self.channel_id:
            video = self._fetch_from_rss(self.channel_id)
            if video:
                return video

        # 2. Intentar resolver channel_id + último video vía yt-dlp (modo metadatos silencioso)
        video = self._fetch_via_ytdlp()
        if video:
            return video

        # 3. Fallback: resolver channel_id ligero y consultar RSS
        resolved_id = self._resolve_channel_id_light()
        if resolved_id:
            self.channel_id = resolved_id
            return self._fetch_from_rss(resolved_id)

        return None

    def _fetch_from_rss(self, channel_id: str) -> Optional[VideoMetadata]:
        """Consulta el feed Atom XML público de YouTube para obtener el último video y su descripción."""
        rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        try:
            resp = requests.get(rss_url, headers=self._headers, timeout=12)
            if resp.status_code != 200:
                logger.warning("Feed RSS devolvió HTTP %s para channel_id=%s", resp.status_code, channel_id)
                return None

            root = ET.fromstring(resp.text)
            ns = {
                "atom": "http://www.w3.org/2005/Atom",
                "yt": "http://www.youtube.com/xml/schemas/2015",
                "media": "http://search.yahoo.com/mrss/",
            }

            author_el = root.find("atom:author/atom:name", ns)
            channel_name = author_el.text if author_el is not None and author_el.text else "NomidorLeveling"

            # Buscar el primer <entry> que sea un video normal (evitar Shorts si no tienen descripción)
            entries = root.findall("atom:entry", ns)
            if not entries:
                return None

            for entry in entries[:3]:
                video_id_el = entry.find("yt:videoId", ns)
                title_el = entry.find("atom:title", ns)
                published_el = entry.find("atom:published", ns)
                desc_el = entry.find("media:group/media:description", ns)

                video_id = video_id_el.text.strip() if video_id_el is not None and video_id_el.text else ""
                title = title_el.text.strip() if title_el is not None and title_el.text else "Sin título"
                published_at = published_el.text.strip() if published_el is not None and published_el.text else ""
                description = desc_el.text if desc_el is not None and desc_el.text else ""

                if video_id and description:
                    return VideoMetadata(
                        video_id=video_id,
                        title=title,
                        published_at=published_at,
                        description=description,
                        video_url=f"https://www.youtube.com/watch?v={video_id}",
                        channel_name=channel_name,
                    )

            # Si el primer video no tenía descripción, devolver igualmente el primer entry
            first = entries[0]
            vid = first.find("yt:videoId", ns)
            tit = first.find("atom:title", ns)
            pub = first.find("atom:published", ns)
            dsc = first.find("media:group/media:description", ns)
            if vid is not None and vid.text:
                return VideoMetadata(
                    video_id=vid.text.strip(),
                    title=tit.text.strip() if tit is not None and tit.text else "",
                    published_at=pub.text.strip() if pub is not None and pub.text else "",
                    description=dsc.text if dsc is not None and dsc.text else "",
                    video_url=f"https://www.youtube.com/watch?v={vid.text.strip()}",
                    channel_name=channel_name,
                )
        except Exception as exc:
            logger.warning("Error al leer RSS de YouTube: %s", exc)
        return None

    def _fetch_via_ytdlp(self) -> Optional[VideoMetadata]:
        """Usa yt-dlp en modo solo-metadatos (playlistend=1, skip_download=True)."""
        try:
            import yt_dlp  # type: ignore

            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "playlistend": 1,
                "extract_flat": False,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.channel_url, download=False)
                if not info:
                    return None

                # Guardar el channel_id para que las próximas consultas usen el RSS XML directo
                if info.get("channel_id"):
                    self.channel_id = info["channel_id"]

                entries = info.get("entries") or []
                first_video = entries[0] if entries else info
                if not first_video:
                    return None

                if first_video.get("channel_id") and not self.channel_id:
                    self.channel_id = first_video["channel_id"]

                video_id = first_video.get("id", "")
                if not video_id:
                    return None

                return VideoMetadata(
                    video_id=video_id,
                    title=first_video.get("title", "Sin título"),
                    published_at=first_video.get("upload_date", ""),
                    description=first_video.get("description", ""),
                    video_url=first_video.get("webpage_url") or f"https://www.youtube.com/watch?v={video_id}",
                    channel_name=first_video.get("channel") or first_video.get("uploader") or "NomidorLeveling",
                )
        except Exception as exc:
            logger.warning("Fallback yt-dlp no disponible o falló: %s", exc)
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
