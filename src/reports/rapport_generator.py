"""
Hyperion V7 - Générateur de Rapport Gemini
Analyse narrative des pronostics via Gemini AI
"""

import os
import json
import time
from typing import Dict, Any, List, Optional

import httpx

from ..utils.config import config
from ..utils.logger import logger, log_success, log_warning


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

    GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self):
        self.api_key = (
            config.get('gemini.api_key')
            or os.environ.get('GEMINI_API_KEY')
        )
        self.model = config.get('gemini.model', 'gemini-1.5-flash')
        self.max_tokens = config.get('gemini.max_tokens', 512)
        self.temperature = config.get('gemini.temperature', 0.4)
        self.enabled = bool(self.api_key)

        if not self.enabled:
            log_warning("⚠️ GEMINI_API_KEY manquant — rapports désactivés")
        else:
            logger.info(f"✅ RapportGenerator initialisé (modèle: {self.model})")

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

        for attempt in range(3):
            try:
                result = self._call_gemini(prompt)
                if result:
                    log_success(f"✅ Rapport Gemini généré ({len(result)} chars)")
                    return result
            except Exception as e:
                log_warning(f"Gemini tentative {attempt+1}/3 échouée : {e}")
                if attempt < 2:
                    time.sleep(2 ** attempt)

        log_warning("⚠️ Gemini indisponible — rapport fallback")
        return self._fallback_report(course, pronostic)

    def _call_gemini(self, prompt: str) -> Optional[str]:
        """Appel API Gemini"""
        url = self.GEMINI_API_URL.format(model=self.model)
        params = {"key": self.api_key}

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_tokens,
                "topP": 0.8
            }
        }

        with httpx.Client(timeout=30) as client:
            resp = client.post(url, params=params, json=payload)

        if resp.status_code != 200:
            raise Exception(f"HTTP {resp.status_code}: {resp.text[:200]}")

        data = resp.json()

        # Extraire texte réponse
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return text.strip()
        except (KeyError, IndexError) as e:
            raise Exception(f"Parse réponse Gemini: {e} — {json.dumps(data)[:200]}")

    # ─────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────

    def _build_prompt(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> str:
        """Construit le prompt Gemini"""
        top5 = pronostic.get('top5', [])
        elimines = pronostic.get('elimines', [])
        confiance = pronostic.get('confiance', 0)

        top5_lines = []
        for i, ch in enumerate(top5[:5], 1):
            nom = ch.get('nom', f"#{ch.get('numero', '?')}")
            score = ch.get('score_global', 0)
            cote = ch.get('cote', '?')
            forme = ch.get('forme', 'N/A')
            top5_lines.append(
                f"{i}. {nom} — score {score:.2f}/10, cote {cote}, forme [{forme}]"
            )

        elimines_lines = []
        for e in elimines[:4]:
            cheval = e.get('cheval', {})
            nom = cheval.get('nom', '?')
            motifs = ", ".join(e.get('motifs', []))
            elimines_lines.append(f"- {nom} : {motifs[:100]}")

        return PROMPT_TEMPLATE.format(
            hippodrome=course.get('hippodrome', 'Inconnu'),
            distance=course.get('distance', 0),
            nb_partants=course.get('nb_partants', 0),
            terrain=course.get('terrain', 'gazon'),
            top5_details="\n".join(top5_lines) or "Non disponible",
            elimines_details="\n".join(elimines_lines) or "Aucun",
            confiance=f"{confiance:.0f}"
        )

    def _fallback_report(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> str:
        """Rapport minimal sans Gemini"""
        top5 = pronostic.get('top5', [])
        confiance = pronostic.get('confiance', 0)

        favori = top5[0].get('nom', '?') if top5 else '?'
        second = top5[1].get('nom', '?') if len(top5) > 1 else '?'

        return (
            f"[Rapport automatique — Gemini indisponible]\n"
            f"Favori Hyperion : {favori}. "
            f"Outsider à surveiller : {second}. "
            f"Confiance globale : {confiance:.0f}%. "
            f"Mise conseillée : simple gagnant sur {favori}."
        )

    # ─────────────────────────────────────────
    # RAPPORT JOURNALIER
    # ─────────────────────────────────────────

    def generate_daily_summary(
        self,
        all_results: List[Dict[str, Any]],
        date_str: str
    ) -> str:
        """
        Résumé narratif de toute la journée

        Args:
            all_results: Liste des pronostics de la journée
            date_str: Date format JJ/MM/YYYY

        Returns:
            Texte résumé journalier
        """
        nb = len(all_results)
        if nb == 0:
            return f"Aucune course analysée le {date_str}."

        # Confiance moyenne
        confidences = [r.get('confiance', 0) for r in all_results]
        conf_moy = sum(confidences) / len(confidences) if confidences else 0

        # Meilleures courses
        best = sorted(all_results, key=lambda x: x.get('confiance', 0), reverse=True)[:3]
        best_lines = []
        for r in best:
            course = r.get('course', {})
            hipp = course.get('hippodrome', '?')
            top1 = r.get('top5', [{}])[0].get('nom', '?')
            conf = r.get('confiance', 0)
            best_lines.append(f"• {hipp} → {top1} ({conf:.0f}%)")

        summary = (
            f"📊 RÉSUMÉ HYPERION V7 — {date_str}\n"
            f"{'═'*30}\n"
            f"Courses analysées : {nb}\n"
            f"Confiance moyenne : {conf_moy:.0f}%\n\n"
            f"🏆 Meilleures opportunités :\n"
            + "\n".join(best_lines)
        )
        return summary
