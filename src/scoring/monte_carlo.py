"""
Hyperion V7 - Simulations Monte Carlo Déterministes
Génération consensus par simulations stochastiques
"""

from typing import List, Dict, Any, Tuple
import numpy as np
import hashlib
import json

from ..utils.config import config
from ..utils.logger import logger, log_success, log_processing


class MonteCarloSimulator:
    """Simulateur Monte Carlo déterministe"""
    
    def __init__(self):
        """Initialise le simulateur"""
        
        self.nb_simulations = config.get('monte_carlo.nb_simulations', 100)
        self.variance_std = config.get('monte_carlo.variance_std', 0.3)
        self.deterministic = config.get('monte_carlo.deterministic', True)
        
        logger.info(f"✅ Monte Carlo initialisé : {self.nb_simulations} simulations")
    
    def run_simulations(
        self,
        chevaux: List[Dict[str, Any]],
        course_id: str
    ) -> Dict[str, Any]:
        """
        Exécute simulations Monte Carlo
        
        Args:
            chevaux: Liste chevaux avec scores
            course_id: ID course (pour seed déterministe)
            
        Returns:
            Dict résultats {
                'simulations': [...],
                'statistiques': {...},
                'seed': int
            }
        """
        
        if not chevaux:
            raise ValueError("Aucun cheval à simuler")
        
        log_processing(f"🎲 Lancement {self.nb_simulations} simulations Monte Carlo")
        
        # Générer seed déterministe
        seed = self._generate_seed(course_id) if self.deterministic else None
        
        if seed:
            np.random.seed(seed)
            logger.info(f"🔢 Seed déterministe : {seed}")
        
        # Extraire scores de base
        scores_base = np.array([ch['score_global'] for ch in chevaux])
        numeros = [ch['numero'] for ch in chevaux]
        noms = [ch['nom'] for ch in chevaux]
        
        # Exécuter simulations
        simulations = []
        
        for i in range(self.nb_simulations):
            # Ajouter variance aléatoire
            variance = np.random.normal(0, self.variance_std, size=len(scores_base))
            scores_simules = scores_base + variance
            
            # Trier par score
            indices_tries = np.argsort(scores_simules)[::-1]
            
            # Top 5
            top5_indices = indices_tries[:5]
            top5_numeros = [numeros[idx] for idx in top5_indices]
            top5_noms = [noms[idx] for idx in top5_indices]
            
            simulations.append({
                'iteration': i + 1,
                'top5': top5_numeros,
                'top5_noms': top5_noms,
                'scores': scores_simules[top5_indices].tolist()
            })
        
        # Calculer statistiques
        statistiques = self._calculate_statistics(chevaux, simulations)
        
        log_success(f"✅ {self.nb_simulations} simulations terminées")
        
        return {
            'simulations': simulations,
            'statistiques': statistiques,
            'seed': seed,
            'nb_simulations': self.nb_simulations,
            'variance_std': self.variance_std
        }
    
    def _generate_seed(self, course_id: str) -> int:
        """
        Génère seed déterministe depuis course_id
        
        Args:
            course_id: ID course
            
        Returns:
            Seed entier 32-bit
        """
        hash_obj = hashlib.md5(course_id.encode())
        hash_int = int(hash_obj.hexdigest(), 16)
        seed = hash_int % (2**32)
        return seed
    
    def _calculate_statistics(
        self,
        chevaux: List[Dict[str, Any]],
        simulations: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Calcule statistiques depuis simulations
        
        Args:
            chevaux: Liste chevaux
            simulations: Résultats simulations
            
        Returns:
            Dict statistiques par cheval
        """
        
        stats = {}
        
        for cheval in chevaux:
            numero = cheval['numero']
            nom = cheval['nom']
            
            # Compter apparitions
            apparitions_top5 = 0
            apparitions_pos1 = 0
            positions = []
            scores_ponderes = []
            
            for sim in simulations:
                if numero in sim['top5']:
                    apparitions_top5 += 1
                    
                    # Position dans cette simulation
                    position = sim['top5'].index(numero) + 1
                    positions.append(position)
                    
                    # Score pondéré (5-position)
                    score_pond = 5 - position + 1
                    scores_ponderes.append(score_pond)
                    
                    # Compteur position 1
                    if position == 1:
                        apparitions_pos1 += 1
            
            # Calculer métriques
            confiance_mc = apparitions_top5 / len(simulations)
            prob_gagnant = apparitions_pos1 / len(simulations)
            
            if positions:
                position_moyenne = np.mean(positions)
                score_pondere_total = sum(scores_ponderes)
            else:
                position_moyenne = None
                score_pondere_total = 0
            
            stats[numero] = {
                'numero': numero,
                'nom': nom,
                'confiance_mc': round(confiance_mc, 3),
                'prob_gagnant_mc': round(prob_gagnant, 3),
                'apparitions_top5': apparitions_top5,
                'apparitions_pos1': apparitions_pos1,
                'position_moyenne': round(position_moyenne, 2) if position_moyenne else None,
                'score_pondere': score_pondere_total
            }
        
        return stats
    
    def build_consensus(
        self,
        statistiques: Dict[int, Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Construit consensus Top 5 depuis statistiques
        
        Args:
            statistiques: Stats par cheval depuis simulations
            
        Returns:
            Liste Top 5 ordonné par score pondéré
        """
        
        # Trier par score_pondere décroissant
        chevaux_tries = sorted(
            statistiques.values(),
            key=lambda x: x['score_pondere'],
            reverse=True
        )
        
        # Top 5
        consensus_top5 = []
        
        for i, cheval_stats in enumerate(chevaux_tries[:5], start=1):
            consensus_top5.append({
                'position': i,
                'numero': cheval_stats['numero'],
                'nom': cheval_stats['nom'],
                'confiance_mc': cheval_stats['confiance_mc'],
                'prob_gagnant_mc': cheval_stats['prob_gagnant_mc'],
                'position_moyenne': cheval_stats['position_moyenne'],
                'score_pondere': cheval_stats['score_pondere']
            })
        
        return consensus_top5


class ConsensusCalculator:
    """Calculateur consensus avancé (fréquences positionnelles)"""
    
    @staticmethod
    def calculate_positional_consensus(
        simulations: List[Dict[str, Any]],
        chevaux: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Calcule consensus par fréquences positionnelles
        
        Méthode : Pour chaque position, choisir cheval avec fréquence max
        
        Args:
            simulations: Résultats simulations
            chevaux: Liste chevaux
            
        Returns:
            Top 5 consensus ordonné
        """
        
        nb_sims = len(simulations)
        
        # Matrice fréquences : freq[cheval_num][position] = count
        freq_positions = {}
        
        for cheval in chevaux:
            num = cheval['numero']
            freq_positions[num] = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        
        # Remplir matrice
        for sim in simulations:
            for pos_idx, cheval_num in enumerate(sim['top5'], start=1):
                if cheval_num in freq_positions:
                    freq_positions[cheval_num][pos_idx] += 1
        
        # Construire consensus position par position
        consensus = []
        chevaux_deja_classes = set()
        
        for position in range(1, 6):
            # Trouver cheval max fréquence à cette position
            max_freq = 0
            cheval_retenu = None
            
            for num, freqs in freq_positions.items():
                if num in chevaux_deja_classes:
                    continue
                
                freq_pos = freqs[position]
                
                if freq_pos > max_freq:
                    max_freq = freq_pos
                    cheval_retenu = num
            
            if cheval_retenu:
                confiance = max_freq / nb_sims
                
                # Récupérer nom
                nom = next((ch['nom'] for ch in chevaux if ch['numero'] == cheval_retenu), f"Cheval {cheval_retenu}")
                
                # Fréquence apparition top 5
                freq_app_top5 = sum(
                    1 for sim in simulations if cheval_retenu in sim['top5']
                ) / nb_sims
                
                consensus.append({
                    'position': position,
                    'numero': cheval_retenu,
                    'nom': nom,
                    'freq_position': confiance,
                    'freq_apparition_top5': freq_app_top5
                })
                
                chevaux_deja_classes.add(cheval_retenu)
        
        return consensus
