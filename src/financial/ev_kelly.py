"""
Hyperion V7 - Module Financier
Calcul Expected Value (EV) et Kelly fractionné
"""

import html
from typing import List, Dict, Any
import numpy as np

from ..utils.config import config
from ..utils.logger import logger, log_success


class EVKellyCalculator:
    """Calculateur EV et Kelly"""
    
    def __init__(self):
        """Initialise le calculateur"""
        
        # Paramètres EV
        self.bookmaker_margin = config.get('finance.ev.bookmaker_margin', 0.15)
        self.ev_threshold = config.get('finance.ev.threshold_value_bet', 0.05)
        
        # Paramètres Kelly
        self.kelly_fraction = config.get('finance.kelly.fraction', 0.25)
        self.max_bet_pct = config.get('finance.kelly.max_bet_pct', 0.05)
        
        # Capitaux référence
        self.capital_refs = config.get('finance.capital_references', [1000, 10000])
        
        # Niveaux risque
        self.risk_levels = config.get('finance.risk_levels', {
            'faible': 0.75,
            'modere': 0.45
        })
        
        logger.info("✅ Calculateur EV/Kelly initialisé")
    
    def calculate_all(
        self,
        top5_final: List[Dict[str, Any]],
        chevaux: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Calcule EV et Kelly pour tous les chevaux
        
        Args:
            top5_final: Top 5 méta-consensus
            chevaux: Liste complète chevaux avec cotes
            
        Returns:
            Dict résultats financiers
        """
        
        logger.info("💰 Calcul Expected Value & Kelly")
        
        results = {}
        value_bets = []
        
        for cheval_consensus in top5_final:
            numero = cheval_consensus['numero']
            
            # Récupérer données complètes
            cheval_full = next((ch for ch in chevaux if ch['numero'] == numero), None)
            
            if not cheval_full:
                continue
            
            cote_affichee = cheval_full.get('cote')
            try:
                cote_affichee = float(cote_affichee) if cote_affichee is not None else None
            except (TypeError, ValueError):
                cote_affichee = None

            if not cote_affichee or cote_affichee <= 1.0:
                continue
            
            # Probabilité réelle (depuis méta-score)
            prob_reelle = cheval_consensus.get('meta_score', 0.0)
            
            # Probabilité implicite (depuis cote)
            prob_implicite = self._cote_to_prob(cote_affichee)
            
            # Cote théorique
            cote_theorique = 1.0 / prob_reelle if prob_reelle > 0 else 999.0
            
            # Expected Value
            ev = self._calculate_ev(prob_reelle, cote_affichee)
            ev_pct = ev * 100
            
            # Kelly
            kelly_raw = self._calculate_kelly(prob_reelle, cote_affichee)
            kelly_fractionne = kelly_raw * self.kelly_fraction
            kelly_cappe = min(kelly_fractionne, self.max_bet_pct)
            
            # Mises conseillées
            mises = {}
            for capital in self.capital_refs:
                mise = capital * kelly_cappe
                mises[f"capital_{capital}"] = round(mise, 0)
            
            # Niveau risque
            confiance_mc = cheval_consensus.get('score_mc', 0.0)
            risque = self._determine_risk_level(confiance_mc)
            
            # Value bet ?
            is_value_bet = ev > self.ev_threshold
            
            results[numero] = {
                'numero': numero,
                'nom': cheval_full['nom'],
                'cote_affichee': cote_affichee,
                'cote_theorique': round(cote_theorique, 2),
                'prob_reelle': round(prob_reelle, 3),
                'prob_implicite': round(prob_implicite, 3),
                'ev': round(ev, 3),
                'ev_pct': round(ev_pct, 1),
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
        """
        Convertit cote en probabilité implicite
        
        Formule : prob = 1 / cote * (1 - marge_bookmaker)
        """
        prob = (1.0 / cote) * (1.0 - self.bookmaker_margin)
        return np.clip(prob, 0, 1)
    
    def _calculate_ev(self, prob_reelle: float, cote: float) -> float:
        """
        Calcule Expected Value
        
        Formule : EV = (prob_réelle × (cote - 1)) - (1 - prob_réelle)
        
        Returns:
            EV (positif = value bet)
        """
        ev = (prob_reelle * (cote - 1.0)) - (1.0 - prob_reelle)
        return ev
    
    def _calculate_kelly(self, prob: float, cote: float) -> float:
        """
        Calcule Kelly brut
        
        Formule : f* = (p × b - q) / b
        où b = cote - 1, p = prob, q = 1-p
        
        Returns:
            Fraction Kelly (0-1)
        """
        if cote <= 1.0 or prob <= 0.0:
            return 0.0
        
        b = cote - 1.0
        q = 1.0 - prob
        
        kelly = (prob * b - q) / b
        
        # Limiter à [0, 1]
        return np.clip(kelly, 0, 1)
    
    def _determine_risk_level(self, confiance_mc: float) -> str:
        """
        Détermine niveau risque
        
        Args:
            confiance_mc: Confiance Monte Carlo
            
        Returns:
            'FAIBLE', 'MODÉRÉ', ou 'ÉLEVÉ'
        """
        
        if confiance_mc >= self.risk_levels['faible']:
            return 'FAIBLE'
        elif confiance_mc >= self.risk_levels['modere']:
            return 'MODÉRÉ'
        else:
            return 'ÉLEVÉ'
    
    def format_financial_summary(
        self,
        ev_kelly_data: Dict[str, Any],
        top3_only: bool = True
    ) -> str:
        """
        Formate résumé financier pour Telegram
        
        Args:
            ev_kelly_data: Résultats EV/Kelly
            top3_only: Afficher seulement top 3
            
        Returns:
            Message formaté
        """
        
        chevaux = ev_kelly_data.get('chevaux', {})
        value_bets = ev_kelly_data.get('value_bets', [])

        message = "💰 <b>ANALYSE FINANCIÈRE</b>\n\n"

        # Top 3 (ou top 5)
        limit = 3 if top3_only else 5
        chevaux_sorted = sorted(chevaux.values(), key=lambda x: x['ev'], reverse=True)

        for i, cheval in enumerate(chevaux_sorted[:limit], 1):
            emoji_value = "💎" if cheval['is_value_bet'] else "📊"
            nom_safe = html.escape(str(cheval.get('nom', '?')))

            message += f"{emoji_value} <b>N°{cheval['numero']} {nom_safe}</b>\n"
            message += f"   Cote : {cheval['cote_affichee']:.1f} (théorique {cheval['cote_theorique']:.1f})\n"
            message += f"   EV : {cheval['ev_pct']:+.1f}%\n"

            if cheval['is_value_bet']:
                message += f"   ⚡ VALUE BET détecté !\n"
                message += f"   Kelly : {cheval['kelly_cappe']*100:.1f}%\n"
                message += f"   Mise (1000) : {cheval['mises']['capital_1000']:.0f} FCFA\n"

            message += f"   Risque : {cheval['risque']}\n\n"

        if not value_bets:
            message += "ℹ️ Aucun value bet identifié.\n"

        message += "\n⚠️ <b>AUCUN MONTANT DE MISE N'EST RECOMMANDÉ PAR LE SYSTÈME</b>\n"

        return message
