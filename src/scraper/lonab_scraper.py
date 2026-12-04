"""
Hyperion V7 - Scraper PDF LONAB
Téléchargement programme hippique depuis https://lonab.bf/programme-pmub

CORRECTION : Ajout pattern DD-MM_YYYY (ex: 12-05_2026) observé sur le site
             + suppression du fallback mois/année qui causait des PDF erronés
"""

import requests
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Tuple, List
from enum import Enum
import time

from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning, log_processing


class ScraperStatus(Enum):
    FOUND       = "found"
    NOT_FOUND   = "not_found"
    UNAVAILABLE = "unavailable"


class ScraperResult:
    def __init__(
        self,
        status: ScraperStatus,
        pdf_path: Optional[Path] = None,
        url: Optional[str] = None,
        reason: str = ""
    ):
        self.status   = status
        self.pdf_path = pdf_path
        self.url      = url
        self.reason   = reason

    def __bool__(self):
        return self.status == ScraperStatus.FOUND


class LONABScraper:
    """Scraper pour télécharger programmes LONAB"""

    INDEX_URL = "https://lonab.bf/programme-pmub"
    BASE_SITE = "https://lonab.bf"

    def __init__(self):
        self.base_url       = config.get('scraper.lonab_url', self.INDEX_URL)
        self.timeout        = config.get('scraper.timeout_seconds', 30)
        self.retry_attempts = config.get('scraper.retry_attempts', 3)
        self.retry_delay    = config.get('scraper.retry_delay_seconds', 5)

        self.headers = {
            'User-Agent': config.get(
                'scraper.user_agent',
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'
            ),
            'Accept':          'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'fr-FR,fr;q=0.9',
            'Referer':         'https://lonab.bf/',
            'Connection':      'keep-alive',
        }

        self.cache_dir = Path(config.get_path('data/cache'))
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"✅ LONAB Scraper initialisé : {self.base_url}")

    # ════════════════════════════════════════════════════════════════════
    #  API PUBLIQUE
    # ════════════════════════════════════════════════════════════════════

    def get_program_status(
        self,
        date: Optional[datetime] = None,
        force_download: bool = False
    ) -> ScraperResult:
        """
        Point d'entrée principal. Retourne toujours un ScraperResult typé.

        Statuts possibles :
          FOUND       — PDF téléchargé (ou servi depuis cache)
          NOT_FOUND   — page accessible, mais pas de programme pour cette date
          UNAVAILABLE — site injoignable, timeout, erreur réseau ou parsing
        """
        if date is None:
            date = datetime.now()

        log_processing(f"Recherche programme LONAB pour le {date.strftime('%d/%m/%Y')}")

        # 1. Cache
        if not force_download:
            cached = self._get_cached_pdf(date)
            if cached:
                log_success(f"Cache hit : {cached}")
                return ScraperResult(ScraperStatus.FOUND, pdf_path=cached, url=self.base_url)

        # 2. Charger la page index
        html = self._fetch_index_page()
        if html is None:
            log_error("Page index LONAB inaccessible — scraper indisponible")
            return ScraperResult(
                ScraperStatus.UNAVAILABLE,
                reason="Impossible de joindre https://lonab.bf/programme-pmub"
            )

        # 3. Extraire le lien PDF correspondant à la date
        pdf_url = self._find_pdf_url_for_date(html, date)
        if pdf_url is None:
            log_warning(f"Aucun programme publié pour le {date.strftime('%d/%m/%Y')}")
            return ScraperResult(
                ScraperStatus.NOT_FOUND,
                reason=f"Aucun lien PDF trouvé pour {date.strftime('%d/%m/%Y')} sur la page index"
            )

        # 4. Télécharger le PDF
        pdf_path = self._download_pdf(pdf_url, date)
        if pdf_path is None:
            log_error(f"Échec téléchargement PDF : {pdf_url}")
            return ScraperResult(
                ScraperStatus.UNAVAILABLE,
                reason=f"URL trouvée ({pdf_url}) mais téléchargement impossible"
            )

        log_success(f"Programme téléchargé : {pdf_path}")
        return ScraperResult(ScraperStatus.FOUND, pdf_path=pdf_path, url=pdf_url)

    # Rétrocompatibilité avec l'ancienne API
    def download_today_program(
        self,
        date: Optional[datetime] = None,
        force_download: bool = False
    ) -> Tuple[Optional[Path], Optional[str]]:
        result = self.get_program_status(date, force_download)
        return (result.pdf_path, result.url)

    # ════════════════════════════════════════════════════════════════════
    #  LECTURE PAGE INDEX
    # ════════════════════════════════════════════════════════════════════

    def _fetch_index_page(self) -> Optional[str]:
        """
        Télécharge la page index LONAB.
        Retourne le HTML brut, ou None si le site est injoignable.
        """
        for attempt in range(1, self.retry_attempts + 1):
            try:
                resp = requests.get(
                    self.base_url,
                    headers=self.headers,
                    timeout=self.timeout,
                    allow_redirects=True
                )
                if resp.status_code == 200:
                    return resp.text
                logger.warning(f"Page index HTTP {resp.status_code} (tentative {attempt}/{self.retry_attempts})")

            except requests.exceptions.Timeout:
                log_warning(f"Timeout page index (tentative {attempt}/{self.retry_attempts})")

            except requests.exceptions.RequestException as e:
                log_warning(f"Erreur réseau page index (tentative {attempt}/{self.retry_attempts}) : {e}")

            if attempt < self.retry_attempts:
                time.sleep(self.retry_delay)

        log_error("Échec récupération page index LONAB après toutes les tentatives")
        return None

    # ════════════════════════════════════════════════════════════════════
    #  EXTRACTION LIEN PDF PAR DATE
    # ════════════════════════════════════════════════════════════════════

    def _build_date_patterns(self, date: datetime) -> List[str]:
        """
        Construit tous les patterns de date possibles observés sur LONAB.

        Exemples réels observés sur le site :
          JH_PMUB_DU_13-05-2026.pdf     → pattern : 13-05-2026  (standard)
          JH_PMUB_DU_12-05_2026_0.pdf   → pattern : 12-05_2026  ← BUG CORRIGÉ
          JH_PMU_DU_11-05-2026.pdf      → pattern : 11-05-2026
          JH_PMU_DU_DU_07-05-2026.pdf   → pattern : 07-05-2026
          JH-PMU-DU_06-05-2026.pdf      → pattern : 06-05-2026
          JH_PMUB_DU_05-05_2026.pdf     → pattern : 05-05_2026
        """
        dd   = date.strftime('%d')
        mm   = date.strftime('%m')
        yyyy = date.strftime('%Y')

        return [
            f"{dd}-{mm}-{yyyy}",   # 12-05-2026  (séparateurs tirets — standard)
            f"{dd}-{mm}_{yyyy}",   # 12-05_2026  (tiret day-month, underscore avant année)
            f"{dd}_{mm}_{yyyy}",   # 12_05_2026  (tout underscores)
            f"{dd}_{mm}-{yyyy}",   # 12_05-2026  (variante mixte inverse)
            f"{yyyy}-{mm}-{dd}",   # 2026-05-12  (format ISO)
            f"{yyyy}_{mm}_{dd}",   # 2026_05_12  (format ISO underscores)
        ]

    def _find_pdf_url_for_date(self, html: str, date: datetime) -> Optional[str]:
        """
        Cherche dans le HTML le lien PDF correspondant EXACTEMENT à la date.

        IMPORTANT : le fallback "même mois/année" a été supprimé car il causait
        des téléchargements de PDF d'une autre date (ex: demain au lieu d'aujourd'hui).
        Si aucun pattern exact ne correspond → retourne None (NOT_FOUND propre).
        """
        from bs4 import BeautifulSoup
        from urllib.parse import urljoin

        try:
            soup     = BeautifulSoup(html, 'html.parser')
            patterns = self._build_date_patterns(date)
            text_patterns = patterns + [date.strftime('%d/%m/%Y')]

            # Collecter tous les liens PDF de la page
            all_pdf_links = []
            pdf_tags = []
            for tag in soup.find_all(['a', 'iframe', 'embed', 'object']):
                href = tag.get('href') or tag.get('src') or tag.get('data') or ''
                if '.pdf' not in href.lower():
                    continue
                full_url = urljoin(self.BASE_SITE, href)
                all_pdf_links.append(full_url)
                pdf_tags.append((full_url, tag.get_text(" ", strip=True)))

            logger.info(f"🔍 {len(all_pdf_links)} lien(s) PDF trouvé(s) sur la page LONAB")

            # Debug : afficher tous les liens disponibles
            for url in all_pdf_links:
                logger.info(f"   Disponible : {url}")

            # Chercher correspondance EXACTE sur l'URL (tous patterns)
            for url in all_pdf_links:
                for pattern in patterns:
                    if pattern in url:
                        logger.info(
                            f"✅ PDF exact pour {date.strftime('%d/%m/%Y')} "
                            f"(pattern '{pattern}') : {url}"
                        )
                        return url

            # Chercher correspondance EXACTE sur le texte du lien PDF
            for url, link_text in pdf_tags:
                if not link_text:
                    continue
                for pattern in text_patterns:
                    if pattern in link_text:
                        logger.info(
                            f"✅ PDF exact pour {date.strftime('%d/%m/%Y')} "
                            f"(texte '{pattern}') : {url}"
                        )
                        return url

            # Aucune correspondance exacte — log clair, pas de fallback
            log_warning(
                f"⚠️ Aucun PDF exact pour {date.strftime('%d/%m/%Y')}.\n"
                f"   Patterns testés : {patterns}\n"
                f"   Liens disponibles : {all_pdf_links}"
            )
            return None

        except Exception as e:
            log_error(f"Erreur parsing page index : {e}")
            return None

    # ════════════════════════════════════════════════════════════════════
    #  TÉLÉCHARGEMENT PDF
    # ════════════════════════════════════════════════════════════════════

    def _download_pdf(self, url: str, date: datetime) -> Optional[Path]:
        """Télécharge et valide un PDF depuis une URL directe."""
        for attempt in range(1, self.retry_attempts + 1):
            try:
                resp = requests.get(
                    url,
                    headers=self.headers,
                    timeout=self.timeout,
                    allow_redirects=True,
                    stream=True
                )

                if resp.status_code != 200:
                    logger.warning(f"HTTP {resp.status_code} pour {url} (tentative {attempt}/{self.retry_attempts})")
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.retry_attempts:
                        time.sleep(self.retry_delay)
                        continue
                    return None

                content = resp.content

                # Vérifier taille minimale (évite pages d'erreur HTML déguisées en 200)
                if len(content) < 5000:
                    log_warning(f"⚠️ Fichier trop petit ({len(content)} octets) — probablement une erreur")
                    return None

                pdf_path = self._save_pdf(content, date)

                if self._validate_pdf(pdf_path):
                    log_success(f"✅ PDF téléchargé ({len(content)} octets) : {url}")
                    return pdf_path

                pdf_path.unlink(missing_ok=True)
                log_warning(f"⚠️ PDF invalide après validation : {url}")
                return None

            except requests.exceptions.Timeout:
                log_warning(f"Timeout PDF (tentative {attempt}/{self.retry_attempts})")
                if attempt < self.retry_attempts:
                    time.sleep(self.retry_delay)

            except requests.exceptions.RequestException as e:
                log_warning(f"Erreur téléchargement PDF (tentative {attempt}/{self.retry_attempts}) : {e}")
                if attempt < self.retry_attempts:
                    time.sleep(self.retry_delay)
                    continue
                return None

        return None

    # ════════════════════════════════════════════════════════════════════
    #  UTILITAIRES
    # ════════════════════════════════════════════════════════════════════

    def _save_pdf(self, content: bytes, date: datetime) -> Path:
        filename = f"lonab_{date.strftime('%Y%m%d')}.pdf"
        pdf_path = self.cache_dir / filename
        with open(pdf_path, 'wb') as f:
            f.write(content)
        return pdf_path

    def _validate_pdf(self, pdf_path: Path) -> bool:
        try:
            if pdf_path.stat().st_size < 1024:
                return False

            with open(pdf_path, 'rb') as f:
                if f.read(4) != b'%PDF':
                    return False

            try:
                from PyPDF2 import PdfReader
                reader = PdfReader(pdf_path)
                if len(reader.pages) < 1:
                    return False
                text = reader.pages[0].extract_text().lower()
                keywords = ['course', 'cheval', 'hippodrome', 'partant', 'pmu', 'lonab']
                if not any(kw in text for kw in keywords):
                    logger.debug("Aucun mot-clé hippique détecté dans le PDF")
            except Exception as e:
                logger.debug(f"PyPDF2 non bloquant : {e}")

            return True

        except Exception as e:
            logger.debug(f"Erreur validation : {e}")
            return False

    def _get_cached_pdf(self, date: datetime) -> Optional[Path]:
        filename    = f"lonab_{date.strftime('%Y%m%d')}.pdf"
        cached_path = self.cache_dir / filename
        if cached_path.exists() and self._validate_pdf(cached_path):
            return cached_path
        return None

    def clear_cache(self, older_than_days: int = 7):
        """Supprime les PDF en cache plus vieux que N jours."""
        date_limite = datetime.now() - timedelta(days=older_than_days)
        deleted = 0
        for pdf_file in self.cache_dir.glob("lonab_*.pdf"):
            try:
                date_str  = pdf_file.stem.replace('lonab_', '')
                file_date = datetime.strptime(date_str, '%Y%m%d')
                if file_date < date_limite:
                    pdf_file.unlink()
                    deleted += 1
            except Exception:
                continue
        if deleted > 0:
            log_success(f"🗑️ {deleted} PDF anciens supprimés du cache")
