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

        # Priorité à la variable d'environnement GEMINI_MODEL pour pouvoir basculer sans push
        self.model_name = os.environ.get('GEMINI_MODEL') or config.get('gemini.model_vision', 'gemini-2.5-flash')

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
            # remonter l'erreur (le logger principal gère la retry)
            log_error(f"❌ Erreur extraction Gemini : {err_str}")
            raise

    def _rate_limit(self):
        """Simple throttle par requests_per_minute"""
        now = time.time()
        min_interval = 60.0 / float(self.requests_per_minute or 1)
        delta = now - self.last_request_time
        if delta < min_interval:
            to_sleep = min_interval - delta
            time.sleep(to_sleep)
        self.last_request_time = time.time()

    # Les autres méthodes (_build_extraction_prompt, _parse_response, _validate_extracted_data) restent inchangées
