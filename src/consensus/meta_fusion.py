"""
Hyperion V7 - Méta-Fusion
Fusion consensus interne + externe
"""

from typing import List, Dict, Any
import numpy as np

from ..utils.config import config
from ..utils.logger import logger, log_success, log_processing


class MetaFusion:
    """Fusionneur consensus interne/externe"""
    
    def __init__(self):
        """Initialise le fusionneur"""
        
        self.weight_internal = config.get('meta_fusion.weight_internal', 0.5)
        self.weight_external = config.get('meta_fusion.weight_external', 0.5)
        self.threshold_robuste = config.get('meta_fusion.threshold_robuste', 0.80)
        self.use_pairwise = config.get('meta_fusion.use_pairwise_comparison', True)
        
        logger.info("✅ Méta-Fusion initialisé")
    
    def fuse(
        self,
        consensus_mc: List[Dict[str, Any]],
        consensus_borda: List[int],
        external_aggregation: Dict[str, Any],
        simulations: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Fusionne consensus interne et externe
        
        Args:
            consensus_mc: Consensus Monte Carlo
            consensus_borda: Consensus Borda (variantes)
            external_aggregation: Agrégation sources externes
            simulations: Simulations MC (pour tie-breaking)
            
        Returns:
            Top 5 final méta-fusionné
        """
        
        log_processing("🔀 Fusion consensus interne/externe")
        
        # Pool de chevaux candidats
        candidats = set()
        
        # Ajouter chevaux consensus MC
        for cheval in consensus_mc:
            candidats.add(cheval['numero'])
        
        # Ajouter chevaux consensus Borda
        for numero in consensus_borda[:5]:
            candidats.add(numero)
        
        # Ajouter chevaux consensus externe (top 3 minimum)
        external_stats = external_aggregation.get('chevaux_stats', {})
        consensus_externe = external_aggregation.get('consensus_externe', [])
        
        for numero in consensus_externe[:3]:
            candidats.add(numero)
        
        log_processing(f"🎯 {len(candidats)} candidats pour méta-fusion")
        
        # Calculer méta-scores
        has_external = bool(external_stats)
        if has_external:
            total_w = self.weight_internal + self.weight_external
            if total_w > 0:
                w_internal = self.weight_internal / total_w
                w_external = self.weight_external / total_w
            else:
                w_internal, w_external = 0.5, 0.5
        else:
            # Si aucune source externe disponible, ne pas diviser le score MC par 2
            w_internal, w_external = 1.0, 0.0

        meta_scores = []

        for numero in candidats:
            # Score interne (Monte Carlo)
            score_mc = self._get_mc_score(numero, consensus_mc)

            # Score externe
            score_ext = self._get_external_score(numero, external_stats)

            # Méta-score fusionné
            meta_score = (
                score_mc * w_internal +
                score_ext * w_external
            )

            # Déterminer si ROBUSTE
            robuste = meta_score >= self.threshold_robuste

            # Récupérer nom
            nom = self._get_nom_from_mc(numero, consensus_mc)

            meta_scores.append({
                'numero': numero,
                'nom': nom,
                'score_mc': score_mc,
                'score_externe': score_ext,
                'meta_score': round(meta_score, 3),
                'robuste': robuste
            })
        
        # Trier par méta-score décroissant
        meta_scores.sort(key=lambda x: x['meta_score'], reverse=True)
        
        # Tie-breaking si nécessaire
        if self.use_pairwise:
            meta_scores = self._pairwise_tiebreaking(meta_scores, simulations)
        
        # Top 5 final
        top5_final = []
        for i, cheval in enumerate(meta_scores[:5], start=1):
            top5_final.append({
                'position': i,
                'numero': cheval['numero'],
                'nom': cheval['nom'],
                'meta_score': cheval['meta_score'],
                'robuste': cheval['robuste'],
                'score_mc': cheval['score_mc'],
                'score_externe': cheval['score_externe']
            })
        
        log_success(f"✅ Top 5 final : {[ch['nom'] for ch in top5_final]}")
        
        # Compter robustes
        nb_robustes = sum(1 for ch in top5_final if ch['robuste'])
        logger.info(f"🛡️ {nb_robustes}/5 chevaux ROBUSTES")
        
        return top5_final
    
    def _get_mc_score(
        self,
        numero: int,
        consensus_mc: List[Dict[str, Any]]
    ) -> float:
        """Récupère score MC normalisé 0-1"""
        
        for cheval in consensus_mc:
            if cheval['numero'] == numero:
                return cheval.get('confiance_mc', 0.0)
        
        return 0.0
    
    def _get_external_score(
        self,
        numero: int,
        external_stats: Dict[int, Dict[str, Any]]
    ) -> float:
        """Récupère score externe normalisé 0-1"""
        
        if numero in external_stats:
            return external_stats[numero].get('external_frequency', 0.0)
        
        return 0.0
    
    def _get_nom_from_mc(
        self,
        numero: int,
        consensus_mc: List[Dict[str, Any]]
    ) -> str:
        """Récupère nom cheval depuis consensus MC"""
        
        for cheval in consensus_mc:
            if cheval['numero'] == numero:
                return cheval.get('nom', f"Cheval {numero}")
        
        return f"Cheval {numero}"
    
    def _pairwise_tiebreaking(
        self,
        meta_scores: List[Dict[str, Any]],
        simulations: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Tie-breaking par comparaisons par paires
        
        Si deux chevaux ont méta-scores proches (<0.05),
        on compte qui bat qui dans les simulations MC
        
        Args:
            meta_scores: Liste scores fusionnés
            simulations: Simulations MC
            
        Returns:
            Liste réordonnée
        """
        
        if not simulations or len(meta_scores) < 2:
            return meta_scores

        # Passe adjacente répétée (type tri à bulles) pour préserver l'ordre global
        for _ in range(len(meta_scores)):
            swapped = False
            for i in range(len(meta_scores) - 1):
                ch1 = meta_scores[i]
                ch2 = meta_scores[i + 1]

                if abs(ch1['meta_score'] - ch2['meta_score']) < 0.05:
                    wins_ch1 = 0
                    wins_ch2 = 0

                    for sim in simulations:
                        top5 = sim['top5']
                        if ch1['numero'] in top5 and ch2['numero'] in top5:
                            pos1 = top5.index(ch1['numero'])
                            pos2 = top5.index(ch2['numero'])
                            if pos1 < pos2:
                                wins_ch1 += 1
                            elif pos2 < pos1:
                                wins_ch2 += 1

                    if wins_ch2 > wins_ch1:
                        meta_scores[i], meta_scores[i + 1] = meta_scores[i + 1], meta_scores[i]
                        swapped = True
            if not swapped:
                break

        return meta_scores
