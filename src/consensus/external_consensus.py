"""
Hyperion V7 - Consensus Externe
Scraping pronostics sites experts via Gemini Search
"""

from typing import List, Dict, Any, Optional
import json
import re
import time
import numpy as np
from datetime import datetime

from google import genai
from google.genai import types

from ..utils.config import config
from ..utils.logger import logger, log_success, log_warning, log_error, log_processing


class ExternalConsensusBuilder:
    """Collecteur pronostics externes via Gemini Search"""

    def __init__(self):
        """Initialise le builder"""

        api_key = config.get_env('GEMINI_API_KEY')
        if not api_key:
            raise ValueError("GEMINI_API_KEY manquante")

        # Nouveau client unifié
        self.client = genai.Client(api_key=api_key)

        # Paramètres
        self.model_name = config.get('consensus_external.gemini_search.model', 'gemini-2.5-flash')
        self.timeout    = config.get('consensus_external.gemini_search.timeout_seconds', 45)
        self.max_sources = config.get('consensus_external.gemini_search.max_sources', 7)

        # Sources configurées
        self.sources_config   = config.get('consensus_external.sources', [])
        self.sources_enabled  = [s for s in self.sources_config if s.get('enabled', True)]

        logger.info(f"✅ Consensus externe : {len(self.sources_enabled)} sources configurées")

    def collect_external_pronostics(
        self,
        course_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Collecte pronostics externes via Gemini Search

        Args:
            course_info: Infos course (nom, hippodrome, date)

        Returns:
            Dict {'sources': [...], 'aggregation': {...}}
        """

        nom_course = course_info.get('id_course') or course_info.get('nom', '')
        hippodrome = course_info.get('hippodrome', '')
        date       = course_info.get('date', '')

        log_processing(f"🌐 Recherche pronostics externes : {nom_course}")

        query = self._build_search_query(nom_course, hippodrome, date)

        try:
            pronostics_raw = self._call_gemini_search(query)

            if not pronostics_raw:
                log_warning("⚠️ Aucun pronostic externe trouvé")
                return {'sources': [], 'aggregation': {}}

            sources_parsed = self._parse_search_results(pronostics_raw)
            aggregation    = self._aggregate_external_sources(sources_parsed)

            log_success(f"✅ {len(sources_parsed)} sources externes collectées")

            return {
                'sources':    sources_parsed,
                'aggregation': aggregation,
                'nb_sources': len(sources_parsed)
            }

        except Exception as e:
            log_error(f"❌ Erreur collecte externe : {e}")
            return {'sources': [], 'aggregation': {}}

    def _build_search_query(
        self,
        nom_course: str,
        hippodrome: str,
        date: str
    ) -> str:
        """Construit requête recherche"""

        # Prendre la partie après le dernier tiret (ex: "4+1 DU ... - SUPER HANDICAP" → "SUPER HANDICAP")
        nom_simple = nom_course.split('-')[-1].strip() if '-' in nom_course else nom_course
        # Limiter à 5 mots pour une requête propre
        nom_simple = ' '.join(nom_simple.split()[:5])

        try:
            date_obj = datetime.strptime(date, '%Y-%m-%d')
            date_fr  = date_obj.strftime('%d/%m/%Y')
        except Exception:
            date_fr = date

        return f"pronostic {nom_simple} {hippodrome} {date_fr} turf PMU"

    def _call_gemini_search(self, query: str) -> Optional[str]:
        """
        Appelle Gemini avec outil Google Search (nouveau SDK)

        Args:
            query: Requête recherche

        Returns:
            Réponse texte ou None
        """

        log_processing(f"🔍 Recherche : {query}")

        # Modèles par ordre de priorité (fallback si quota épuisé)
        models_fallback = [
            self.model_name,          # gemini-2.5-flash (principal)
            'gemini-2.0-flash',       # fallback 1
            'gemini-1.5-flash',       # fallback 2
        ]
        # Dédoublonner si model_name est déjà dans la liste
        seen = set()
        models_fallback = [m for m in models_fallback if not (m in seen or seen.add(m))]

        prompt = self._build_extraction_prompt(query)

        for model in models_fallback:
            max_attempts = 2
            for attempt in range(1, max_attempts + 1):
                try:
                    response = self.client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            tools=[types.Tool(google_search=types.GoogleSearch())],
                            temperature=0.1,
                            max_output_tokens=2000,
                        )
                    )

                    # Guard : réponse vide
                    text = response.text if response.text else None
                    if not text or not text.strip():
                        log_warning(f"⚠️ Réponse vide ({model})")
                        return None

                    return text

                except Exception as e:
                    err_str = str(e)
                    is_quota = '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str

                    if is_quota:
                        # Extraire retryDelay depuis le message d'erreur
                        delay_match = re.search(r'retry[^\d]*(\d+)', err_str, re.IGNORECASE)
                        wait_sec    = int(delay_match.group(1)) + 2 if delay_match else 40

                        if attempt < max_attempts:
                            log_warning(f"⚠️ Quota {model} — attente {wait_sec}s avant retry...")
                            time.sleep(wait_sec)
                        else:
                            log_warning(f"⚠️ Quota épuisé sur {model} — passage au modèle suivant")
                    else:
                        log_error(f"❌ Erreur Gemini Search ({model}) : {e}")
                        return None  # Erreur non-quota → inutile de retry

        log_error("❌ Tous les modèles Gemini ont échoué (quota épuisé)")
        return None

    def _build_extraction_prompt(self, query: str) -> str:
        """Construit prompt extraction pronostics"""

        sources_names = [s['name'] for s in self.sources_enabled]

        prompt = f"""
Tu es un expert en collecte de pronostics hippiques.

Recherche sur le web les pronostics pour cette course :
"{query}"

**SOURCES À CONSULTER EN PRIORITÉ :**
{', '.join(sources_names)}

**INSTRUCTIONS :**
1. Cherche les pronostics publiés par les sites experts
2. Extrais le TOP 5 de chaque source trouvée
3. Note l'URL de la source
4. Retourne UNIQUEMENT un JSON structuré

**FORMAT JSON ATTENDU :**
{{
  "sources": [
    {{
      "nom": "Equidia",
      "url": "https://...",
      "top5": [7, 4, 11, 2, 9]
    }},
    {{
      "nom": "Paris-Turf",
      "url": "https://...",
      "top5": [4, 7, 2, 11, 1]
    }}
  ]
}}

**RÈGLES :**
- Les numéros dans top5 doivent être des entiers (pas de noms)
- Si un site donne moins de 5 chevaux, note seulement ceux disponibles
- Si aucun pronostic trouvé, retourne {{"sources": []}}
- Maximum {self.max_sources} sources
- Pas de commentaires dans le JSON, pas de virgules trailing

Effectue la recherche et retourne le JSON.
"""
        return prompt

    def _parse_search_results(self, response_text: str) -> List[Dict[str, Any]]:
        """Parse réponse Gemini en liste sources (avec nettoyage robuste)"""

        try:
            text = response_text.strip()

            # 1. Supprimer les caractères de contrôle illégaux (hors \t \n \r)
            text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)

            # 2. Extraire le bloc JSON (avec ou sans backticks)
            json_match = re.search(r'```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```', text, re.DOTALL)
            if json_match:
                text = json_match.group(1)
            else:
                # Fallback : extraire entre le premier { et le dernier }
                start = text.find('{')
                end   = text.rfind('}')
                if start != -1 and end != -1 and start < end:
                    text = text[start:end + 1]

            text = text.strip()

            # Guard : texte vide ou sans structure JSON
            if not text or ('{' not in text and '[' not in text):
                log_warning("⚠️ Réponse externe sans JSON — aucune source disponible")
                return []

            data    = json.loads(text)
            sources = data.get('sources', [])

            sources_valid = []
            for source in sources:
                if 'nom' in source and 'top5' in source:
                    top5 = source['top5']
                    if isinstance(top5, list) and len(top5) > 0:
                        sources_valid.append({
                            'source': source['nom'],
                            'url':    source.get('url', ''),
                            'top5':   top5
                        })

            return sources_valid

        except json.JSONDecodeError as e:
            log_error(f"❌ Erreur parsing JSON externe : {e}")
            return []
        except Exception as e:
            log_error(f"❌ Erreur inattendue parsing : {e}")
            return []

    def _aggregate_external_sources(
        self,
        sources: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Agrège pronostics externes"""

        if not sources:
            return {}

        chevaux_freq      = {}
        chevaux_positions = {}

        for source in sources:
            for pos, numero in enumerate(source['top5'], start=1):
                if numero not in chevaux_freq:
                    chevaux_freq[numero]      = 0
                    chevaux_positions[numero] = []

                chevaux_freq[numero] += 1
                chevaux_positions[numero].append(pos)

        chevaux_stats = {}
        nb_sources    = len(sources)

        for numero, freq in chevaux_freq.items():
            positions          = chevaux_positions[numero]
            external_frequency = freq / nb_sources
            points             = sum(6 - pos for pos in positions)
            max_points         = 5 * freq
            external_score     = points / max_points if max_points > 0 else 0

            chevaux_stats[numero] = {
                'numero':             numero,
                'external_frequency': round(external_frequency, 3),
                'external_score':     round(external_score, 3),
                'apparitions':        freq,
                'position_moyenne':   round(float(np.mean(positions)), 2) if positions else None
            }

        chevaux_tries    = sorted(
            chevaux_stats.values(),
            key=lambda x: x['external_score'],
            reverse=True
        )
        consensus_externe = [ch['numero'] for ch in chevaux_tries[:5]]

        return {
            'chevaux_stats':        chevaux_stats,
            'consensus_externe':    consensus_externe,
            'nb_sources_utilisees': nb_sources
        }
