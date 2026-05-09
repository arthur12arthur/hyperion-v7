"""
Hyperion V7 - Module HADES
Détection anti-manipulation et signaux d'alerte
"""

from typing import List, Dict, Any
from datetime import datetime

from ..utils.config import config
from ..utils.logger import logger, log_warning


class HADESModule:
    """Module anti-manipulation HADES"""

    def __init__(self):
        self.enabled = config.get('hades.enabled', True)
        self.cote_deviation_threshold = config.get('hades.cote_deviation.threshold_pct', 0.20)
        self.artificial_favorite_prob_max = config.get('hades.artificial_favorite.prob_internal_max', 0.10)
        self.artificial_favorite_freq_min = config.get('hades.artificial_favorite.freq_external_min', 0.50)
        logger.info(f"✅ HADES initialisé (actif: {self.enabled})")

    def analyze(
        self,
        chevaux: List[Dict[str, Any]],
        consensus_mc: List[Dict[str, Any]],
        external_aggregation: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Analyse complète anti-manipulation

        Returns:
            Dict {
                'niveau_global': 'green'|'yellow'|'red',
                'signaux': [...],
                'chevaux_suspects': [...]
            }
        """
        if not self.enabled:
            return {'niveau_global': 'green', 'signaux': [], 'chevaux_suspects': []}

        logger.info("🔍 Analyse HADES en cours...")

        signaux = []

        signaux.extend(self._detect_cote_deviations(chevaux, consensus_mc))
        signaux.extend(self._detect_artificial_favorites(chevaux, consensus_mc, external_aggregation))

        niveau_global = self._determine_global_level(signaux)

        chevaux_suspects = list(set(
            s['cheval_numero'] for s in signaux if s['niveau'] in ['yellow', 'red']
        ))

        if niveau_global != 'green':
            log_warning(f"⚠️ HADES : Niveau {niveau_global.upper()} ({len(signaux)} signaux)")
        else:
            logger.info("✅ HADES : Aucune anomalie détectée")

        return {
            'niveau_global': niveau_global,
            'signaux': signaux,
            'chevaux_suspects': chevaux_suspects,
            'nb_signaux': len(signaux)
        }

    def _detect_cote_deviations(
        self,
        chevaux: List[Dict[str, Any]],
        consensus_mc: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        signaux = []
        for cheval in chevaux:
            numero = cheval['numero']
            cote_affichee = cheval.get('cote')
            cote_theorique = cheval.get('cote_theorique')

            if not cote_affichee or not cote_theorique or cote_theorique <= 0:
                continue

            ecart_pct = abs(cote_affichee - cote_theorique) / cote_theorique

            if ecart_pct > self.cote_deviation_threshold:
                direction = "surévalué" if cote_affichee > cote_theorique else "sous-évalué"
                niveau = 'red' if ecart_pct > 0.50 else 'yellow'

                signaux.append({
                    'type': 'ECART_COTE',
                    'niveau': niveau,
                    'cheval_numero': numero,
                    'cheval_nom': cheval['nom'],
                    'message': (
                        f"N°{numero} {cheval['nom']} : Écart cote {ecart_pct*100:.0f}% "
                        f"(affichée {cote_affichee:.1f}, théorique {cote_theorique:.1f}) — {direction}"
                    ),
                    'cote_affichee': cote_affichee,
                    'cote_theorique': cote_theorique,
                    'ecart_pct': round(ecart_pct, 3)
                })
        return signaux

    def _detect_artificial_favorites(
        self,
        chevaux: List[Dict[str, Any]],
        consensus_mc: List[Dict[str, Any]],
        external_aggregation: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        signaux = []
        external_stats = external_aggregation.get('chevaux_stats', {})

        for cheval in chevaux:
            numero = cheval['numero']
            prob_internal = next(
                (ch.get('prob_gagnant_mc', 0.0) for ch in consensus_mc if ch['numero'] == numero),
                0.0
            )
            freq_external = external_stats.get(numero, {}).get('external_frequency', 0.0)

            if prob_internal < self.artificial_favorite_prob_max and freq_external > self.artificial_favorite_freq_min:
                signaux.append({
                    'type': 'FAVORI_ARTIFICIEL',
                    'niveau': 'yellow',
                    'cheval_numero': numero,
                    'cheval_nom': cheval['nom'],
                    'message': (
                        f"N°{numero} {cheval['nom']} : Hype artificielle possible — "
                        f"Prob. interne {prob_internal*100:.0f}% mais {freq_external*100:.0f}% sources externes"
                    ),
                    'prob_internal': round(prob_internal, 3),
                    'freq_external': round(freq_external, 3)
                })
        return signaux

    def _determine_global_level(self, signaux: List[Dict[str, Any]]) -> str:
        if not signaux:
            return 'green'
        nb_red = sum(1 for s in signaux if s['niveau'] == 'red')
        nb_yellow = sum(1 for s in signaux if s['niveau'] == 'yellow')
        if nb_red >= 1:
            return 'red'
        if nb_yellow >= 1:
            return 'yellow'
        return 'green'

    def format_alert_message(self, hades_result: Dict[str, Any]) -> str:
        """Formate message alerte pour Telegram"""
        niveau = hades_result['niveau_global']
        signaux = hades_result['signaux']

        emojis = {'green': '🟢', 'yellow': '🟡', 'red': '🔴'}
        textes = {'green': 'NORMAL', 'yellow': 'PRUDENCE', 'red': 'FORTE SUSPICION'}

        message = f"{emojis[niveau]} <b>HADES : {textes[niveau]}</b>\n\n"

        if not signaux:
            message += "Aucune anomalie détectée.\n"
        else:
            message += f"<b>{len(signaux)} signal(aux) détecté(s) :</b>\n\n"
            signaux_sorted = sorted(signaux, key=lambda x: 0 if x['niveau'] == 'red' else 1)
            for i, signal in enumerate(signaux_sorted[:3], 1):
                e = '🔴' if signal['niveau'] == 'red' else '🟡'
                message += f"{e} <b>Signal {i}</b> : {signal['message']}\n"
            if len(signaux) > 3:
                message += f"\n... et {len(signaux)-3} autre(s) signal(aux)\n"

        return message
