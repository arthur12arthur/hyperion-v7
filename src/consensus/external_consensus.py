"""
Hyperion V7 - Consensus Externe
Scraping pronostics sites experts via Gemini Search
"""

from typing import List, Dict, Any, Optional
import time

import google.generativeai as genai

from ..utils.config import config
from ..utils.logger import logger, log_success, log_warning, log_error, log_processing


class ExternalConsensusBuilder:
    """Collecteur pronostics externes via Gemini Search"""
    
    def __init__(self):
        """Initialise le builder"""
        
        # Configurer API
        api_key = config.get_env('GEMINI_API_KEY')
        genai.configure(api_key=api_key)
        
        # Paramètres
        self.model_name = config.get('gemini.model_text', 'gemini-2.0-flash-exp')
        self.timeout = config.get('consensus_external.gemini_search.timeout_seconds', 45)
        self.max_sources = config.get('consensus_external.gemini_search.max_sources', 7)
        
        # Sources configurées
        self.sources_config = config.get('consensus_external.sources', [])
        self.sources_enabled = [s for s in self.sources_config if s.get('enabled', True)]
        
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
            Dict {
                'sources': [...],
                'aggregation': {...}
            }
        """
        
        nom_course = course_info.get('nom')
        hippodrome = course_info.get('hippodrome')
        date = course_info.get('date')
        
        log_processing(f"🌐 Recherche pronostics externes : {nom_course}")
        
        # Construire requête
        query = self._build_search_query(nom_course, hippodrome, date)
        
        # Appel Gemini avec Search
        try:
            pronostics_raw = self._call_gemini_search(query)
            
            if not pronostics_raw:
                log_warning("⚠️ Aucun pronostic externe trouvé")
                return {
                    'sources': [],
                    'aggregation': {}
                }
            
            # Parser résultats
            sources_parsed = self._parse_search_results(pronostics_raw)
            
            # Agrégation
            aggregation = self._aggregate_external_sources(sources_parsed)
            
            log_success(f"✅ {len(sources_parsed)} sources externes collectées")
            
            return {
                'sources': sources_parsed,
                'aggregation': aggregation,
                'nb_sources': len(sources_parsed)
            }
            
        except Exception as e:
            log_error(f"❌ Erreur collecte externe : {e}")
            return {
                'sources': [],
                'aggregation': {}
            }
    
    def _build_search_query(
        self,
        nom_course: str,
        hippodrome: str,
        date: str
    ) -> str:
        """
        Construit requête recherche
        
        Args:
            nom_course: Nom course
            hippodrome: Hippodrome
            date: Date (YYYY-MM-DD)
            
        Returns:
            Requête texte
        """
        
        # Extraire nom simplifié course
        nom_simple = nom_course.split('-')[0].strip() if '-' in nom_course else nom_course
        
        # Formater date en français
        from datetime import datetime
        try:
            date_obj = datetime.strptime(date, '%Y-%m-%d')
            date_fr = date_obj.strftime('%d/%m/%Y')
        except:
            date_fr = date
        
        query = f"pronostic {nom_simple} {hippodrome} {date_fr} turf PMU"
        
        return query
    
    def _call_gemini_search(self, query: str) -> Optional[str]:
        """
        Appelle Gemini avec outil Google Search
        
        Args:
            query: Requête recherche
            
        Returns:
            Réponse JSON texte ou None
        """
        
        log_processing(f"🔍 Recherche : {query}")
        
        try:
            # Créer modèle avec Search tool
            model = genai.GenerativeModel(
                model_name=self.model_name,
                tools='google_search_retrieval'
            )
            
            # Prompt extraction
            prompt = self._build_extraction_prompt(query)
            
            # Appel avec timeout
            response = model.generate_content(
                prompt,
                request_options={'timeout': self.timeout}
            )
            
            return response.text
            
        except Exception as e:
            log_error(f"❌ Erreur Gemini Search : {e}")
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

Effectue la recherche et retourne le JSON.
"""
        
        return prompt
    
    def _parse_search_results(self, response_text: str) -> List[Dict[str, Any]]:
        """
        Parse réponse Gemini en liste sources
        
        Args:
            response_text: Texte réponse JSON
            
        Returns:
            Liste sources parsées
        """
        
        import json
        
        try:
            # Nettoyer markdown
            text = response_text.strip()
            if text.startswith('```json'):
                text = text[7:]
            if text.startswith('```'):
                text = text[3:]
            if text.endswith('```'):
                text = text[:-3]
            text = text.strip()
            
            # Parser JSON
            data = json.loads(text)
            
            sources = data.get('sources', [])
            
            # Valider sources
            sources_valid = []
            for source in sources:
                if 'nom' in source and 'top5' in source:
                    # Vérifier top5 valide
                    top5 = source['top5']
                    if isinstance(top5, list) and len(top5) > 0:
                        sources_valid.append({
                            'source': source['nom'],
                            'url': source.get('url', ''),
                            'top5': top5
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
        """
        Agrège pronostics externes
        
        Args:
            sources: Liste sources avec top5
            
        Returns:
            Dict agrégation {
                'chevaux_stats': {...},
                'consensus_externe': [...]
            }
        """
        
        if not sources:
            return {}
        
        # Compter fréquences par cheval
        chevaux_freq = {}
        chevaux_positions = {}
        
        for source in sources:
            for pos, numero in enumerate(source['top5'], start=1):
                if numero not in chevaux_freq:
                    chevaux_freq[numero] = 0
                    chevaux_positions[numero] = []
                
                chevaux_freq[numero] += 1
                chevaux_positions[numero].append(pos)
        
        # Calculer stats par cheval
        chevaux_stats = {}
        nb_sources = len(sources)
        
        for numero, freq in chevaux_freq.items():
            positions = chevaux_positions[numero]
            
            # External frequency
            external_frequency = freq / nb_sources
            
            # External score (pondéré par position)
            # Position 1 = 5 pts, 2 = 4 pts, ..., 5 = 1 pt
            points = sum(6 - pos for pos in positions)
            max_points = 5 * freq  # Max théorique si toujours 1er
            external_score = points / max_points if max_points > 0 else 0
            
            chevaux_stats[numero] = {
                'numero': numero,
                'external_frequency': round(external_frequency, 3),
                'external_score': round(external_score, 3),
                'apparitions': freq,
                'position_moyenne': round(np.mean(positions), 2) if positions else None
            }
        
        # Consensus externe (tri par score)
        import numpy as np
        chevaux_tries = sorted(
            chevaux_stats.values(),
            key=lambda x: x['external_score'],
            reverse=True
        )
        
        consensus_externe = [ch['numero'] for ch in chevaux_tries[:5]]
        
        return {
            'chevaux_stats': chevaux_stats,
            'consensus_externe': consensus_externe,
            'nb_sources_utilisees': nb_sources
        }
