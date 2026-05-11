"""
Hyperion V7 - Générateur de Rapport Gemini
Analyse narrative des pronostics via Gemini AI
"""

import os
import re
import json
import time
from typing import Dict, Any, List, Optional

from google import genai
from google.genai import types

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

    def __init__(self):
        api_key = (
            config.get('gemini.api_key')
            or os.environ.get('GEMINI_API_KEY')
        )
        self.model = 'gemini-2.5-flash'
        self.max_tokens = config.get('gemini.max_tokens', 1024)
        self.temperature = config.get('gemini.temperature', 0.4)
        self.enabled = bool(api_key)

        if not self.enabled:
            log_warning("⚠️ GEMINI_API_KEY manquant — rapports désactivés")
            self.client = None
        else:
            self.client = genai.Client(api_key=api_key)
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

        for attempt in range(1, 4):
            try:
                result = self._call_gemini(prompt, self.model)
                if result:
                    log_success(f"✅ Rapport Gemini généré ({len(result)} chars)")
                    return result
            except Exception as e:
                err_str = str(e)
                is_quota       = '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str
                is_unavailable = '503' in err_str or 'UNAVAILABLE' in err_str

                if is_quota:
                    delay_match = re.search(r'retry[^\d]*(\d+)', err_str, re.IGNORECASE)
                    wait_sec = int(delay_match.group(1)) + 2 if delay_match else 40
                    log_warning(f"⚠️ Gemini tentative {attempt}/3 échouée — attente {wait_sec}s...")
                    if attempt < 3:
                        time.sleep(wait_sec)
                elif is_unavailable:
                    wait_sec = 20 * attempt  # 20s, 40s
                    log_warning(f"⚠️ Gemini tentative {attempt}/3 échouée (surcharge) — attente {wait_sec}s...")
                    if attempt < 3:
                        time.sleep(wait_sec)
                else:
                    log_warning(f"⚠️ Gemini tentative {attempt}/3 échouée : {e}")
                    if attempt < 3:
                        time.sleep(3)

        log_warning("⚠️ Gemini indisponible — rapport fallback")
        return self._fallback_report(course, pronostic)

    def _call_gemini(self, prompt: str, model: str = None) -> Optional[str]:
        """Appel API Gemini via nouveau SDK"""
        model = model or self.model

        generation_config = types.GenerateContentConfig(
            temperature=self.temperature,
            max_output_tokens=1024,  # Forcé — ne pas lire depuis config (trop bas)
            top_p=0.8
        )

        response = self.client.models.generate_content(
            model=model,
            contents=prompt,
            config=generation_config
        )

        text = response.text
        if not text or not text.strip():
            raise Exception("Réponse Gemini vide")

        text = text.strip()
        if len(text) < 150:
            log_warning(f"🔍 Réponse Gemini trop courte : «{text}»")
            raise Exception(f"Réponse Gemini trop courte ({len(text)} chars) — probablement un message d'erreur")

        return text.strip()

    # ─────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────

    def _get_cheval_field(self, ch: Dict, *keys, default='?'):
        """Cherche un champ dans le dict cheval avec plusieurs noms possibles"""
        for key in keys:
            val = ch.get(key)
            if val is not None and val != '':
                return val
        return default

    def _build_prompt(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> str:
        """Construit le prompt Gemini"""
        top5     = pronostic.get('top5', [])
        elimines = pronostic.get('elimines', [])
        confiance = pronostic.get('confiance', 0)

        top5_lines = []
        for i, ch in enumerate(top5[:5], 1):
            # Noms alternatifs possibles selon la structure Hyperion
            nom   = self._get_cheval_field(ch, 'nom', 'name', 'cheval')
            score = self._get_cheval_field(ch, 'meta_score', 'score_global', 'score', 'score_final', 'note', default=0)
            cote  = self._get_cheval_field(ch, 'cote', 'odds', 'rapport')
            forme = self._get_cheval_field(ch, 'forme', 'form', 'dernières_courses', 'recentes')

            try:
                score_fmt = f"{float(score):.2f}/10"
            except (ValueError, TypeError):
                score_fmt = str(score)

            top5_lines.append(
                f"{i}. {nom} — score {score_fmt}, cote {cote}, forme [{forme}]"
            )

        elimines_lines = []
        for e in elimines[:4]:
            # Le cheval peut être directement le dict ou imbriqué
            cheval = e.get('cheval', e)
            nom    = self._get_cheval_field(cheval, 'nom', 'name')
            motifs = e.get('motifs', e.get('raisons', e.get('reasons', [])))
            if isinstance(motifs, list):
                motifs = ", ".join(str(m) for m in motifs)
            elimines_lines.append(f"- {nom} : {str(motifs)[:100]}")

        # Log de diagnostic pour vérifier les données
        logger.debug(f"🔍 Prompt top5 : {top5_lines}")
        logger.info(f"🔍 Données prompt — top5[0] : {top5_lines[0] if top5_lines else 'VIDE'}")

        return PROMPT_TEMPLATE.format(
            hippodrome=course.get('hippodrome', 'Inconnu'),
            distance=course.get('distance', 0),
            nb_partants=course.get('nb_partants', len(top5)),
            terrain=course.get('terrain', 'gazon'),
            top5_details="\n".join(top5_lines) or "Non disponible",
            elimines_details="\n".join(elimines_lines) or "Aucun",
            confiance=f"{confiance:.0f}"
        )

    def _fallback_report(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> str:
        """Rapport minimal sans Gemini"""
        top5      = pronostic.get('top5', [])
        confiance = pronostic.get('confiance', 0)

        favori = self._get_cheval_field(top5[0], 'nom', 'name') if top5 else '?'
        second = self._get_cheval_field(top5[1], 'nom', 'name') if len(top5) > 1 else '?'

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

        confidences = [r.get('confiance', 0) for r in all_results]
        conf_moy    = sum(confidences) / len(confidences) if confidences else 0

        best = sorted(all_results, key=lambda x: x.get('confiance', 0), reverse=True)[:3]
        best_lines = []
        for r in best:
            course = r.get('course', {})
            hipp   = course.get('hippodrome', '?')
            top1_ch = r.get('top5', [{}])[0]
            top1   = self._get_cheval_field(top1_ch, 'nom', 'name')
            conf   = r.get('confiance', 0)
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
