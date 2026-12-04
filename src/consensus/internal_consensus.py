"""
Hyperion V7 - Consensus Interne
Génération variantes modèle + agrégation Borda
"""

from typing import List, Dict, Any
import numpy as np
from copy import deepcopy

from ..scoring import BaseScorer
from ..filter import FormuleBorda
from ..utils.config import config
from ..utils.logger import logger, log_success, log_processing


class InternalConsensusBuilder:
    """Constructeur consensus interne par variantes"""
    
    def __init__(self):
        """Initialise le builder"""
        
        self.nb_variantes = config.get('consensus_internal.nb_variantes', 3)
        self.variation_pct = config.get('consensus_internal.variation_weights_pct', 0.05)
        
        logger.info(f"✅ Consensus interne : {self.nb_variantes} variantes")
    
    def build_consensus(
        self,
        chevaux: List[Dict[str, Any]],
        course_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Construit consensus interne depuis variantes modèle
        
        Args:
            chevaux: Liste chevaux avec scores de base
            course_info: Infos course
            
        Returns:
            Dict {
                'variantes': [...],
                'consensus_borda': [...],
                'scores': {...}
            }
        """
        
        if not chevaux:
            return {
                'variantes': [],
                'consensus_borda': [],
                'scores_borda': {},
                'nb_variantes': self.nb_variantes,
            }

        log_processing(f"🔄 Génération {self.nb_variantes} variantes modèle")
        
        # Générer variantes
        variantes_rankings = []
        variantes_details = []
        
        for i in range(self.nb_variantes):
            # Créer scorer variant
            scorer_variant = self._create_variant_scorer(i)
            
            # Rescorer chevaux avec cette variante
            chevaux_variant = scorer_variant.score_chevaux(chevaux, course_info)
            
            # Extraire top 5
            top5_variant = [ch['numero'] for ch in chevaux_variant[:5]]
            
            variantes_rankings.append(top5_variant)
            variantes_details.append({
                'variante': i + 1,
                'top5': top5_variant,
                'top5_noms': [ch['nom'] for ch in chevaux_variant[:5]],
                'weights_used': scorer_variant._get_weights()
            })
        
        log_success(f"✅ {self.nb_variantes} variantes générées")
        
        # Agrégation Borda
        log_processing("📊 Agrégation Borda")
        consensus_borda = FormuleBorda.aggregate_rankings(variantes_rankings)
        
        # Calculer scores Borda détaillés
        scores_borda = self._calculate_borda_scores(variantes_rankings, chevaux)
        
        log_success(f"✅ Consensus interne : {consensus_borda}")
        
        return {
            'variantes': variantes_details,
            'consensus_borda': consensus_borda,
            'scores_borda': scores_borda,
            'nb_variantes': self.nb_variantes
        }
    
    def _create_variant_scorer(self, variant_index: int) -> BaseScorer:
        """
        Crée scorer avec poids légèrement modifiés
        
        Args:
            variant_index: Index variante (0, 1, 2, ...)
            
        Returns:
            BaseScorer avec poids variés
        """
        
        scorer = BaseScorer()
        
        # Variante 0 = poids nominaux (pas de modification)
        if variant_index == 0:
            return scorer
        
        # Variantes 1+ : variation aléatoire contrôlée
        rng = np.random.default_rng(42 + variant_index)  # Seed fixe par variante

        # Appliquer variation ±5% sur chaque poids
        variation = rng.uniform(
            1 - self.variation_pct,
            1 + self.variation_pct,
            size=5
        )
        
        scorer.weight_historique *= variation[0]
        scorer.weight_forme *= variation[1]
        scorer.weight_terrain *= variation[2]
        scorer.weight_handicap *= variation[3]
        scorer.weight_fraicheur *= variation[4]
        
        # Renormaliser pour somme = 1.0
        total = (scorer.weight_historique + scorer.weight_forme + 
                scorer.weight_terrain + scorer.weight_handicap + scorer.weight_fraicheur)
        
        scorer.weight_historique /= total
        scorer.weight_forme /= total
        scorer.weight_terrain /= total
        scorer.weight_handicap /= total
        scorer.weight_fraicheur /= total
        
        return scorer
    
    def _calculate_borda_scores(
        self,
        rankings: List[List[int]],
        chevaux: List[Dict[str, Any]]
    ) -> Dict[int, Dict[str, Any]]:
        """
        Calcule scores Borda détaillés par cheval
        
        Args:
            rankings: Liste classements variantes
            chevaux: Liste chevaux
            
        Returns:
            Dict {numero: {score, apparitions, ...}}
        """
        
        # Schéma points
        points_scheme = {1: 5, 2: 4, 3: 3, 4: 2, 5: 1}
        
        scores = {}
        
        for cheval in chevaux:
            num = cheval['numero']
            nom = cheval['nom']
            
            total_points = 0
            apparitions_top5 = 0
            positions = []
            
            for ranking in rankings:
                if num in ranking[:5]:
                    apparitions_top5 += 1
                    position = ranking.index(num) + 1
                    positions.append(position)
                    total_points += points_scheme.get(position, 0)
            
            scores[num] = {
                'numero': num,
                'nom': nom,
                'score_borda': total_points,
                'apparitions_top5': apparitions_top5,
                'freq_apparition': apparitions_top5 / len(rankings),
                'position_moyenne': np.mean(positions) if positions else None
            }
        
        return scores


# Extension BaseScorer pour récupérer poids
def _get_weights(self):
    """Méthode helper pour récupérer poids actuels"""
    return {
        'historique': self.weight_historique,
        'forme': self.weight_forme,
        'terrain': self.weight_terrain,
        'handicap': self.weight_handicap,
        'fraicheur': self.weight_fraicheur
    }

# Patch BaseScorer
BaseScorer._get_weights = _get_weights
