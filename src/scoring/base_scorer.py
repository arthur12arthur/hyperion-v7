"""
Hyperion V7 - Scoring Multicritère
Calcul scores base pour chaque cheval (5 dimensions)
"""

from typing import List, Dict, Any
import numpy as np

from ..utils.config import config
from ..utils.logger import logger, log_success


class BaseScorer:
    """Calculateur de scores multicritères"""
    
    def __init__(self):
        """Initialise le scorer avec poids depuis config"""
        
        # Charger poids depuis config
        weights = config.get('scoring.weights', {})
        self.weight_historique = weights.get('historique', 0.35)
        self.weight_forme = weights.get('forme_recente', 0.25)
        self.weight_terrain = weights.get('terrain_distance', 0.20)
        self.weight_handicap = weights.get('handicap', 0.10)
        self.weight_fraicheur = weights.get('fraicheur', 0.10)
        
        # Vérifier somme = 1.0
        total = (self.weight_historique + self.weight_forme + 
                self.weight_terrain + self.weight_handicap + self.weight_fraicheur)
        
        if not np.isclose(total, 1.0, atol=0.01):
            logger.warning(f"⚠️ Somme poids != 1.0 : {total:.3f}")
        
        # Paramètres forme
        self.forme_params = config.get('scoring.forme', {})
        
        # Paramètres handicap
        self.handicap_params = config.get('scoring.handicap', {})
        
        # Paramètres fraîcheur
        self.fraicheur_params = config.get('scoring.fraicheur', {})
        
        logger.info("✅ Scorer initialisé avec poids multicritères")
    
    def score_chevaux(
        self,
        chevaux: List[Dict[str, Any]],
        course_info: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Calcule scores pour tous les chevaux
        
        Args:
            chevaux: Liste chevaux à scorer
            course_info: Infos course (distance, terrain, etc.)
            
        Returns:
            Liste chevaux avec scores ajoutés
        """
        
        logger.info(f"📊 Calcul scores pour {len(chevaux)} chevaux")
        
        chevaux_scores = []
        
        for cheval in chevaux:
            # Calculer 5 scores
            score_hist = self._score_historique(cheval)
            score_forme = self._score_forme_recente(cheval)
            score_terrain = self._score_terrain_distance(cheval, course_info)
            score_handicap = self._score_handicap(cheval)
            score_fraicheur = self._score_fraicheur(cheval)
            
            # Score global (moyenne pondérée)
            score_global = (
                score_hist * self.weight_historique +
                score_forme * self.weight_forme +
                score_terrain * self.weight_terrain +
                score_handicap * self.weight_handicap +
                score_fraicheur * self.weight_fraicheur
            )
            
            # Normaliser sur 10
            score_global_norm = score_global  # Déjà sur 10
            
            # Ajouter scores au cheval
            cheval_scored = cheval.copy()
            cheval_scored.update({
                'score_historique': round(score_hist, 2),
                'score_forme': round(score_forme, 2),
                'score_terrain_distance': round(score_terrain, 2),
                'score_handicap': round(score_handicap, 2),
                'score_fraicheur': round(score_fraicheur, 2),
                'score_global': round(score_global_norm, 2)
            })
            
            chevaux_scores.append(cheval_scored)
        
        # Trier par score global décroissant
        chevaux_scores.sort(key=lambda x: x['score_global'], reverse=True)
        
        log_success(f"✅ Scores calculés, meilleur: {chevaux_scores[0]['nom']} ({chevaux_scores[0]['score_global']}/10)")
        
        return chevaux_scores
    
    def _score_historique(self, cheval: Dict[str, Any]) -> float:
        """
        Score historique basé sur cote, gains, numéro
        
        Échelle : 0-10
        
        Composantes :
        - Cote (inverse exponentiel) : 50%
        - Gains totaux : 30%
        - Numéro de corde (petits avantagés) : 20%
        """
        
        score = 0.0
        
        # 1. Cote (50% du score historique)
        cote = cheval.get('cote')
        if cote:
            # Formule inverse exponentielle
            # Cote 2 → ~9/10, Cote 5 → ~6/10, Cote 10 → ~4/10, Cote 20+ → ~2/10
            score_cote = 10.0 * np.exp(-0.15 * (cote - 1.5))
            score_cote = np.clip(score_cote, 0, 10)
            score += score_cote * 0.50
        else:
            # Pas de cote = score neutre
            score += 5.0 * 0.50
        
        # 2. Gains (30%)
        gains = cheval.get('gains_totaux', 0) or 0
        
        if gains > 0:
            # Échelle logarithmique
            # 10k → 3/10, 50k → 5/10, 100k → 6.5/10, 500k+ → 9/10
            score_gains = 10.0 * (1 - np.exp(-gains / 100000))
            score_gains = np.clip(score_gains, 0, 10)
            score += score_gains * 0.30
        else:
            score += 3.0 * 0.30  # Score faible si pas de gains
        
        # 3. Numéro corde (20%)
        numero = cheval.get('numero', 10)
        corde = cheval.get('corde', numero)
        
        # Petits numéros avantagés (positions intérieures)
        # Corde 1-3 → 8/10, Corde 4-6 → 6/10, Corde 7-10 → 4/10, Corde 10+ → 2/10
        if corde <= 3:
            score_corde = 8.0
        elif corde <= 6:
            score_corde = 6.0
        elif corde <= 10:
            score_corde = 4.0
        else:
            score_corde = 2.0
        
        score += score_corde * 0.20
        
        return np.clip(score, 0, 10)
    
    def _score_forme_recente(self, cheval: Dict[str, Any]) -> float:
        """
        Score forme récente basé sur musique
        
        Échelle : 0-10
        
        Conversion positions :
        1 → 10, 2 → 8.5, 3 → 7, 4 → 5.5, 5 → 4, 6 → 2.5, >6 → 2.5
        
        Ajustements :
        - Cote : bonus/malus selon cohérence
        - Âge : jeunes/vieux pénalisés
        - Poids : malus si lourd
        """
        
        forme = cheval.get('forme', '')
        if not forme:
            return 5.0  # Neutre si pas de forme
        
        # Parser positions
        positions = self._parse_forme(forme)
        if not positions:
            return 5.0
        
        # Prendre 5 dernières
        positions_recentes = positions[:5]
        
        # Convertir en scores
        scores_positions = []
        for pos in positions_recentes:
            if pos == 1:
                scores_positions.append(self.forme_params.get('position_1', 10.0))
            elif pos == 2:
                scores_positions.append(self.forme_params.get('position_2', 8.5))
            elif pos == 3:
                scores_positions.append(self.forme_params.get('position_3', 7.0))
            elif pos == 4:
                scores_positions.append(self.forme_params.get('position_4', 5.5))
            elif pos == 5:
                scores_positions.append(self.forme_params.get('position_5', 4.0))
            elif pos == 6:
                scores_positions.append(self.forme_params.get('position_6', 2.5))
            else:
                # Position > 6 ou abandon (99)
                scores_positions.append(self.forme_params.get('position_sup_6', 2.5))
        
        # Moyenne scores
        score_base = np.mean(scores_positions)
        
        # Ajustement cote (cohérence forme/cote)
        cote = cheval.get('cote')
        if cote:
            # Si forme excellente (>8) mais cote élevée (>10) → suspect, réduire
            if score_base > 8.0 and cote > 10.0:
                score_base *= 0.90
            # Si forme mauvaise (<4) mais cote faible (<4) → surprise possible, augmenter
            elif score_base < 4.0 and cote < 4.0:
                score_base *= 1.10
        
        # Ajustement âge
        age = cheval.get('age')
        if age:
            if age < 3:
                score_base *= 0.95  # Jeune inexpérimenté
            elif age > 10:
                score_base *= 0.90  # Vieux, déclin
        
        # Ajustement poids (si applicable)
        poids = cheval.get('poids')
        if poids and poids > 60:
            score_base *= 0.95  # Poids lourd pénalisé
        
        return np.clip(score_base, 0, 10)
    
    def _score_terrain_distance(
        self,
        cheval: Dict[str, Any],
        course_info: Dict[str, Any]
    ) -> float:
        """
        Score aptitude terrain/distance
        
        Échelle : 0-10
        
        Composantes :
        - Distance course (longue = bonus) : 60%
        - Numéro corde (proximité rail) : 40%
        """
        
        score = 5.0  # Base neutre
        
        # Distance
        distance = course_info.get('distance', 2400)
        
        # Courses longues (>2500m) favorisent endurance
        if distance > 2500:
            score_dist = 7.5
        elif distance > 2000:
            score_dist = 6.5
        elif distance > 1600:
            score_dist = 5.5
        else:
            score_dist = 5.0
        
        score = score_dist * 0.60
        
        # Corde (proximité rail)
        corde = cheval.get('corde', cheval.get('numero', 10))
        
        if corde <= 2:
            score_corde = 8.0
        elif corde <= 5:
            score_corde = 6.5
        elif corde <= 8:
            score_corde = 5.0
        else:
            score_corde = 3.5
        
        score += score_corde * 0.40
        
        return np.clip(score, 0, 10)
    
    def _score_handicap(self, cheval: Dict[str, Any]) -> float:
        """
        Score handicap (poids)
        
        Échelle : 0-10
        
        Pénalité : -0.4 point par kg au-dessus de 58kg
        Score de base : 7.5/10
        """
        
        poids = cheval.get('poids')
        
        if not poids:
            return 7.5  # Neutre si pas de poids (trot)
        
        poids_ref = self.handicap_params.get('poids_reference', 58.0)
        penalite_kg = self.handicap_params.get('penalite_par_kg', 0.4)
        
        ecart_poids = poids - poids_ref
        
        if ecart_poids <= 0:
            # Léger = bonus
            score = 7.5 + abs(ecart_poids) * 0.2
        else:
            # Lourd = pénalité
            score = 7.5 - ecart_poids * penalite_kg
        
        return np.clip(score, 0, 10)
    
    def _score_fraicheur(self, cheval: Dict[str, Any]) -> float:
        """
        Score fraîcheur (âge optimal)
        
        Échelle : 0-10
        
        Âge idéal : 4-6 ans → 7.5/10
        3 ans → 6.5/10
        7 ans → 6.0/10
        8+ ans → dégressif (-0.5 par an)
        """
        
        age = cheval.get('age')
        
        if not age:
            return 6.5  # Neutre
        
        age_min = self.fraicheur_params.get('age_ideal_min', 4)
        age_max = self.fraicheur_params.get('age_ideal_max', 6)
        score_ideal = self.fraicheur_params.get('score_ideal', 7.5)
        score_3ans = self.fraicheur_params.get('score_3_ans', 6.5)
        score_7ans = self.fraicheur_params.get('score_7_ans', 6.0)
        degressif = self.fraicheur_params.get('degressif_apres_7', 0.5)
        
        if age_min <= age <= age_max:
            return score_ideal
        elif age == 3:
            return score_3ans
        elif age == 7:
            return score_7ans
        elif age > 7:
            # Dégressif
            ans_surplus = age - 7
            score = score_7ans - (ans_surplus * degressif)
            return max(score, 2.0)
        else:
            # < 3 ans (très rare)
            return 5.0
    
    def _parse_forme(self, forme: str) -> List[int]:
        """Parse forme en liste positions"""
        positions = []
        
        forme = forme.replace('p', ' ').replace('P', ' ')
        forme = forme.replace('a', ' 99 ').replace('A', ' 99 ')
        forme = forme.replace('d', ' 99 ').replace('D', ' 99 ')
        forme = forme.replace('t', ' 99 ').replace('T', ' 99 ')
        
        for token in forme.split():
            try:
                positions.append(int(token))
            except ValueError:
                continue
        
        return positions
