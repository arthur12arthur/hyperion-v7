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
            primary = os.environ.get('GEMINI_MODEL') or config.get('gemini.model_text', 'models/gemini-3.5-flash-lite')
            defaults = [
                'models/gemini-3.5-flash-lite',
                'models/gemini-2.5-flash-lite',
                'models/gemini-2.5-flash',
                'models/gemini-2.0-flash',
            ]
            seen = []
            for m in [primary] + defaults:
                if m and m not in seen:
                    seen.append(m)
            self.model_candidates = seen

        self.model = self.model_candidates[0] if self.model_candidates else None
        self.max_tokens = config.get('gemini.report.max_output_tokens', config.get('gemini.max_tokens', 4000))
        self.temperature = config.get('gemini.report.temperature', config.get('gemini.temperature', 0.7))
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

    # ─────────────────────────────────────────
    # UTILITAIRES INTERNES
    # ─────────────────────────────────────────

    def _build_prompt(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> str:
        """Construit le prompt d'analyse narrative pour Gemini."""
        top5 = pronostic.get('top5', [])
        elimines = pronostic.get('elimines', [])
        confiance = pronostic.get('confiance', 50.0)

        top5_lines = []
        for i, ch in enumerate(top5[:5], start=1):
            numero = ch.get('numero', '?')
            nom = ch.get('nom', f'Cheval {numero}')
            meta_score = ch.get('meta_score', 0)
            score_global = ch.get('score_global')
            cote = ch.get('cote')
            forme = ch.get('forme') or 'N/A'
            robuste = " [ROBUSTE]" if ch.get('robuste') else ""

            details = f"{i}. N°{numero} {nom}{robuste} | Méta-score: {meta_score}"
            if score_global is not None:
                details += f" | Score: {score_global}/10"
            if cote is not None:
                details += f" | Cote: {cote}"
            details += f" | Forme: {forme}"
            top5_lines.append(details)

        elimines_lines = []
        for item in elimines[:5]:
            if isinstance(item, dict) and 'cheval' in item:
                ch = item['cheval']
                motifs = ', '.join(item.get('motifs', []))
                elimines_lines.append(f"- N°{ch.get('numero', '?')} {ch.get('nom', '?')} ({motifs})")
            elif isinstance(item, dict):
                elimines_lines.append(f"- N°{item.get('numero', '?')} {item.get('nom', '?')}")

        return PROMPT_TEMPLATE.format(
            hippodrome=course.get('hippodrome', 'Inconnu'),
            distance=course.get('distance') or '?',
            nb_partants=course.get('nb_partants') or len(course.get('chevaux', [])),
            terrain=course.get('terrain') or 'Standard',
            top5_details="\n".join(top5_lines) if top5_lines else "Aucun cheval classé",
            elimines_details="\n".join(elimines_lines) if elimines_lines else "Aucun éliminé",
            confiance=confiance,
        )

    def _call_gemini(self, prompt: str, model: str) -> Optional[str]:
        """Appelle Gemini pour générer le texte du rapport."""
        if not self.client:
            return None

        response = self.client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=self.temperature,
                max_output_tokens=self.max_tokens,
            )
        )

        text = getattr(response, 'text', None)
        if text and text.strip():
            return text.strip()

        candidates = getattr(response, 'candidates', None) or []
        parts_text = []
        for candidate in candidates:
            content = getattr(candidate, 'content', None)
            if not content:
                continue
            for part in (getattr(content, 'parts', None) or []):
                p_text = getattr(part, 'text', None)
                if p_text and p_text.strip():
                    parts_text.append(p_text.strip())

        return "\n".join(parts_text) if parts_text else None

    def _fallback_report(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> str:
        """Génère un rapport synthétique local si Gemini est indisponible."""
        top5 = pronostic.get('top5', [])
        confiance = pronostic.get('confiance', 50.0)
        hippodrome = course.get('hippodrome', 'LONAB')
        distance = course.get('distance') or '?'

        if not top5:
            return f"Analyse locale ({hippodrome}, {distance}m) : aucun pronostic exploitable disponible."

        favori = top5[0]
        fav_str = f"N°{favori.get('numero', '?')} {favori.get('nom', '?')}"
        autres = [f"N°{ch.get('numero', '?')} {ch.get('nom', '?')}" for ch in top5[1:5]]
        autres_str = ", ".join(autres) if autres else "aucun challenger identifié"

        conseil = "jeu simple gagnant/placé" if confiance >= 65 else "couplé ou trio élargi par prudence"
        return (
            f"Sur l'hippodrome de {hippodrome} ({distance}m), le modèle Hyperion V7 place "
            f"{fav_str} en tête de sélection (méta-score {favori.get('meta_score', 0):.2f}). "
            f"Les principaux opposants retenus dans le top 5 sont {autres_str}. "
            f"Avec un indice de confiance estimé à {confiance:.1f}%, l'approche privilégiée "
            f"reste un {conseil}."
        )
