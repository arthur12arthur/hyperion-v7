"""
Hyperion V7 - Scraper PDF LONAB
Téléchargement programme hippique depuis https://lonab.bf/programme-pmub
"""

import requests
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Tuple
import time

from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning, log_processing


class LONABScraper:
    """Scraper pour télécharger programmes LONAB"""
    
    def __init__(self):
        """Initialise le scraper"""
        self.base_url = config.get('scraper.lonab_url')
        self.timeout = config.get('scraper.timeout_seconds', 30)
        self.retry_attempts = config.get('scraper.retry_attempts', 3)
        self.retry_delay = config.get('scraper.retry_delay_seconds', 5)
        
        # Headers réalistes
        self.headers = {
            'User-Agent': config.get('scraper.user_agent'),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7',
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
        }
        
        # Créer répertoire cache
        self.cache_dir = config.get_path('data/cache')
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"✅ LONAB Scraper initialisé : {self.base_url}")
    
    def download_today_program(
        self,
        date: Optional[datetime] = None,
        force_download: bool = False
    ) -> Tuple[Optional[Path], Optional[str]]:
        """
        Télécharge le programme du jour
        
        Args:
            date: Date du programme (défaut: aujourd'hui)
            force_download: Force téléchargement même si cache existe
            
        Returns:
            Tuple (Path du PDF téléchargé, URL source) ou (None, None) si échec
        """
        
        if date is None:
            date = datetime.now()
        
        log_processing(f"Recherche programme LONAB pour le {date.strftime('%d/%m/%Y')}")
        
        # Vérifier cache existant
        cached_pdf = self._get_cached_pdf(date)
        if cached_pdf and not force_download:
            log_success(f"Programme trouvé en cache : {cached_pdf}")
            return cached_pdf, self.base_url
        
        # Construire URLs possibles
        urls_to_try = self._build_possible_urls(date)
        
        # Tentatives de téléchargement
        for url in urls_to_try:
            logger.info(f"🔍 Tentative : {url}")
            
            pdf_path = self._download_pdf(url, date)
            
            if pdf_path:
                log_success(f"✅ Programme téléchargé : {pdf_path}")
                return pdf_path, url
            
            # Délai entre tentatives
            time.sleep(1)
        
        # Aucun PDF trouvé
        log_error(f"❌ Aucun programme trouvé pour le {date.strftime('%d/%m/%Y')}")
        return None, None
    
    def _build_possible_urls(self, date: datetime) -> list:
        """
        Construit liste URLs possibles pour une date
        
        Args:
            date: Date du programme
            
        Returns:
            Liste URLs à tester
        """
        
        urls = []
        
        # Format 1 : URL de base (le plus probable pour LONAB)
        # https://lonab.bf/programme-pmub
        urls.append(self.base_url)
        
        # Format 2 : URL avec date YYYY-MM-DD
        # https://lonab.bf/programme-pmub?date=2026-05-08
        urls.append(f"{self.base_url}?date={date.strftime('%Y-%m-%d')}")
        
        # Format 3 : URL avec date DD-MM-YYYY
        # https://lonab.bf/programme-pmub?date=08-05-2026
        urls.append(f"{self.base_url}?date={date.strftime('%d-%m-%Y')}")
        
        # Format 4 : URL avec date DD/MM/YYYY encodée
        # https://lonab.bf/programme-pmub?date=08%2F05%2F2026
        date_encoded = date.strftime('%d%%2F%m%%2F%Y')
        urls.append(f"{self.base_url}?date={date_encoded}")
        
        # Format 5 : Chemins possibles avec date
        # https://lonab.bf/programmes/2026-05-08.pdf
        urls.append(f"https://lonab.bf/programmes/{date.strftime('%Y-%m-%d')}.pdf")
        urls.append(f"https://lonab.bf/programmes/{date.strftime('%d-%m-%Y')}.pdf")
        
        # Format 6 : Avec année-mois dans chemin
        # https://lonab.bf/programmes/2026-05/08.pdf
        urls.append(f"https://lonab.bf/programmes/{date.strftime('%Y-%m')}/{date.strftime('%d')}.pdf")
        
        return urls
    
    def _download_pdf(self, url: str, date: datetime) -> Optional[Path]:
        """
        Télécharge PDF depuis URL
        
        Args:
            url: URL à télécharger
            date: Date du programme
            
        Returns:
            Path du fichier téléchargé ou None si échec
        """
        
        for attempt in range(1, self.retry_attempts + 1):
            try:
                # Requête HTTP
                response = requests.get(
                    url,
                    headers=self.headers,
                    timeout=self.timeout,
                    allow_redirects=True,
                    stream=True
                )
                
                # Vérifier succès
                if response.status_code != 200:
                    logger.debug(f"   ❌ HTTP {response.status_code}")
                    return None
                
                # Vérifier Content-Type
                content_type = response.headers.get('Content-Type', '').lower()
                
                # Accepter PDF ou HTML qui pourrait contenir le PDF
                if 'pdf' not in content_type and 'html' not in content_type:
                    logger.debug(f"   ❌ Content-Type invalide : {content_type}")
                    return None
                
                # Si HTML, vérifier si c'est une page avec lien PDF
                if 'html' in content_type:
                    # Chercher lien PDF dans HTML
                    html_content = response.text
                    pdf_url = self._extract_pdf_from_html(html_content, url)
                    
                    if pdf_url:
                        logger.info(f"   🔗 Lien PDF trouvé dans HTML : {pdf_url}")
                        # Télécharger le vrai PDF
                        return self._download_pdf(pdf_url, date)
                    else:
                        logger.debug(f"   ❌ Aucun lien PDF dans HTML")
                        return None
                
                # Sauvegarder PDF
                pdf_path = self._save_pdf(response.content, date)
                
                # Valider PDF
                if self._validate_pdf(pdf_path):
                    return pdf_path
                else:
                    logger.debug(f"   ❌ PDF invalide ou corrompu")
                    pdf_path.unlink()
                    return None
                
            except requests.exceptions.Timeout:
                log_warning(f"   ⏱️ Timeout (tentative {attempt}/{self.retry_attempts})")
                if attempt < self.retry_attempts:
                    time.sleep(self.retry_delay)
                    
            except requests.exceptions.RequestException as e:
                logger.debug(f"   ❌ Erreur requête : {e}")
                return None
            
            except Exception as e:
                log_error(f"   ❌ Erreur inattendue : {e}")
                return None
        
        return None
    
    def _extract_pdf_from_html(self, html_content: str, base_url: str) -> Optional[str]:
        """
        Extrait URL PDF depuis contenu HTML
        
        Args:
            html_content: Contenu HTML
            base_url: URL de base pour chemins relatifs
            
        Returns:
            URL PDF ou None
        """
        from bs4 import BeautifulSoup
        from urllib.parse import urljoin
        
        try:
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Chercher liens PDF
            # Patterns possibles : <a href="...pdf">, <iframe src="...pdf">, etc.
            
            # 1. Liens <a>
            for link in soup.find_all('a', href=True):
                href = link['href']
                if '.pdf' in href.lower():
                    return urljoin(base_url, href)
            
            # 2. Iframes
            for iframe in soup.find_all('iframe', src=True):
                src = iframe['src']
                if '.pdf' in src.lower():
                    return urljoin(base_url, src)
            
            # 3. Embed
            for embed in soup.find_all('embed', src=True):
                src = embed['src']
                if '.pdf' in src.lower():
                    return urljoin(base_url, src)
            
            # 4. Object
            for obj in soup.find_all('object', data=True):
                data = obj['data']
                if '.pdf' in data.lower():
                    return urljoin(base_url, data)
            
            return None
            
        except Exception as e:
            logger.debug(f"Erreur parsing HTML : {e}")
            return None
    
    def _save_pdf(self, content: bytes, date: datetime) -> Path:
        """
        Sauvegarde contenu PDF
        
        Args:
            content: Contenu binaire PDF
            date: Date du programme
            
        Returns:
            Path du fichier sauvegardé
        """
        filename = f"lonab_{date.strftime('%Y%m%d')}.pdf"
        pdf_path = self.cache_dir / filename
        
        with open(pdf_path, 'wb') as f:
            f.write(content)
        
        return pdf_path
    
    def _validate_pdf(self, pdf_path: Path) -> bool:
        """
        Valide que le fichier est un PDF valide
        
        Args:
            pdf_path: Chemin du PDF
            
        Returns:
            True si valide, False sinon
        """
        try:
            # Vérifier taille minimum (1 KB)
            if pdf_path.stat().st_size < 1024:
                return False
            
            # Vérifier magic bytes PDF
            with open(pdf_path, 'rb') as f:
                header = f.read(4)
                if header != b'%PDF':
                    return False
            
            # Tentative lecture avec PyPDF2
            try:
                from PyPDF2 import PdfReader
                
                reader = PdfReader(pdf_path)
                
                # Vérifier au moins 1 page
                if len(reader.pages) < 1:
                    return False
                
                # Vérifier qu'on peut lire la première page
                first_page = reader.pages[0]
                text = first_page.extract_text()
                
                # Vérifier présence mots-clés hippiques
                keywords = ['course', 'cheval', 'hippodrome', 'partant', 'pmu', 'lonab']
                text_lower = text.lower()
                
                if any(keyword in text_lower for keyword in keywords):
                    return True
                
            except Exception as e:
                logger.debug(f"Erreur validation PyPDF2 : {e}")
                # Pas bloquant si PyPDF2 échoue mais magic bytes OK
                return True
            
            return True
            
        except Exception as e:
            logger.debug(f"Erreur validation PDF : {e}")
            return False
    
    def _get_cached_pdf(self, date: datetime) -> Optional[Path]:
        """
        Vérifie si PDF existe en cache
        
        Args:
            date: Date du programme
            
        Returns:
            Path du cache ou None
        """
        filename = f"lonab_{date.strftime('%Y%m%d')}.pdf"
        cached_path = self.cache_dir / filename
        
        if cached_path.exists() and self._validate_pdf(cached_path):
            return cached_path
        
        return None
    
    def clear_cache(self, older_than_days: int = 7):
        """
        Nettoie cache PDF anciens
        
        Args:
            older_than_days: Supprimer fichiers > N jours
        """
        date_limite = datetime.now() - timedelta(days=older_than_days)
        
        deleted = 0
        for pdf_file in self.cache_dir.glob("lonab_*.pdf"):
            # Extraire date du nom fichier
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
