"""
Hyperion V7 - Filtre Préalable
Élimination chevaux sans chance avant analyse lourde
"""

from typing import List, Dict, Any, Tuple, Optional
from datetime import datetime

from ..utils.config import config
from ..utils.logger import logger, log_success, log_warning


class HyperionFilter:
    """Filtre préalable pour éliminer outsiders irréalistes"""
    
    def __init__(self, debug: bool = False):
        """Initialise le filtre avec configuration

        Args:
            debug: Si True, le filtre est en mode diagnostic et ne supprime aucun cheval
        """
        
        # Mode debug (dry-run)
        self.debug = bool(debug)

        # Charger paramètres depuis config
        self.min_chevaux_retenus = config.get('filter.min_chevaux_retenus', 5)
        
        # Critères élimination
        self.gains_min = config.get('filter.elimination.gains_min', 10000)
        self.derniere_place_max = config.get('filter.elimination.derniere_place_max', 8)
        self.nb_courses_forme_check = config.get('filter.elimination.nb_courses_forme_check', 3)
        self.taux_reussite_jockey_min = config.get('filter.elimination.taux_reussite_jockey_min', 0.05)
        self.cote_implicite_max = config.get('filter.elimination.cote_implicite_max', 50.0)
        
        # Sécurité
        self.force_keep_top = config.get('filter.force_keep_top_by_cote', 5)
        
        logger.info(f"✅ Filtre Hyperion initialisé (debug={self.debug})")
    
    def filter_chevaux(
        self,
        chevaux: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Applique filtre sur liste chevaux
        
        Args:
            chevaux: Liste dictionnaires chevaux avec données
            
        Returns:
            Tuple (chevaux_retenus, chevaux_elimines)
            Chaque éliminé contient : {'cheval': dict, 'motifs': [str]}
        """
        
        if not chevaux:
            return [], []
        
        logger.info(f"🔍 Filtrage préalable sur {len(chevaux)} partants")

        # Mode debug : bypass complet du filtre pour diagnostic
        if self.debug:
            try:
                logger.info("⚠️ Mode DEBUG activé : bypass filtre -> tous les chevaux conservés")
                if chevaux:
                    logger.info(f"[DEBUG Filter] clefs cheval exemple = {list(chevaux[0].keys())}")
            except Exception:
                pass
            return chevaux, []
        
        # Évaluation initiale
        evaluations = []
        for cheval in chevaux:
            score_elimination, motifs = self._evaluate_cheval(cheval)
            evaluations.append({
                'cheval': cheval,
                'score_elimination': score_elimination,
                'motifs': motifs,
                'elimine': score_elimination >= 3  # Seuil : 3+ motifs = élimination
            })
        
        # Trier par cote (favoris en premier) — protection None et chaînes
        def _sort_cote(eval_item: Dict[str, Any]) -> float:
            raw_cote = eval_item['cheval'].get('cote')
            parsed = self._to_float(raw_cote)
            return parsed if (parsed is not None and parsed > 0) else 999.0

        evaluations.sort(key=_sort_cote)
        
        # Forcer conservation top N par cote (sécurité)
        for i in range(min(self.force_keep_top, len(evaluations))):
            evaluations[i]['elimine'] = False
            if evaluations[i]['motifs']:
                evaluations[i]['motifs'].append("⚠️ CONSERVÉ (top cote)")
        
        # Séparer retenus/éliminés
        chevaux_retenus = [e['cheval'] for e in evaluations if not e['elimine']]
        chevaux_elimines = [
            {
                'cheval': e['cheval'],
                'motifs': e['motifs'],
                'score_elimination': e['score_elimination']
            }
            for e in evaluations if e['elimine']
        ]
        
        # Vérifier minimum retenus
        if len(chevaux_retenus) < self.min_chevaux_retenus:
            # Réintégrer les meilleurs éliminés
            manquants = self.min_chevaux_retenus - len(chevaux_retenus)
            
            # Trier éliminés par score (moins de motifs = meilleur)
            chevaux_elimines.sort(key=lambda x: x['score_elimination'])
            
            for i in range(min(manquants, len(chevaux_elimines))):
                reintegre = chevaux_elimines.pop(0)
                chevaux_retenus.append(reintegre['cheval'])
                log_warning(
                    f"⚠️ Réintégration {reintegre['cheval'].get('nom', '?')} "
                    f"(minimum {self.min_chevaux_retenus} chevaux)"
                )
        
        log_success(
            f"✅ Filtre terminé : {len(chevaux_retenus)} retenus, "
            f"{len(chevaux_elimines)} éliminés"
        )
        
        return chevaux_retenus, chevaux_elimines
    
    def _evaluate_cheval(self, cheval: Dict[str, Any]) -> Tuple[int, List[str]]:
        """
        Évalue un cheval et compte motifs d'élimination
        
        Args:
            cheval: Dict données cheval
            
        Returns:
            Tuple (score_elimination, liste_motifs)
            score_elimination = nombre de critères d'élimination déclenchés
        """
        
        motifs = []
        score = 0
        
        # CRITÈRE 1 : Gains faibles ET mauvaises places récentes
        # Accepter plusieurs variantes de noms pour les gains (robuste au format Gemini)
        gains_raw = (
            cheval.get('gains_totaux') or cheval.get('gains') or cheval.get('gains_total') or
            cheval.get('prize_money') or cheval.get('gainsTotal') or cheval.get('total_gains') or 0
        )
        # Normaliser en entier
        gains = 0
        try:
            if isinstance(gains_raw, str):
                cleaned = ''.join(ch for ch in gains_raw if ch.isdigit())
                gains = int(cleaned) if cleaned else 0
            elif isinstance(gains_raw, (int, float)):
                gains = int(gains_raw)
        except Exception:
            gains = 0

        forme_raw = cheval.get('forme')
        forme = forme_raw if isinstance(forme_raw, str) else (str(forme_raw) if forme_raw is not None else '')

        if gains < self.gains_min and forme:
            # Parser forme
            positions = self._parse_forme(forme)

            if positions:
                # Vérifier N dernières courses
                dernieres = positions[:self.nb_courses_forme_check]

                # Toutes > place max ?
                if all(p > self.derniere_place_max for p in dernieres):
                    motifs.append(
                        f"Gains < {self.gains_min} FCFA ET "
                        f"aucun top {self.derniere_place_max} sur {len(dernieres)} dernières courses"
                    )
                    score += 1

        # CRITÈRE 2 : Cote implicite trop élevée
        cote = self._to_float(cheval.get('cote'))
        if cote is not None and cote > self.cote_implicite_max:
            motifs.append(f"Cote > {self.cote_implicite_max}/1 (outsider extrême)")
            score += 1

        # CRITÈRE 3 : Aucune performance récente
        if not forme or len(forme.strip()) < 2:
            motifs.append("Aucune forme récente disponible")
            score += 1

        # CRITÈRE 4 : Forme catastrophique (que des mauvaises places)
        if forme:
            positions = self._parse_forme(forme)
            if positions and len(positions) >= 3:
                # Toutes positions > 10e ?
                if all(p > 10 for p in positions[:5]):
                    motifs.append("Forme catastrophique (que des places > 10e)")
                    score += 2  # Poids double

        # CRITÈRE 5 : Jockey très faible (si stats disponibles)
        # TODO : Implémenter quand base stats jockeys sera disponible

        return score, motifs

    @staticmethod
    def _to_float(val: Any) -> Optional[float]:
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            import re
            s = val.strip().replace(',', '.')
            m = re.search(r'\d+(?:\.\d+)?', s)
            if m:
                try:
                    return float(m.group(0))
                except ValueError:
                    return None
        return None
    
    def _parse_forme(self, forme: str) -> List[int]:
        """
        Parse chaîne forme en liste positions numériques
        
        Args:
            forme: Chaîne forme (ex: "1p2p3p4a5p")
            
        Returns:
            Liste positions (ex: [1, 2, 3, 4, 5])
            Lettre a/D/T convertie en 99 (abandon/disqualification)
            
        Examples:
            >>> _parse_forme("1p2p3p")
            [1, 2, 3]
            >>> _parse_forme("1p4aDp")
            [1, 4, 99, 99]
        """
        if not isinstance(forme, str):
            return []
        positions = []
        
        # Nettoyer
        forme = forme.replace('p', ' ').replace('P', ' ')
        forme = forme.replace('a', ' 99 ').replace('A', ' 99 ')
        forme = forme.replace('d', ' 99 ').replace('D', ' 99 ')
        forme = forme.replace('t', ' 99 ').replace('T', ' 99 ')
        
        # Extraire nombres
        for token in forme.split():
            try:
                pos = int(token)
                positions.append(pos)
            except ValueError:
                continue
        
        return positions
    
    def get_filter_stats(
        self,
        chevaux_elimines: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Génère statistiques filtrage
        
        Args:
            chevaux_elimines: Liste chevaux éliminés avec motifs
            
        Returns:
            Dict statistiques
        """
        
        if not chevaux_elimines:
            return {
                'nb_elimines': 0,
                'motifs_frequents': []
            }
        
        # Compter motifs
        all_motifs = []
        for elimine in chevaux_elimines:
            all_motifs.extend(elimine['motifs'])
        
        # Fréquence motifs
        from collections import Counter
        motifs_count = Counter(all_motifs)
        
        return {
            'nb_elimines': len(chevaux_elimines),
            'motifs_frequents': motifs_count.most_common(5),
            'score_moyen': sum(e['score_elimination'] for e in chevaux_elimines) / len(chevaux_elimines)
        }


class FormuleBorda:
    """Utilitaire méthode Borda pour consensus"""
    
    @staticmethod
    def aggregate_rankings(
        rankings: List[List[int]],
        points_scheme: Dict[int, int] = None
    ) -> List[int]:
        """
        Agrège classements par méthode Borda
        
        Args:
            rankings: Liste de classements (liste numéros chevaux)
            points_scheme: Schéma points par position (défaut: 5,4,3,2,1)
            
        Returns:
            Classement consensus (numéros chevaux ordonnés)
            
        Example:
            >>> rankings = [[4,7,2,9,1], [4,2,7,1,9], [7,4,2,9,1]]
            >>> aggregate_rankings(rankings)
            [4, 7, 2, 9, 1]
        """
        
        if not rankings:
            return []
        
        # Schéma points par défaut
        if points_scheme is None:
            points_scheme = config.get('consensus_internal.borda', {
                'points_position_1': 5,
                'points_position_2': 4,
                'points_position_3': 3,
                'points_position_4': 2,
                'points_position_5': 1
            })
            points_scheme = {
                1: points_scheme.get('points_position_1', 5),
                2: points_scheme.get('points_position_2', 4),
                3: points_scheme.get('points_position_3', 3),
                4: points_scheme.get('points_position_4', 2),
                5: points_scheme.get('points_position_5', 1)
            }
        
        # Compter points par cheval
        scores = {}
        
        for ranking in rankings:
            for position, cheval_num in enumerate(ranking[:5], start=1):
                points = points_scheme.get(position, 0)
                scores[cheval_num] = scores.get(cheval_num, 0) + points
        
        # Trier par score décroissant
        sorted_chevaux = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        
        # Retourner top 5
        return [cheval_num for cheval_num, _ in sorted_chevaux[:5]]
