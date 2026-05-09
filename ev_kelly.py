"""
Hyperion V7 - Module Financier
Calcul Expected Value (EV) et Kelly fractionné
"""

from typing import List, Dict, Any
import numpy as np

from ..utils.config import config
from ..utils.logger import logger, log_success


class EVKellyCalculator:
    """Calculateur EV et Kelly"""

    def __init__(self):
        self.bookmaker_margin = config.get('finance.ev.bookmaker_margin', 0.15)
        self.ev_threshold = config.get('finance.ev.threshold_value_bet', 0.05)
        self.kelly_fraction = config.get('finance.kelly.fraction', 0.25)
        self.max_bet_pct = config.get('finance.kelly.max_bet_pct', 0.05)
        self.capital_refs = config.get('finance.capital_references', [1000, 10000])
        self.risk_levels = config.get('finance.risk_levels', {'faible': 0.75, 'modere': 0.45})
        logger.info("✅ Calculateur EV/Kelly initialisé")

    def calculate_all(
        self,
        top5_final: List[Dict[str, Any]],
        chevaux: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Calcule EV et Kelly pour tous les chevaux du top 5"""
        logger.info("💰 Calcul Expected Value & Kelly")

        results = {}
        value_bets = []

        for cheval_consensus in top5_final:
            numero = cheval_consensus['numero']
            cheval_full = next((ch for ch in chevaux if ch['numero'] == numero), None)
            if not cheval_full:
                continue

            cote_affichee = cheval_full.get('cote')
            if not cote_affichee or cote_affichee <= 1.0:
                continue

            prob_reelle = cheval_consensus.get('meta_score', 0.0)
            prob_implicite = self._cote_to_prob(cote_affichee)
            cote_theorique = 1.0 / prob_reelle if prob_reelle > 0 else 999.0

            ev = self._calculate_ev(prob_reelle, cote_affichee)
            kelly_raw = self._calculate_kelly(prob_reelle, cote_affichee)
            kelly_fractionne = kelly_raw * self.kelly_fraction
            kelly_cappe = min(kelly_fractionne, self.max_bet_pct)

            mises = {
                f"capital_{capital}": round(capital * kelly_cappe, 0)
                for capital in self.capital_refs
            }

            risque = self._determine_risk_level(cheval_consensus.get('score_mc', 0.0))
            is_value_bet = ev > self.ev_threshold

            results[numero] = {
                'numero': numero,
                'nom': cheval_full['nom'],
                'cote_affichee': cote_affichee,
                'cote_theorique': round(cote_theorique, 2),
                'prob_reelle': round(prob_reelle, 3),
                'prob_implicite': round(prob_implicite, 3),
                'ev': round(ev, 3),
                'ev_pct': round(ev * 100, 1),
                'kelly_raw': round(kelly_raw, 4),
                'kelly_fractionne': round(kelly_fractionne, 4),
                'kelly_cappe': round(kelly_cappe, 4),
                'mises': mises,
                'risque': risque,
                'is_value_bet': is_value_bet
            }

            if is_value_bet:
                value_bets.append(numero)

        if value_bets:
            log_success(f"💎 {len(value_bets)} value bet(s) détecté(s) : {value_bets}")

        return {
            'chevaux': results,
            'value_bets': value_bets,
            'nb_value_bets': len(value_bets)
        }

    def _cote_to_prob(self, cote: float) -> float:
        return float(np.clip((1.0 / cote) * (1.0 - self.bookmaker_margin), 0, 1))

    def _calculate_ev(self, prob_reelle: float, cote: float) -> float:
        """EV = (p × (cote-1)) - (1-p)"""
        return (prob_reelle * (cote - 1.0)) - (1.0 - prob_reelle)

    def _calculate_kelly(self, prob: float, cote: float) -> float:
        """Kelly f* = (p×b - q) / b"""
        if cote <= 1.0 or prob <= 0.0:
            return 0.0
        b = cote - 1.0
        q = 1.0 - prob
        return float(np.clip((prob * b - q) / b, 0, 1))

    def _determine_risk_level(self, confiance_mc: float) -> str:
        if confiance_mc >= self.risk_levels['faible']:
            return 'FAIBLE'
        elif confiance_mc >= self.risk_levels['modere']:
            return 'MODÉRÉ'
        return 'ÉLEVÉ'

    def format_financial_summary(
        self,
        ev_kelly_data: Dict[str, Any],
        top3_only: bool = True
    ) -> str:
        """Formate résumé financier pour Telegram (HTML)"""
        chevaux = ev_kelly_data['chevaux']
        value_bets = ev_kelly_data['value_bets']

        message = "💰 <b>ANALYSE FINANCIÈRE</b>\n\n"
        limit = 3 if top3_only else 5
        chevaux_sorted = sorted(chevaux.values(), key=lambda x: x['ev'], reverse=True)

        for cheval in chevaux_sorted[:limit]:
            emoji_value = "💎" if cheval['is_value_bet'] else "📊"
            message += f"{emoji_value} <b>N°{cheval['numero']} {cheval['nom']}</b>\n"
            message += f"   Cote : {cheval['cote_affichee']:.1f} (théorique {cheval['cote_theorique']:.1f})\n"
            message += f"   EV : {cheval['ev_pct']:+.1f}%\n"
            if cheval['is_value_bet']:
                message += f"   ⚡ VALUE BET !\n"
                message += f"   Kelly : {cheval['kelly_cappe']*100:.1f}%\n"
                message += f"   Mise (1 000 FCFA) : {cheval['mises'].get('capital_1000', 0):.0f} FCFA\n"
            message += f"   Risque : {cheval['risque']}\n\n"

        if not value_bets:
            message += "ℹ️ Aucun value bet identifié.\n"

        message += "\n⚠️ <i>Le système ne recommande aucun montant de mise.</i>\n"
        return message
