"""
Hyperion V7 - Extracteur IA Gemini
Extraction structurée données course depuis PDF via Gemini Vision
"""

from pathlib import Path
from typing import Dict, Any, Optional, List
import json
import time

import google.generativeai as genai
from google.generativeai.types import HarmCategory, HarmBlockThreshold

from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning, log_processing


class GeminiExtractor:
    """Extracteur de données hippiques via Gemini Vision"""
    
    def __init__(self):
        """Initialise le client Gemini"""
        
        # Configurer API
        api_key = config.get_env('GEMINI_API_KEY')
        if not api_key:
            raise ValueError("GEMINI_API_KEY manquante dans .env")
        
        genai.configure(api_key=api_key)
        
        # Modèle Vision
        self.model_name = config.get('gemini.model_vision', 'gemini-2.0-flash-exp')
        
        # Configuration génération
        self.generation_config = {
            'temperature': config.get('gemini.extraction.temperature', 0.1),
            'max_output_tokens': config.get('gemini.extraction.max_output_tokens', 8000),
            'response_mime_type': config.get('gemini.extraction.response_mime_type', 'application/json')
        }
        
        # Safety settings (permissifs pour contenu neutre)
        self.safety_settings = {
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
        }
        
        # Rate limiting
        self.requests_per_minute = config.get('gemini.rate_limit.requests_per_minute', 15)
        self.retry_after = config.get('gemini.rate_limit.retry_after_seconds', 5)
        self.last_request_time = 0
        
        logger.info(f"✅ Gemini Extractor initialisé : {self.model_name}")
    
    def extract_course_data(self, pdf_path: Path) -> Optional[Dict[str, Any]]:
        """
        Extrait données course depuis PDF
        
        Args:
            pdf_path: Chemin du PDF programme
            
        Returns:
            Dict données structurées ou None si échec
        """
        
        log_processing(f"Extraction données via Gemini : {pdf_path.name}")
        
        try:
            # Rate limiting
            self._rate_limit()
            
            # Upload PDF
            log_processing("Upload PDF vers Gemini...")
            uploaded_file = genai.upload_file(pdf_path)
            
            # Attendre traitement
            while uploaded_file.state.name == "PROCESSING":
                time.sleep(1)
                uploaded_file = genai.get_file(uploaded_file.name)
            
            if uploaded_file.state.name == "FAILED":
                log_error("❌ Échec traitement PDF par Gemini")
                return None
            
            log_success("✅ PDF uploadé et traité")
            
            # Créer modèle
            model = genai.GenerativeModel(
                model_name=self.model_name,
                generation_config=self.generation_config,
                safety_settings=self.safety_settings
            )
            
            # Générer prompt
            prompt = self._build_extraction_prompt()
            
            # Appel API
            log_processing("Extraction par IA en cours...")
            response = model.generate_content([uploaded_file, prompt])
            
            # Parser réponse JSON
            data = self._parse_response(response)
            
            # Valider données
            if self._validate_extracted_data(data):
                log_success("✅ Données extraites et validées")
                
                # Nettoyer fichier uploadé
                genai.delete_file(uploaded_file.name)
                
                return data
            else:
                log_error("❌ Données extraites invalides")
                return None
            
        except Exception as e:
            log_error(f"❌ Erreur extraction Gemini : {e}")
            return None
    
    def _build_extraction_prompt(self) -> str:
        """
        Construit le prompt d'extraction JSON
        
        Returns:
            Prompt structuré
        """
        
        prompt = """
Tu es un expert en extraction de données hippiques depuis des programmes PMU/LONAB.

Analyse ce document PDF et extrait TOUTES les informations de la course principale du jour.

**INSTRUCTIONS CRITIQUES :**

1. Retourne UNIQUEMENT un objet JSON valide, sans texte avant ou après
2. Si une information n'est pas trouvée, mets `null` (pas de chaîne vide)
3. Les cotes doivent être converties en décimales (ex: "5/1" → 6.0, "3/2" → 2.5)
4. La forme est une chaîne (ex: "1p2p3p4a5p") où p=place, a=arrêté, D=disqualifié, T=tombé
5. Les gains sont en FCFA (Francs CFA)
6. Extrais TOUS les partants, même si plus de 20

**STRUCTURE JSON ATTENDUE :**

{
  "course": {
    "nom": "Nom complet de la course",
    "hippodrome": "Nom hippodrome",
    "date": "YYYY-MM-DD",
    "heure": "HH:MM",
    "distance": 2700,
    "terrain": "BON|SOUPLE|LOURD|PSF|etc",
    "discipline": "TROT|GALOP|ATTELE|MONTE",
    "nb_partants": 18
  },
  "partants": [
    {
      "numero": 1,
      "nom": "NOM_CHEVAL",
      "age": 7,
      "sexe": "M|F|H",
      "poids": 58.5,
      "corde": 1,
      "forme": "1p2p3p4a5p",
      "gains_totaux": 125000,
      "jockey": "NOM Prénom",
      "entraineur": "NOM Prénom",
      "proprietaire": "Nom propriétaire",
      "cote": 3.5
    }
  ]
}

**RÈGLES CONVERSION COTES :**
- "2/1" → 3.0 (cote + 1)
- "5/2" → 3.5
- "3/1" → 4.0
- "10/1" → 11.0
- "Evens" ou "1/1" → 2.0

**RÈGLES FORME :**
- Extrais les 5 dernières performances
- Garde les lettres exactes : p (place), a (arrêté), D (disqualifié), T (tombé)
- Exemple : "1p2p3p4a5p" signifie 1er, 2ème, 3ème, 4ème arrêté, 5ème

**IMPORTANT :**
- Vérifie que nb_partants correspond au nombre d'éléments dans le tableau partants
- Tous les numéros doivent être uniques et séquentiels
- Si un champ n'existe pas dans le PDF, mets `null`

Extrait maintenant les données et retourne UNIQUEMENT le JSON.
"""
        
        return prompt
    
    def _parse_response(self, response) -> Optional[Dict[str, Any]]:
        """
        Parse la réponse Gemini en JSON
        
        Args:
            response: Réponse Gemini
            
        Returns:
            Dict données ou None si échec parsing
        """
        try:
            # Extraire texte
            text = response.text.strip()
            
            # Nettoyer markdown si présent
            if text.startswith('```json'):
                text = text[7:]  # Retirer ```json
            if text.startswith('```'):
                text = text[3:]  # Retirer ```
            if text.endswith('```'):
                text = text[:-3]
            
            text = text.strip()
            
            # Parser JSON
            data = json.loads(text)
            
            return data
            
        except json.JSONDecodeError as e:
            log_error(f"❌ Erreur parsing JSON : {e}")
            logger.debug(f"Réponse brute : {response.text[:500]}")
            return None
        except Exception as e:
            log_error(f"❌ Erreur inattendue parsing : {e}")
            return None
    
    def _validate_extracted_data(self, data: Optional[Dict[str, Any]]) -> bool:
        """
        Valide les données extraites
        
        Args:
            data: Données à valider
            
        Returns:
            True si valide, False sinon
        """
        if not data:
            return False
        
        try:
            # Vérifier structure racine
            if 'course' not in data or 'partants' not in data:
                log_error("❌ Structure racine invalide (course/partants manquants)")
                return False
            
            course = data['course']
            partants = data['partants']
            
            # Vérifier champs course obligatoires
            required_course_fields = ['nom', 'hippodrome', 'date', 'nb_partants']
            for field in required_course_fields:
                if field not in course or course[field] is None:
                    log_error(f"❌ Champ course manquant : {field}")
                    return False
            
            # Vérifier nb_partants cohérent
            if len(partants) != course['nb_partants']:
                log_warning(
                    f"⚠️ Incohérence nb_partants : {course['nb_partants']} annoncés, "
                    f"{len(partants)} extraits"
                )
                # Corriger nb_partants
                course['nb_partants'] = len(partants)
            
            # Vérifier au moins 5 partants
            if len(partants) < 5:
                log_error(f"❌ Trop peu de partants extraits : {len(partants)}")
                return False
            
            # Vérifier champs partants
            required_partant_fields = ['numero', 'nom']
            for i, partant in enumerate(partants):
                for field in required_partant_fields:
                    if field not in partant or partant[field] is None:
                        log_error(f"❌ Champ partant #{i+1} manquant : {field}")
                        return False
                
                # Vérifier numéro unique
                numeros = [p['numero'] for p in partants]
                if len(numeros) != len(set(numeros)):
                    log_error("❌ Numéros partants non uniques")
                    return False
            
            # Validation réussie
            return True
            
        except Exception as e:
            log_error(f"❌ Erreur validation : {e}")
            return False
    
    def _rate_limit(self):
        """Applique rate limiting"""
        now = time.time()
        elapsed = now - self.last_request_time
        
        min_interval = 60.0 / self.requests_per_minute
        
        if elapsed < min_interval:
            sleep_time = min_interval - elapsed
            logger.debug(f"⏱️ Rate limit : attente {sleep_time:.1f}s")
            time.sleep(sleep_time)
        
        self.last_request_time = time.time()
    
    def normalize_cote(self, cote_str: str) -> Optional[float]:
        """
        Normalise une cote en décimale
        
        Args:
            cote_str: Cote sous forme texte ("5/1", "3/2", "Evens", etc.)
            
        Returns:
            Cote décimale ou None si impossible
            
        Examples:
            >>> normalize_cote("5/1")
            6.0
            >>> normalize_cote("3/2")
            2.5
            >>> normalize_cote("Evens")
            2.0
        """
        try:
            cote_str = str(cote_str).strip().lower()
            
            # Déjà décimale
            if '/' not in cote_str:
                # Cas spéciaux
                if cote_str in ['evens', 'even', '1/1']:
                    return 2.0
                
                # Nombre décimal
                try:
                    return float(cote_str)
                except ValueError:
                    return None
            
            # Format fraction "5/1"
            parts = cote_str.split('/')
            if len(parts) != 2:
                return None
            
            numerateur = float(parts[0])
            denominateur = float(parts[1])
            
            if denominateur == 0:
                return None
            
            # Cote décimale = (numérateur / dénominateur) + 1
            cote_decimale = (numerateur / denominateur) + 1.0
            
            return round(cote_decimale, 2)
            
        except Exception:
            return None
    
    def extract_with_fallback(
        self,
        pdf_path: Path,
        max_retries: int = 2
    ) -> Optional[Dict[str, Any]]:
        """
        Extrait données avec retry automatique
        
        Args:
            pdf_path: Chemin PDF
            max_retries: Nombre tentatives max
            
        Returns:
            Données extraites ou None
        """
        
        for attempt in range(1, max_retries + 1):
            logger.info(f"🔄 Tentative extraction {attempt}/{max_retries}")
            
            data = self.extract_course_data(pdf_path)
            
            if data:
                return data
            
            if attempt < max_retries:
                log_warning(f"⚠️ Échec tentative {attempt}, nouvelle tentative dans {self.retry_after}s")
                time.sleep(self.retry_after)
        
        log_error(f"❌ Échec extraction après {max_retries} tentatives")
        return None
