"""
Hyperion V7 - Scoring Multicritère
Calcul scores base pour chaque cheval (5 dimensions)
"""

from typing import List, Dict, Any, Optional
import re
import numpy as np

from ..utils.config import config
from ..utils.logger import logger, log_success


class BaseScorer:
    """Calculateur de scores multicritères"""

    def __init__(self):
        """Initialise le scorer avec poids depuis config"""

        weights = config.get('scoring.weights', {})
        self.weight_historique = weights.get('historique', 0.35)
        self.weight_forme      = weights.get('forme_recente', 0.25)
        self.weight_terrain    = weights.get('terrain_distance', 0.20)
        self.weight_handicap   = weights.get('handicap', 0.10)
        self.weight_fraicheur  = weights.get('fraicheur', 0.10)

        total = (self.weight_historique + self.weight_forme +
                 self.weight_terrain + self.weight_handicap + self.weight_fraicheur)

        if not np.isclose(total, 1.0, atol=0.01):
            logger.warning(f"⚠️ Somme poids != 1.0 : {total:.3f}")

        self.forme_params    = config.get('scoring.forme', {})
        self.handicap_params = config.get('scoring.handicap', {})
        self.fraicheur_params = config.get('scoring.fraicheur', {})

        logger.info("✅ Scorer initialisé avec poids multicritères")

    def score_chevaux(
        self,
        chevaux: List[Dict[str, Any]],
        course_info: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Calcule scores pour tous les chevaux"""

        if not chevaux:
            return []

        logger.info(f"📊 Calcul scores pour {len(chevaux)} chevaux")

        chevaux_scores = []

        for cheval in chevaux:
            score_hist      = self._score_historique(cheval)
            score_forme     = self._score_forme_recente(cheval)
            score_terrain   = self._score_terrain_distance(cheval, course_info)
            score_handicap  = self._score_handicap(cheval)
            score_fraicheur = self._score_fraicheur(cheval)

            score_global = (
                score_hist      * self.weight_historique +
                score_forme     * self.weight_forme +
                score_terrain   * self.weight_terrain +
                score_handicap  * self.weight_handicap +
                score_fraicheur * self.weight_fraicheur
            )

            cheval_scored = cheval.copy()
            cheval_scored.update({
                'score_historique':       round(float(score_hist), 2),
                'score_forme':            round(float(score_forme), 2),
                'score_terrain_distance': round(float(score_terrain), 2),
                'score_handicap':         round(float(score_handicap), 2),
                'score_fraicheur':        round(float(score_fraicheur), 2),
                'score_global':           round(float(score_global), 2)
            })

            chevaux_scores.append(cheval_scored)

        chevaux_scores.sort(key=lambda x: x['score_global'], reverse=True)

        log_success(f"✅ Scores calculés, meilleur: {chevaux_scores[0].get('nom', '?')} ({chevaux_scores[0]['score_global']}/10)")

        return chevaux_scores

    @staticmethod
    def _to_float(val: Any) -> Optional[float]:
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            s = val.strip().replace(',', '.')
            m = re.search(r'\d+(?:\.\d+)?', s)
            if m:
                try:
                    return float(m.group(0))
                except ValueError:
                    return None
        return None

    @staticmethod
    def _to_int(val: Any) -> Optional[int]:
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            return int(val)
        if isinstance(val, str):
            digits = ''.join(ch for ch in val if ch.isdigit())
            if digits:
                try:
                    return int(digits)
                except ValueError:
                    return None
        return None

    def _score_historique(self, cheval: Dict[str, Any]) -> float:
        """Score historique basé sur cote, gains, numéro — Échelle 0-10"""

        score = 0.0

        # 1. Cote (50%)
        cote = self._to_float(cheval.get('cote'))
        if cote is not None and cote > 0:
            score_cote = 10.0 * np.exp(-0.15 * (cote - 1.5))
            score_cote = np.clip(score_cote, 0, 10)
            score += score_cote * 0.50
        else:
            score += 5.0 * 0.50

        # 2. Gains (30%)
        gains_raw = cheval.get('gains_totaux', cheval.get('gains', 0))
        gains = self._to_float(gains_raw) or 0.0
        if gains > 0:
            score_gains = 10.0 * (1 - np.exp(-gains / 100000))
            score_gains = np.clip(score_gains, 0, 10)
            score += score_gains * 0.30
        else:
            score += 3.0 * 0.30

        # 3. Numéro corde (20%) — protection None explicite
        numero = self._to_int(cheval.get('numero'))
        numero = numero if numero is not None else 10

        corde = self._to_int(cheval.get('corde'))
        corde = corde if corde is not None else numero

        if corde <= 3:
            score_corde = 8.0
        elif corde <= 6:
            score_corde = 6.0
        elif corde <= 10:
            score_corde = 4.0
        else:
            score_corde = 2.0

        score += score_corde * 0.20

        return float(np.clip(score, 0, 10))

    def _score_forme_recente(self, cheval: Dict[str, Any]) -> float:
        """Score forme récente basé sur musique — Échelle 0-10"""

        forme = cheval.get('forme')
        if not forme or not isinstance(forme, str):
            return 5.0

        positions = self._parse_forme(forme)
        if not positions:
            return 5.0

        positions_recentes = positions[:5]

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
                scores_positions.append(self.forme_params.get('position_sup_6', 2.5))

        score_base = float(np.mean(scores_positions))

        # Ajustement cote
        cote = self._to_float(cheval.get('cote'))
        if cote is not None and cote > 0:
            if score_base > 8.0 and cote > 10.0:
                score_base *= 0.90
            elif score_base < 4.0 and cote < 4.0:
                score_base *= 1.10

        # Ajustement âge — protection None
        age = self._to_int(cheval.get('age'))
        if age is not None:
            if age < 3:
                score_base *= 0.95
            elif age > 10:
                score_base *= 0.90

        # Ajustement poids — protection None
        poids = self._to_float(cheval.get('poids'))
        if poids is not None and poids > 60:
            score_base *= 0.95

        return float(np.clip(score_base, 0, 10))

    def _score_terrain_distance(
        self,
        cheval: Dict[str, Any],
        course_info: Dict[str, Any]
    ) -> float:
        """Score aptitude terrain/distance — Échelle 0-10"""

        distance = self._to_int(course_info.get('distance')) or 2400

        if distance > 2500:
            score_dist = 7.5
        elif distance > 2000:
            score_dist = 6.5
        elif distance > 1600:
            score_dist = 5.5
        else:
            score_dist = 5.0

        score = score_dist * 0.60

        # Corde — protection None
        numero = self._to_int(cheval.get('numero'))
        numero = numero if numero is not None else 10

        corde = self._to_int(cheval.get('corde'))
        corde = corde if corde is not None else numero

        if corde <= 2:
            score_corde = 8.0
        elif corde <= 5:
            score_corde = 6.5
        elif corde <= 8:
            score_corde = 5.0
        else:
            score_corde = 3.5

        score += score_corde * 0.40

        return float(np.clip(score, 0, 10))

    def _score_handicap(self, cheval: Dict[str, Any]) -> float:
        """Score handicap (poids) — Échelle 0-10"""

        poids = self._to_float(cheval.get('poids'))

        if poids is None:
            return 7.5  # Neutre si pas de poids (trot)

        poids_ref    = float(self.handicap_params.get('poids_reference', 58.0))
        penalite_kg  = float(self.handicap_params.get('penalite_par_kg', 0.4))
        ecart_poids  = poids - poids_ref

        if ecart_poids <= 0:
            score = 7.5 + abs(ecart_poids) * 0.2
        else:
            score = 7.5 - ecart_poids * penalite_kg

        return float(np.clip(score, 0, 10))

    def _score_fraicheur(self, cheval: Dict[str, Any]) -> float:
        """Score fraîcheur (âge optimal) — Échelle 0-10"""

        age = self._to_int(cheval.get('age'))

        if age is None:
            return 6.5  # Neutre

        age_min      = self.fraicheur_params.get('age_ideal_min', 4)
        age_max      = self.fraicheur_params.get('age_ideal_max', 6)
        score_ideal  = self.fraicheur_params.get('score_ideal', 7.5)
        score_3ans   = self.fraicheur_params.get('score_3_ans', 6.5)
        score_7ans   = self.fraicheur_params.get('score_7_ans', 6.0)
        degressif    = self.fraicheur_params.get('degressif_apres_7', 0.5)

        if age_min <= age <= age_max:
            return score_ideal
        elif age == 3:
            return score_3ans
        elif age == 7:
            return score_7ans
        elif age > 7:
            ans_surplus = age - 7
            score = score_7ans - (ans_surplus * degressif)
            return max(score, 2.0)
        else:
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
        
