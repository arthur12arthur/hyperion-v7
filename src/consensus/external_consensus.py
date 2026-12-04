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
        api_key = config.get_env('GEMINI_API_KEY')
        if not api_key:
            raise ValueError("GEMINI_API_KEY manquante")

        self.client = genai.Client(api_key=api_key)

        self.model_name  = config.get('consensus_external.gemini_search.model', 'gemini-3.5-flash-lite')
        self.timeout     = config.get('consensus_external.gemini_search.timeout_seconds', 45)
        self.max_sources = config.get('consensus_external.gemini_search.max_sources', 7)

        self.sources_config  = config.get('consensus_external.sources', [])
        self.sources_enabled = [s for s in self.sources_config if s.get('enabled', True)]

        logger.info(f"✅ Consensus externe : {len(self.sources_enabled)} sources configurées")

    def collect_external_pronostics(self, course_info: Dict[str, Any]) -> Dict[str, Any]:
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

    def _build_search_query(self, nom_course: str, hippodrome: str, date: Optional[str]) -> str:
        nom_course = str(nom_course or '')
        hippodrome = str(hippodrome or '')
        date_str = str(date or '')

        nom_simple = nom_course.split('-')[-1].strip() if '-' in nom_course else nom_course
        nom_simple = ' '.join(nom_simple.split()[:5])

        date_fr = date_str
        if date_str:
            try:
                date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                date_fr  = date_obj.strftime('%d/%m/%Y')
            except Exception:
                date_fr = date_str

        parts = ["pronostic", nom_simple, hippodrome, date_fr, "turf PMU"]
        return ' '.join(p for p in parts if p)

    # ──────────────────────────────────────────────────────────────────
    #  CORRECTIF PRINCIPAL : extraction texte robuste depuis Gemini
    # ──────────────────────────────────────────────────────────────────
    def _extract_text_from_response(self, response) -> Optional[str]:
        """
        Extrait le texte d'une réponse Gemini de manière robuste.

        Avec le tool google_search, response.text peut être None car le modèle
        utilise des tool_use blocks. On parcourt tous les parts pour collecter
        le texte réel.
        """
        # Cas 1 : .text disponible directement (réponse sans tool call)
        try:
            if response.text and response.text.strip():
                return response.text.strip()
        except Exception:
            pass

        # Cas 2 : parcours des candidates → content → parts
        try:
            candidates = response.candidates or []
            text_parts = []

            for candidate in candidates:
                content = getattr(candidate, 'content', None)
                if not content:
                    continue
                parts = getattr(content, 'parts', []) or []
                for part in parts:
                    # Part texte pur
                    part_text = getattr(part, 'text', None)
                    if part_text and part_text.strip():
                        text_parts.append(part_text.strip())

            if text_parts:
                return '\n'.join(text_parts)

        except Exception as e:
            log_warning(f"⚠️ Impossible d'extraire les parts : {e}")

        return None

    def _call_gemini_search(self, query: str) -> Optional[str]:
        log_processing(f"🔍 Recherche : {query}")

        models_fallback = [
            self.model_name,
            'gemini-2.5-flash-lite',
            'gemini-2.5-flash',
            'gemini-2.0-flash',
        ]
        seen = set()
        models_fallback = [m for m in models_fallback if m and not (m in seen or seen.add(m))]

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
                            # NOTE : response_mime_type="application/json" est
                            # incompatible avec google_search tool (erreur 400).
                            # Le JSON est forcé via le prompt à la place.
                        )
                    )

                    # ── CORRECTIF : extraction robuste au lieu de response.text direct ──
                    text = self._extract_text_from_response(response)

                    if not text:
                        log_warning(f"⚠️ Réponse vide ou sans texte ({model})")
                        # Ne pas retourner None immédiatement : essayer le modèle suivant
                        break

                    return text

                except Exception as e:
                    err_str = str(e)
                    is_quota = '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str
                    is_model_error = (
                        '404' in err_str
                        or 'not found' in err_str.lower()
                        or 'no longer available' in err_str.lower()
                        or 'not supported' in err_str.lower()
                    )

                    if is_quota:
                        delay_match = re.search(r'retry[^\d]*(\d+)', err_str, re.IGNORECASE)
                        wait_sec    = int(delay_match.group(1)) + 2 if delay_match else 40

                        if attempt < max_attempts:
                            log_warning(f"⚠️ Quota {model} — attente {wait_sec}s avant retry...")
                            time.sleep(wait_sec)
                        else:
                            log_warning(f"⚠️ Quota épuisé sur {model} — passage au modèle suivant")
                    elif is_model_error:
                        log_warning(f"⚠️ Modèle {model} indisponible — passage au modèle suivant : {e}")
                        break
                    else:
                        log_error(f"❌ Erreur Gemini Search ({model}) : {e}")
                        break  # Essayer le modèle suivant au lieu d'abandonner tout de suite

        log_error("❌ Tous les modèles Gemini ont échoué")
        return None

    def _build_extraction_prompt(self, query: str) -> str:
        sources_names = [s['name'] for s in self.sources_enabled]
        sources_str = ', '.join(sources_names) if sources_names else 'Equidia, Paris-Turf, Geny, Cheval-FR, Turfoo'

        return f"""Recherche les pronostics PMU pour : "{query}"

Sources prioritaires : {sources_str}

INSTRUCTIONS :
1. Cherche sur le web les pronostics de sites spécialisés turf/PMU
2. Pour chaque source trouvée, extrais le top 5 (numéros de chevaux uniquement)
3. Maximum {self.max_sources} sources

RÈGLE ABSOLUE : Ta réponse doit être EXCLUSIVEMENT le JSON ci-dessous, rien d'autre.
Pas de texte avant. Pas de texte après. Pas de backticks. Pas de commentaires.
Commence ta réponse par {{ et termine par }}

FORMAT OBLIGATOIRE :
{{"sources":[{{"nom":"NomSite","url":"https://...","top5":[1,2,3,4,5]}}]}}

Si aucun pronostic trouvé, réponds exactement : {{"sources":[]}}"""

    # ──────────────────────────────────────────────────────────────────
    #  CORRECTIF SECONDAIRE : parsing JSON plus tolérant
    # ──────────────────────────────────────────────────────────────────
    def _parse_search_results(self, response_text: str) -> List[Dict[str, Any]]:
        """Parse la réponse Gemini avec nettoyage robuste."""

        if not response_text or not response_text.strip():
            log_warning("⚠️ Réponse externe vide — aucune source disponible")
            return []

        try:
            text = response_text.strip()

            # 1. Supprimer les caractères de contrôle illégaux
            text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)

            # 2. Supprimer les backticks markdown (```json ... ```)
            text = re.sub(r'```(?:json)?\s*', '', text)
            text = re.sub(r'```', '', text)

            # 3. Extraire le bloc JSON entre { et }
            start = text.find('{')
            end   = text.rfind('}')
            if start != -1 and end != -1 and start < end:
                text = text[start:end + 1]
            else:
                log_warning("⚠️ Aucun bloc JSON trouvé dans la réponse externe")
                return []

            text = text.strip()

            # 4. Tentative de parsing
            data    = json.loads(text)
            sources = data.get('sources', [])

            sources_valid = []
            for source in sources:
                if 'nom' in source and 'top5' in source:
                    top5 = source['top5']
                    if isinstance(top5, list) and len(top5) > 0:
                        # S'assurer que les éléments sont bien des entiers
                        top5_int = []
                        for item in top5:
                            try:
                                top5_int.append(int(item))
                            except (ValueError, TypeError):
                                pass
                        if top5_int:
                            sources_valid.append({
                                'source': source['nom'],
                                'url':    source.get('url', ''),
                                'top5':   top5_int
                            })

            return sources_valid

        except json.JSONDecodeError as e:
            log_error(f"❌ Erreur parsing JSON externe : {e}")
            # Log des 200 premiers chars pour debug
            log_warning(f"   Début réponse : {response_text[:200]!r}")
            return []
        except Exception as e:
            log_error(f"❌ Erreur inattendue parsing : {e}")
            return []

    def _aggregate_external_sources(self, sources: List[Dict[str, Any]]) -> Dict[str, Any]:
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

        chevaux_tries     = sorted(chevaux_stats.values(), key=lambda x: x['external_score'], reverse=True)
        consensus_externe = [ch['numero'] for ch in chevaux_tries[:5]]

        return {
            'chevaux_stats':        chevaux_stats,
            'consensus_externe':    consensus_externe,
            'nb_sources_utilisees': nb_sources
        }
