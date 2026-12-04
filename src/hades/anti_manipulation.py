"""
Hyperion V7 - Module HADES
Détection anti-manipulation et signaux d'alerte
"""

from typing import List, Dict, Any, Tuple
from datetime import datetime

from ..utils.config import config
from ..utils.logger import logger, log_warning


class HADESModule:
    """Module anti-manipulation HADES"""
    
    def __init__(self):
        """Initialise HADES"""
        
        self.enabled = config.get('hades.enabled', True)
        
        # Seuils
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
        
        Args:
            chevaux: Liste chevaux avec cotes
            consensus_mc: Consensus Monte Carlo
            external_aggregation: Agrégation externe
            
        Returns:
            Dict {
                'niveau_global': 'green'|'yellow'|'red',
                'signaux': [...],
                'chevaux_suspects': [...]
            }
        """
        
        if not self.enabled:
            return {
                'niveau_global': 'green',
                'signaux': [],
                'chevaux_suspects': []
            }
        
        logger.info("🔍 Analyse HADES en cours...")
        
        signaux = []
        chevaux_suspects = []
        
        # 1. Détection écarts cotes
        signaux_cotes = self._detect_cote_deviations(chevaux, consensus_mc)
        signaux.extend(signaux_cotes)
        
        # 2. Détection favoris artificiels
        signaux_favoris = self._detect_artificial_favorites(
            chevaux,
            consensus_mc,
            external_aggregation
        )
        signaux.extend(signaux_favoris)
        
        # 3. TODO : Mouvements temporels (nécessite scraping temps réel)
        # signaux_temporal = self._detect_temporal_movements(...)
        
        # Déterminer niveau global
        niveau_global = self._determine_global_level(signaux)
        
        # Extraire chevaux suspects
        for signal in signaux:
            if signal['niveau'] in ['yellow', 'red']:
                chevaux_suspects.append(signal['cheval_numero'])
        
        chevaux_suspects = list(set(chevaux_suspects))  # Unique
        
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
        """
        Détecte écarts cote affichée vs cote théorique
        
        Returns:
            Liste signaux
        """
        
        signaux = []
        
        for cheval in chevaux:
            numero = cheval['numero']
            nom = cheval['nom']
            cote_affichee = cheval.get('cote')
            cote_theorique = cheval.get('cote_theorique')

            try:
                cote_affichee = float(cote_affichee) if cote_affichee is not None else None
                cote_theorique = float(cote_theorique) if cote_theorique is not None else None
            except (TypeError, ValueError):
                continue

            if not cote_affichee or not cote_theorique:
                continue
            
            # Calculer écart
            if cote_theorique > 0:
                ecart_pct = abs(cote_affichee - cote_theorique) / cote_theorique
            else:
                ecart_pct = 0
            
            # Détection
            if ecart_pct > self.cote_deviation_threshold:
                # Déterminer direction
                if cote_affichee > cote_theorique:
                    direction = "surévalué par marché (opportunité possible)"
                    niveau = 'yellow'
                else:
                    direction = "sous-évalué par marché"
                    niveau = 'yellow'
                
                # Signal rouge si écart > 50%
                if ecart_pct > 0.50:
                    niveau = 'red'
                
                signaux.append({
                    'type': 'ECART_COTE',
                    'niveau': niveau,
                    'cheval_numero': numero,
                    'cheval_nom': nom,
                    'message': (
                        f"N°{numero} {nom} : Écart cote {ecart_pct*100:.0f}% "
                        f"(affichée {cote_affichee:.1f}, théorique {cote_theorique:.1f}) - {direction}"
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
        """
        Détecte favoris artificiels
        
        Un cheval est suspect si :
        - Probabilité interne faible (<10%)
        - Mais présent dans >50% sources externes
        
        Returns:
            Liste signaux
        """
        
        signaux = []
        
        external_stats = external_aggregation.get('chevaux_stats', {})
        
        for cheval in chevaux:
            numero = cheval['numero']
            nom = cheval['nom']
            
            # Probabilité interne
            prob_internal = 0.0
            for ch_mc in consensus_mc:
                if ch_mc['numero'] == numero:
                    prob_internal = ch_mc.get('prob_gagnant_mc', 0.0)
                    break
            
            # Fréquence externe
            freq_external = 0.0
            if numero in external_stats:
                freq_external = external_stats[numero].get('external_frequency', 0.0)
            
            # Détection
            if prob_internal < self.artificial_favorite_prob_max and freq_external > self.artificial_favorite_freq_min:
                signaux.append({
                    'type': 'FAVORI_ARTIFICIEL',
                    'niveau': 'yellow',
                    'cheval_numero': numero,
                    'cheval_nom': nom,
                    'message': (
                        f"N°{numero} {nom} : Hype artificielle possible - "
                        f"Prob. interne {prob_internal*100:.0f}% mais {freq_external*100:.0f}% sources externes"
                    ),
                    'prob_internal': round(prob_internal, 3),
                    'freq_external': round(freq_external, 3)
                })
        
        return signaux
    
    def _determine_global_level(self, signaux: List[Dict[str, Any]]) -> str:
        """
        Détermine niveau alerte global
        
        Args:
            signaux: Liste signaux détectés
            
        Returns:
            'green', 'yellow', ou 'red'
        """
        
        if not signaux:
            return 'green'
        
        # Compter par niveau
        nb_red = sum(1 for s in signaux if s['niveau'] == 'red')
        nb_yellow = sum(1 for s in signaux if s['niveau'] == 'yellow')
        
        # Règles escalade
        if nb_red >= 2:
            return 'red'
        elif nb_red >= 1:
            return 'red'
        elif nb_yellow >= 3:
            return 'yellow'
        elif nb_yellow >= 1:
            return 'yellow'
        
        return 'green'
    
    def format_alert_message(self, hades_result: Dict[str, Any]) -> str:
        """
        Formate message alerte pour Telegram
        
        Args:
            hades_result: Résultat analyse HADES
            
        Returns:
            Message formaté
        """
        
        niveau = hades_result['niveau_global']
        signaux = hades_result['signaux']
        
        # Émoji selon niveau
        if niveau == 'green':
            emoji = '🟢'
            texte_niveau = 'NORMAL'
        elif niveau == 'yellow':
            emoji = '🟡'
            texte_niveau = 'PRUDENCE'
        else:
            emoji = '🔴'
            texte_niveau = 'FORTE SUSPICION'
        
        message = f"{emoji} **HADES : {texte_niveau}**\n\n"
        
        if not signaux:
            message += "Aucune anomalie détectée.\n"
        else:
            message += f"**{len(signaux)} signal(aux) détecté(s) :**\n\n"
            
            # Limiter à 3 signaux les plus critiques
            signaux_sorted = sorted(signaux, key=lambda x: 0 if x['niveau']=='red' else 1 if x['niveau']=='yellow' else 2)
            
            for i, signal in enumerate(signaux_sorted[:3], 1):
                niveau_emoji = '🔴' if signal['niveau'] == 'red' else '🟡'
                message += f"{niveau_emoji} **Signal {i}** : {signal['message']}\n"
            
            if len(signaux) > 3:
                message += f"\n... et {len(signaux)-3} autre(s) signal(aux)\n"
        
        return message
