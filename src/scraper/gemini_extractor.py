"""
Hyperion V7 - Extracteur IA Gemini
Extraction structurée données course depuis PDF via Gemini Vision
"""

from pathlib import Path
from typing import Dict, Any, Optional
import json
import re
import time

from google import genai
from google.genai import types

from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning, log_processing


class GeminiExtractor:
    """Extracteur de données hippiques via Gemini Vision"""

    def __init__(self):
        """Initialise le client Gemini"""

        api_key = config.get_env('GEMINI_API_KEY')
        if not api_key:
            raise ValueError("GEMINI_API_KEY manquante dans .env")

        self.client = genai.Client(api_key=api_key)
        self.model_name = config.get('gemini.model_vision', 'gemini-2.5-flash')

        # max_output_tokens augmenté à 16000 pour supporter 20+ partants
        self.generation_config = types.GenerateContentConfig(
            temperature=config.get('gemini.extraction.temperature', 0.1),
            max_output_tokens=16000,
            safety_settings=[
                types.SafetySetting(category='HARM_CATEGORY_HATE_SPEECH', threshold='BLOCK_NONE'),
                types.SafetySetting(category='HARM_CATEGORY_HARASSMENT', threshold='BLOCK_NONE'),
                types.SafetySetting(category='HARM_CATEGORY_SEXUALLY_EXPLICIT', threshold='BLOCK_NONE'),
                types.SafetySetting(category='HARM_CATEGORY_DANGEROUS_CONTENT', threshold='BLOCK_NONE'),
            ]
        )

        self.requests_per_minute = config.get('gemini.rate_limit.requests_per_minute', 10)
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

        uploaded_file = None

        try:
            self._rate_limit()

            log_processing("Upload PDF vers Gemini...")
            with open(pdf_path, "rb") as f:
                uploaded_file = self.client.files.upload(
                    file=f,
                    config=types.UploadFileConfig(mime_type="application/pdf")
                )

            while uploaded_file.state.name == "PROCESSING":
                time.sleep(1)
                uploaded_file = self.client.files.get(name=uploaded_file.name)

            if uploaded_file.state.name == "FAILED":
                log_error("❌ Échec traitement PDF par Gemini")
                return None

            log_success("✅ PDF uploadé et traité")

            prompt = self._build_extraction_prompt()

            log_processing("Extraction par IA en cours...")
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=[uploaded_file, prompt],
                config=self.generation_config
            )

            data = self._parse_response(response)

            if self._validate_extracted_data(data):
                log_success("✅ Données extraites et validées")
                return data
            else:
                log_error("❌ Données extraites invalides")
                return None

        except Exception as e:
            err_str = str(e)
            # Re-lever les erreurs 429 pour que extract_with_fallback
            # puisse extraire le délai et attendre correctement
            if '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str:
                raise
            log_error(f"❌ Erreur extraction Gemini : {e}")
            return None

        finally:
            if uploaded_file:
                try:
                    self.client.files.delete(name=uploaded_file.name)
                except Exception:
                    pass

    def _build_extraction_prompt(self) -> str:
        prompt = """
Tu es un expert en extraction de données hippiques depuis des programmes PMU/LONAB.

Analyse ce document PDF et extrait TOUTES les informations de la course principale du jour.

**INSTRUCTIONS CRITIQUES :**

1. Retourne UNIQUEMENT un objet JSON valide, sans texte avant ou après
2. Pas de commentaires dans le JSON (pas de // ni de /* */)
3. Pas de virgules trailing après le dernier élément d'un objet ou tableau
4. Si une information n'est pas trouvée, mets `null` (pas de chaîne vide)
5. Les cotes doivent être converties en décimales (ex: "5/1" → 6.0, "3/2" → 2.5)
6. La forme est une chaîne (ex: "1p2p3p4a5p") où p=place, a=arrêté, D=disqualifié, T=tombé
7. Les gains sont en FCFA (Francs CFA)
8. Extrais TOUS les partants, même si plus de 20
9. Ne tronque JAMAIS le JSON — le tableau partants doit être complet jusqu'au dernier partant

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
- JSON STRICTEMENT VALIDE : pas de commentaires, pas de virgules en trop
- JSON COMPLET : ne t'arrête pas avant le dernier partant et la fermeture des accolades

Extrait maintenant les données et retourne UNIQUEMENT le JSON.
"""
        return prompt

    def _parse_response(self, response) -> Optional[Dict[str, Any]]:
        """
        Parse la réponse Gemini en JSON avec nettoyage renforcé (6 tentatives)
        + logging diagnostic + réparation JSON tronqué
        """
        try:
            text = response.text.strip()

            logger.info(f"🔍 Réponse brute Gemini ({len(text)} chars total)")

            # Nettoyer blocs markdown
            if text.startswith('```json'):
                text = text[7:]
            if text.startswith('```'):
                text = text[3:]
            if text.endswith('```'):
                text = text[:-3]
            text = text.strip()

            # Tentative 1 : JSON direct
            try:
                return json.loads(text)
            except json.JSONDecodeError as e:
                logger.info(f"🔍 Tentative 1 échouée : {e}")

            # Tentative 2 : Supprimer commentaires // et /* */
            text_clean = re.sub(r'//[^\n]*', '', text)
            text_clean = re.sub(r'/\*.*?\*/', '', text_clean, flags=re.DOTALL)
            try:
                return json.loads(text_clean)
            except json.JSONDecodeError as e:
                logger.info(f"🔍 Tentative 2 échouée : {e}")

            # Tentative 3 : Supprimer virgules trailing avant } ou ]
            text_clean = re.sub(r',\s*([}\]])', r'\1', text_clean)
            try:
                return json.loads(text_clean)
            except json.JSONDecodeError as e:
                logger.info(f"🔍 Tentative 3 échouée : {e}")

            # Tentative 4 : Réparer JSON tronqué
            repaired = self._repair_truncated_json(text_clean)
            if repaired:
                try:
                    return json.loads(repaired)
                except json.JSONDecodeError as e:
                    logger.info(f"🔍 Tentative 4 (réparation) échouée : {e}")

            # Tentative 5 : Extraire premier bloc JSON valide {...}
            match = re.search(r'\{.*\}', text_clean, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group())
                except json.JSONDecodeError as e:
                    logger.info(f"🔍 Tentative 5 échouée : {e}")

            # Tentative 6 : json5 comme filet de sécurité
            try:
                import json5
                return json5.loads(text)
            except (ImportError, Exception) as e:
                logger.info(f"🔍 Tentative 6 échouée : {e}")

            log_error("❌ Erreur parsing JSON : toutes les tentatives ont échoué")
            logger.info(f"🔍 Début réponse : {text[:300]}")
            logger.info(f"🔍 Fin réponse : {text[-300:]}")
            return None

        except Exception as e:
            log_error(f"❌ Erreur inattendue parsing : {e}")
            return None

    def _repair_truncated_json(self, text: str) -> Optional[str]:
        """
        Tente de réparer un JSON tronqué en fermant les structures ouvertes.
        """
        try:
            candidates = []

            for i in range(len(text) - 1, 0, -1):
                if text[i] == '}':
                    candidate = text[:i+1]
                    open_braces   = candidate.count('{') - candidate.count('}')
                    open_brackets = candidate.count('[') - candidate.count(']')

                    if open_braces == 1 and open_brackets == 1:
                        repaired = candidate + '\n  ]\n}'
                        repaired = re.sub(r',\s*(\])', r'\1', repaired)
                        candidates.append(repaired)
                        break
                    elif open_braces == 0 and open_brackets == 0:
                        candidates.append(candidate)
                        break

            if candidates:
                return candidates[0]

            return None

        except Exception as e:
            logger.debug(f"Réparation JSON échouée : {e}")
            return None

    def _validate_extracted_data(self, data: Optional[Dict[str, Any]]) -> bool:
        """
        Valide les données extraites
        """
        if not data:
            return False

        try:
            if 'course' not in data or 'partants' not in data:
                log_error("❌ Structure racine invalide (course/partants manquants)")
                return False

            course   = data['course']
            partants = data['partants']

            required_course_fields = ['nom', 'hippodrome', 'date', 'nb_partants']
            for field in required_course_fields:
                if field not in course or course[field] is None:
                    log_error(f"❌ Champ course manquant : {field}")
                    return False

            if len(partants) != course['nb_partants']:
                log_warning(
                    f"⚠️ Incohérence nb_partants : {course['nb_partants']} annoncés, "
                    f"{len(partants)} extraits"
                )
                course['nb_partants'] = len(partants)

            if len(partants) < 5:
                log_error(f"❌ Trop peu de partants extraits : {len(partants)}")
                return False

            required_partant_fields = ['numero', 'nom']
            for i, partant in enumerate(partants):
                for field in required_partant_fields:
                    if field not in partant or partant[field] is None:
                        log_error(f"❌ Champ partant #{i+1} manquant : {field}")
                        return False

                numeros = [p['numero'] for p in partants]
                if len(numeros) != len(set(numeros)):
                    log_error("❌ Numéros partants non uniques")
                    return False

            return True

        except Exception as e:
            log_error(f"❌ Erreur validation : {e}")
            return False

    def _rate_limit(self):
        """Applique rate limiting"""
        now     = time.time()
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
        """
        try:
            cote_str = str(cote_str).strip().lower()

            if '/' not in cote_str:
                if cote_str in ['evens', 'even', '1/1']:
                    return 2.0
                try:
                    return float(cote_str)
                except ValueError:
                    return None

            parts = cote_str.split('/')
            if len(parts) != 2:
                return None

            numerateur   = float(parts[0])
            denominateur = float(parts[1])

            if denominateur == 0:
                return None

            return round((numerateur / denominateur) + 1.0, 2)

        except Exception:
            return None

    def extract_with_fallback(
        self,
        pdf_path: Path,
        max_retries: int = 2
    ) -> Optional[Dict[str, Any]]:
        """
        Extrait données avec retry automatique.
        Respecte le délai suggéré par Gemini en cas de 429.
        """
        for attempt in range(1, max_retries + 1):
            logger.info(f"🔄 Tentative extraction {attempt}/{max_retries}")

            try:
                data = self.extract_course_data(pdf_path)
                if data:
                    return data

                if attempt < max_retries:
                    log_warning(f"⚠️ Échec tentative {attempt}, nouvelle tentative dans {self.retry_after}s")
                    time.sleep(self.retry_after)

            except Exception as e:
                err_str = str(e)
                is_quota = '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str

                if is_quota:
                    # Extraire le délai suggéré par Google (ex: "retry in 42s")
                    delay_match = re.search(r'retry[^\d]*(\d+)', err_str, re.IGNORECASE)
                    wait_sec    = int(delay_match.group(1)) + 2 if delay_match else 45

                    log_error(f"❌ Erreur extraction Gemini : {e}")

                    if attempt < max_retries:
                        log_warning(f"⚠️ Échec tentative {attempt}, nouvelle tentative dans {wait_sec}s...")
                        time.sleep(wait_sec)
                    else:
                        log_error(f"❌ Quota épuisé — réessayer demain")
                else:
                    log_error(f"❌ Erreur extraction Gemini : {e}")
                    if attempt < max_retries:
                        log_warning(f"⚠️ Échec tentative {attempt}, nouvelle tentative dans {self.retry_after}s")
                        time.sleep(self.retry_after)

        log_error(f"❌ Échec extraction après {max_retries} tentatives")
        return None
