"""Analyse narrative des pronostics via Gemini AI"""

import os
import re
import json
import time
from typing import Dict, Any, List, Optional

from google import genai
from google.genai import types

from ..utils.config import config
from ..utils.logger import logger, log_success, log_warning, log_error


PROMPT_TEMPLATE = """Tu es un expert en analyse hippique PMU. Voici les données d'une course :

COURSE :
- Hippodrome : {hippodrome}
- Distance : {distance}m
- Nb partants : {nb_partants}
- Terrain : {terrain}

TOP 5 HYPERION (classement algorithme multicritère) :
{top5_details}

CHEVAUX ÉLIMINÉS PAR LE FILTRE :
{elimines_details}

SCORE DE CONFIANCE : {confiance}%

Sur la base de ces données, fournis une analyse concise (8-12 lignes max) :
1. Présente le favori et pourquoi il mérite sa place
2. Mentionne 1-2 outsiders intéressants du top 5
3. Indique si le score de confiance est justifié
4. Donne un conseil de mise (simple gagnant / couplé / trio ?)

Réponds en français, de façon directe et professionnelle. Pas de bullet points, du texte fluide.
"""


class RapportGenerator:
    """Génère des rapports narratifs via Gemini"""

    def __init__(self):
        api_key = (
            config.get('gemini.api_key')
            or os.environ.get('GEMINI_API_KEY')
        )
        # Construire la liste de modèles candidats (priority: GEMINI_MODEL_LIST > GEMINI_MODEL > config > defaults)
        env_list = os.environ.get('GEMINI_MODEL_LIST')
        if env_list:
            self.model_candidates = [m.strip() for m in env_list.split(',') if m.strip()]
        else:
            primary = os.environ.get('GEMINI_MODEL') or config.get('gemini.model_text', 'models/gemini-3.0')
            defaults = ['models/gemini-3.5-flash-lite', 'models/gemini-2.5-flash-lite']
            seen = []
            for m in [primary] + defaults:
                if m and m not in seen:
                    seen.append(m)
            self.model_candidates = seen

        self.model = self.model_candidates[0] if self.model_candidates else None
        self.max_tokens = config.get('gemini.max_tokens', 1024)
        self.temperature = config.get('gemini.temperature', 0.4)
        self.enabled = bool(api_key)

        if not self.enabled:
            log_warning("⚠️ GEMINI_API_KEY manquant — rapports désactivés")
            self.client = None
        else:
            self.client = genai.Client(api_key=api_key)
            logger.info(f"✅ RapportGenerator initialisé (candidates={self.model_candidates})")

    def _call_gemini_with_fallback(self, prompt: str):
        """Tente d'appeler Gemini en cascade sur les modèles candidats"""
        last_exc = None
        for model in self.model_candidates:
            try:
                logger.info(f"Tentative génération texte avec modèle: {model}")
                # On suppose qu'une méthode _call_gemini existe et accepte (prompt, model)
                return self._call_gemini(prompt, model)
            except Exception as e:
                err_str = str(e)
                if 'not found' in err_str.lower() or 'no longer available' in err_str.lower() or '404' in err_str:
                    log_warning(f"Modèle {model} indisponible, essai avec suivant: {err_str}")
                    last_exc = e
                    continue
                # autres erreurs: log puis continuer
                logger.exception(e)
                last_exc = e
                continue
        raise last_exc or RuntimeError('Aucun modèle Gemini n\'a répondu')

    # ─────────────────────────────────────────
    # GÉNÉRATION
    # ─────────────────────────────────────────

    def generate(
        self,
        course: Dict[str, Any],
        pronostic: Dict[str, Any]
    ) -> Optional[str]:
        """
        Génère un rapport narratif pour une course

        Args:
            course: Dict infos course
            pronostic: Dict résultat analyse (top5, confiance, elimines)

        Returns:
            Texte analyse ou None si échec
        """
        if not self.enabled:
            return self._fallback_report(course, pronostic)

        prompt = self._build_prompt(course, pronostic)

        for attempt in range(1, 4):
            try:
                result = self._call_gemini_with_fallback(prompt)
                if result:
                    log_success(f"✅ Rapport Gemini généré ({len(result)} chars)")
                    return result
            except Exception as e:
                err_str = str(e)
                is_quota       = '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str
                is_unavailable = '503' in err_str or 'UNAVAILABLE' in err_str

                if is_quota:
                    log_warning("Quota atteint, attente avant nouvelle tentative")
                    time.sleep(5)
                    continue
                if is_unavailable:
                    log_warning("Service temporairement indisponible, nouvelle tentative")
                    time.sleep(2)
                    continue

                # Si erreur type modèle non trouvé -> on remonte pour permettre fallback externe
                if 'not found' in err_str.lower() or 'no longer available' in err_str.lower() or '404' in err_str:
                    log_error_msg = f"Modèle Gemini non disponible (tentative {attempt}): {err_str}"
                    logger.error(log_error_msg)
                    break

                logger.exception(e)

        # Si échec complet, fallback local
        return self._fallback_report(course, pronostic)

    # méthodes utilitaires (_build_prompt, _call_gemini, _fallback_report) restent inchangées
