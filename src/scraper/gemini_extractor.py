"""
Hyperion V7 - Extracteur IA Gemini
Extraction structurée données course depuis PDF via Gemini Vision
"""

from pathlib import Path
from typing import Dict, Any, Optional
import json
import re
import time
import os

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

        # Construire la liste de modèles candidats (priority: GEMINI_MODEL_LIST > GEMINI_MODEL > config > defaults)
        env_list = os.environ.get('GEMINI_MODEL_LIST')
        if env_list:
            self.model_candidates = [m.strip() for m in env_list.split(',') if m.strip()]
        else:
            primary = os.environ.get('GEMINI_MODEL') or config.get('gemini.model_vision', 'models/gemini-3.5-flash-lite')
            # liste de secours raisonnable
            defaults = [
                'models/gemini-3.5-flash-lite',
                'models/gemini-2.5-flash-lite',
                'models/gemini-2.5-flash',
                'models/gemini-2.0-flash',
            ]
            # conserver l'ordre et éviter doublons
            seen = []
            for m in [primary] + defaults:
                if m and m not in seen:
                    seen.append(m)
            self.model_candidates = seen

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

        logger.info(f"✅ Gemini Extractor initialisé : candidates={self.model_candidates}")

    def _generate_with_fallback(self, contents):
        """Tente generate_content sur une liste de modèles jusqu'à succès"""
        last_exc = None
        for model in self.model_candidates:
            try:
                logger.info(f"Tentative génération avec modèle: {model}")
                response = self.client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=self.generation_config
                )
                return response, model
            except Exception as e:
                err_str = str(e)
                # si le modèle est explicitement indisponible, passer au suivant
                if 'not found' in err_str.lower() or 'no longer available' in err_str.lower() or '404' in err_str:
                    log_warning(f"Modèle {model} indisponible: {err_str}")
                    last_exc = e
                    continue
                # pour les erreurs transitoires, on peut réessayer le même modèle après un petit délai
                log_error(f"Erreur génération modèle {model}: {err_str}")
                last_exc = e
                continue
        # si tous échouent
        raise last_exc or RuntimeError('Aucune tentative de génération n\'a réussi')

    def extract_with_fallback(self, pdf_path: Path, max_retries: int = 2) -> Optional[Dict[str, Any]]:
        """Wrapper public qui appelle extract_course_data avec retries.

        Retourne les données extraites (dict/list) ou None si échec.
        """
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"Extraction tentative {attempt}/{max_retries} pour {pdf_path.name}")
                data = self.extract_course_data(pdf_path)
                return data
            except Exception as e:
                err_str = str(e)
                log_warning(f"Échec extraction tentative {attempt}: {err_str}")
                if attempt < max_retries:
                    time.sleep(self.retry_after)
                    continue
                else:
                    log_error(f"❌ Échec extraction après {max_retries} tentatives: {err_str}")
                    return None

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
            response, used_model = self._generate_with_fallback([uploaded_file, prompt])

            data = self._parse_response(response)

            if self._validate_extracted_data(data):
                log_success(f"✅ Données extraites et validées (modèle: {used_model})")
                return data
            else:
                log_error("❌ Données extraites invalides")
                return None

        except Exception as e:
            err_str = str(e)
            # remonter l'erreur (le logger principal gère la retry)
            log_error(f"❌ Erreur extraction Gemini : {err_str}")
            raise
        finally:
            if uploaded_file is not None and getattr(uploaded_file, 'name', None):
                try:
                    self.client.files.delete(name=uploaded_file.name)
                except Exception:
                    pass

    def _rate_limit(self):
        """Simple throttle par requests_per_minute"""
        now = time.time()
        min_interval = 60.0 / float(self.requests_per_minute or 1)
        delta = now - self.last_request_time
        if delta < min_interval:
            to_sleep = min_interval - delta
            time.sleep(to_sleep)
        self.last_request_time = time.time()

    # Helpers pour construire le prompt, parser la réponse et valider la structure
    def _build_extraction_prompt(self) -> str:
        """Construit le prompt pour demander une extraction JSON structurée depuis le PDF uploadé.

        Le prompt demande explicitement un output JSON contenant au minimum une clé 'courses' qui est une
        liste d'objets de course. Chaque course doit contenir: 'id'/'nom', 'hippodrome', 'date', 'partants' (liste).
        """
        prompt = (
            "Extrais en JSON structuré toutes les courses hippiques présentes dans le document PDF joint. "
            "Le format de sortie doit être strictement JSON, sans balises markdown (pas de ```json). "
            "Retourne un objet avec la clé 'courses' contenant une liste d'objets course. "
            "Chaque objet course doit inclure : 'id', 'nom', 'hippodrome', 'date' (YYYY-MM-DD si possible), "
            "'heure', 'distance' (entier en mètres), 'terrain', 'discipline', 'nb_partants' (entier), et 'partants' "
            "(liste d'objets avec 'numero' (entier), 'nom', 'age' (entier ou null), 'sexe', "
            "'poids' (nombre en kg ou null), 'corde' (entier ou null), 'forme' (chaîne musique ex: '1p2p3p'), "
            "'gains' (entier en FCFA/euros ou 0), 'jockey', 'entraineur', 'proprietaire', 'cote' (nombre ou null)). "
            "N'inclus aucune explication textuelle hors du JSON."
        )
        return prompt

    def _parse_response(self, response: Any) -> Optional[Any]:
        """Parse la réponse du client genai pour extraire le texte puis en tirer du JSON.

        Utilise response.text (raccourci officiel du SDK google-genai qui concatène
        le texte de toutes les parts du premier candidat) au lieu de fouiller
        candidates[0].content à la main — c'est ce point qui causait le bug
        "Données extraites invalides" (str(Candidate) au lieu du texte réel).
        """
        try:
            text = getattr(response, 'text', None)

            if not text:
                # Fallback manuel si .text est vide (ex: réponse tronquée / finish_reason != STOP)
                if hasattr(response, 'candidates') and response.candidates:
                    c0 = response.candidates[0]
                    finish_reason = getattr(c0, 'finish_reason', None)
                    if finish_reason and str(finish_reason) not in ('STOP', 'FinishReason.STOP'):
                        log_warning(f"_parse_response: finish_reason={finish_reason} (réponse possiblement tronquée/filtrée)")
                    if hasattr(c0, 'content') and c0.content and hasattr(c0.content, 'parts') and c0.content.parts:
                        parts_text = [p.text for p in c0.content.parts if getattr(p, 'text', None)]
                        text = "".join(parts_text)

            if not text:
                logger.debug("_parse_response: aucun texte extrait de la réponse")
                return None

            # Nettoyer les fences markdown éventuelles (```json ... ``` ou ``` ... ```)
            cleaned_text = re.sub(r"```(?:json)?\s*", "", text.strip())
            cleaned_text = re.sub(r"```", "", cleaned_text).strip()

            # Première tentative : la réponse est déjà un JSON valide
            try:
                return json.loads(cleaned_text)
            except Exception:
                pass

            # Extraire le premier objet ou tableau JSON présent
            m = re.search(r"(\{(?:.|\n)*\}|\[(?:.|\n)*\])", cleaned_text)
            if m:
                candidate = m.group(1)
                try:
                    return json.loads(candidate)
                except Exception:
                    # tenter nettoyage (remplacer trailing commas)
                    cleaned = re.sub(r",\s*\}", "}", candidate)
                    cleaned = re.sub(r",\s*\]", "]", cleaned)
                    try:
                        return json.loads(cleaned)
                    except Exception:
                        logger.debug(f"_parse_response: échec parsing JSON après nettoyage, texte brut (500 premiers car.): {cleaned_text[:500]}")
                        return None

            logger.debug(f"_parse_response: pas de JSON détecté, texte brut (500 premiers car.): {cleaned_text[:500]}")
            return None

        except Exception as e:
            logger.exception(e)
            return None

    def _validate_extracted_data(self, data: Any) -> bool:
        """Validation heuristique de la structure extraite.

        Retourne True si la structure semble contenir des courses et des partants/participants.
        """
        def _has_partants(course_obj: Any) -> bool:
            if not isinstance(course_obj, dict):
                return False
            for key in ('partants', 'participants', 'chevaux'):
                val = course_obj.get(key)
                if isinstance(val, list) and len(val) > 0:
                    return True
            if isinstance(course_obj.get('course'), dict):
                return any(
                    isinstance(course_obj.get(k), list) and len(course_obj.get(k)) > 0
                    for k in ('partants', 'participants', 'chevaux')
                )
            return False

        try:
            if data is None:
                return False
            if isinstance(data, list) and data:
                return any(_has_partants(item) for item in data)
            if isinstance(data, dict):
                if 'courses' in data and isinstance(data['courses'], list) and data['courses']:
                    return any(_has_partants(c) for c in data['courses'])
                # parfois le JSON contient directement la course
                if ('hippodrome' in data or 'nom' in data or 'id' in data) and _has_partants(data):
                    return True
            return False
        except Exception:
            return False
