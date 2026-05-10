"""
Hyperion V7 - Scraper PDF LONAB
Téléchargement programme hippique depuis https://lonab.bf/programme-pmub
"""

import requests
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Tuple
from enum import Enum
import time

from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning, log_processing


class ScraperStatus(Enum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    UNAVAILABLE = "unavailable"


class ScraperResult:
    def __init__(self, status: ScraperStatus, pdf_path: Optional[Path] = None, url: Optional[str] = None, reason: str = ""):
        self.status = status
        self.pdf_path = pdf_path
        self.url = url
        self.reason = reason

    def __bool__(self):
        return self.status == ScraperStatus.FOUND


class LONABScraper:
    """Scraper pour télécharger programmes LONAB"""

    INDEX_URL = "https://lonab.bf/programme-pmub"
    BASE_SITE  = "https://lonab.bf"

    def __init__(self):
        self.base_url       = config.get('scraper.lonab_url', self.INDEX_URL)
        self.timeout        = config.get('scraper.timeout_seconds', 30)
        self.retry_attempts = config.get('scraper.retry_attempts', 3)
        self.retry_delay    = config.get('scraper.retry_delay_seconds', 5)

        self.headers = {
            'User-Agent': config.get(
                'scraper.user_agent',
                'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'
            ),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'fr-FR,fr;q=0.9',
            'Connection': 'keep-alive',
        }

        self.cache_dir = config.get_path('data/cache')
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"✅ LONAB Scraper initialisé : {self.base_url}")

    # ------------------------------------------------------------------ #
    #  API PUBLIQUE                                                         #
    # ------------------------------------------------------------------ #

    def get_program_status(self, date: Optional[datetime] = None, force_download: bool = False) -> ScraperResult:
        """
        Point d'entrée principal. Retourne toujours un ScraperResult typé.

        Status possibles :
          - FOUND       : PDF téléchargé (ou depuis cache)
          - NOT_FOUND   : page accessible, mais pas de programme pour cette date
          - UNAVAILABLE : site injoignable, timeout, erreur réseau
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
        index_result = self._fetch_index_page()
        if index_result is None:
            # Le site est injoignable → UNAVAILABLE
            log_error("Page index LONAB inaccessible — scraper indisponible")
            return ScraperResult(
                ScraperStatus.UNAVAILABLE,
                reason="Impossible de joindre https://lonab.bf/programme-pmub"
            )

        # 3. Extraire le lien PDF correspondant à la date
        pdf_url = self._find_pdf_url_for_date(index_result, date)
        if pdf_url is None:
            # Page OK, mais pas de programme pour cette date → NOT_FOUND
            log_warning(f"Aucun programme publié pour le {date.strftime('%d/%m/%Y')}")
            return ScraperResult(
                ScraperStatus.NOT_FOUND,
                reason=f"Aucun lien PDF trouvé pour {date.strftime('%d/%m/%Y')} sur la page index"
            )

        # 4. Télécharger le PDF
        pdf_path = self._download_pdf(pdf_url, date)
        if pdf_path is None:
            # URL trouvée mais téléchargement échoué → UNAVAILABLE (erreur technique)
            log_error(f"Échec téléchargement PDF : {pdf_url}")
            return ScraperResult(
                ScraperStatus.UNAVAILABLE,
                reason=f"URL trouvée ({pdf_url}) mais téléchargement impossible"
            )

        log_success(f"Programme téléchargé : {pdf_path}")
        return ScraperResult(ScraperStatus.FOUND, pdf_path=pdf_path, url=pdf_url)

    # Rétrocompatibilité avec l'ancienne API
    def download_today_program(self, date: Optional[datetime] = None, force_download: bool = False) -> Tuple[Optional[Path], Optional[str]]:
        result = self.get_program_status(date, force_download)
        return (result.pdf_path, result.url)

    # ------------------------------------------------------------------ #
    #  LECTURE PAGE INDEX                                                   #
    # ------------------------------------------------------------------ #

    def _fetch_index_page(self) -> Optional[str]:
        """
        Télécharge la page index LONAB.
        Retourne le HTML ou None si le site est injoignable.
        """
        for attempt in range(1, self.retry_attempts + 1):
            try:
                resp = requests.get(
                    self.INDEX_URL,
                    headers=self.headers,
                    timeout=self.timeout,
                    allow_redirects=True
                )
                if resp.status_code == 200:
                    return resp.text
                logger.warning(f"Page index HTTP {resp.status_code} (tentative {attempt})")
            except requests.exceptions.Timeout:
                log_warning(f"Timeout page index (tentative {attempt}/{self.retry_attempts})")
            except requests.exceptions.RequestException as e:
                log_error(f"Erreur réseau page index : {e}")
                return None   # Pas la peine de retenter une erreur réseau dure

            if attempt < self.retry_attempts:
                time.sleep(self.retry_delay)

        return None

    # ------------------------------------------------------------------ #
    #  EXTRACTION LIEN PDF PAR DATE                                         #
    # ------------------------------------------------------------------ #

    def _find_pdf_url_for_date(self, html: str, date: datetime) -> Optional[str]:
        """
        Cherche dans le HTML le lien PDF correspondant à la date.

        Gère les variantes de nommage observées sur LONAB :
          JH_PMU_DU_10-05-2026.pdf
          JH_PMU_DU_DU_07-05-2026.pdf
          JH-PMU-DU_06-05-2026.pdf
          JH_PMUB_DU_05-05_2026.pdf
        """
        from bs4 import BeautifulSoup
        from urllib.parse import urljoin

        try:
            soup = BeautifulSoup(html, 'html.parser')
            date_str = date.strftime('%d-%m-%Y')   # ex: 10-05-2026
            date_str2 = date.strftime('%d_%m_%Y')  # ex: 10_05_2026 (variante)

            best_url = None
            fallback_urls = []

            for tag in soup.find_all(['a', 'iframe', 'embed', 'object']):
                href = tag.get('href') or tag.get('src') or tag.get('data') or ''
                if '.pdf' not in href.lower():
                    continue

                full_url = urljoin(self.BASE_SITE, href)

                # Correspondance exacte avec la date
                if date_str in href or date_str2 in href:
                    best_url = full_url
                    logger.info(f"✅ Lien PDF exact trouvé : {full_url}")
                    break

                # Correspondance partielle (même mois/année) → fallback
                month_year = date.strftime('%m-%Y')
                month_year2 = date.strftime('%m_%Y')
                if month_year in href or month_year2 in href:
                    fallback_urls.append(full_url)

            if best_url:
                return best_url

            if fallback_urls:
                log_warning(f"Pas de correspondance exacte — fallback sur : {fallback_urls[0]}")
                return fallback_urls[0]

            return None

        except Exception as e:
            log_error(f"Erreur parsing page index : {e}")
            return None

    # ------------------------------------------------------------------ #
    #  TÉLÉCHARGEMENT PDF                                                   #
    # ------------------------------------------------------------------ #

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
                    logger.debug(f"HTTP {resp.status_code} pour {url}")
                    return None

                content_type = resp.headers.get('Content-Type', '').lower()
                if 'pdf' not in content_type:
                    logger.debug(f"Content-Type inattendu : {content_type}")
                    return None

                pdf_path = self._save_pdf(resp.content, date)

                if self._validate_pdf(pdf_path):
                    return pdf_path

                pdf_path.unlink(missing_ok=True)
                return None

            except requests.exceptions.Timeout:
                log_warning(f"Timeout PDF (tentative {attempt}/{self.retry_attempts})")
                if attempt < self.retry_attempts:
                    time.sleep(self.retry_delay)
            except requests.exceptions.RequestException as e:
                log_error(f"Erreur téléchargement PDF : {e}")
                return None

        return None

    # ------------------------------------------------------------------ #
    #  UTILITAIRES (inchangés)                                              #
    # ------------------------------------------------------------------ #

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
        filename = f"lonab_{date.strftime('%Y%m%d')}.pdf"
        cached_path = self.cache_dir / filename
        if cached_path.exists() and self._validate_pdf(cached_path):
            return cached_path
        return None

    def clear_cache(self, older_than_days: int = 7):
        date_limite = datetime.now() - timedelta(days=older_than_days)
        deleted = 0
        for pdf_file in self.cache_dir.glob("lonab_*.pdf"):
            try:
                date_str = pdf_file.stem.replace('lonab_', '')
                file_date = datetime.strptime(date_str, '%Y%m%d')
                if file_date < date_limite:
                    pdf_file.unlink()
                    deleted += 1
            except Exception:
                continue
        if deleted > 0:
            log_success(f"🗑️ {deleted} PDF anciens supprimés du cache")
