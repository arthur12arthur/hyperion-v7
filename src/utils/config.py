"""Configuration Hyperion V7"""
import os

class ConfigManager:
    """Gestionnaire de configuration centralisé"""
    
    def __init__(self):
        self._config = {
            'pipeline': {
                'max_courses_par_jour': 20,
                'use_external_consensus': True,
                'generate_rapport_gemini': True,
            },
            'api': {
                'gemini_enabled': True,
                'timeout': 30,
            },
            'database': {
                'path': 'data/hyperion_v7.db',
            },
            'telegram': {
                'enabled': True,
            },
            'filter': {
                'min_chevaux_retenus': 5,
                'force_keep_top_by_cote': 5,
            },
            'scoring': {
                'weights': {
                    'historique': 0.35,
                    'forme_recente': 0.25,
                    'terrain_distance': 0.20,
                    'handicap': 0.10,
                    'fraicheur': 0.10,
                }
            },
            'monte_carlo': {
                'nb_simulations': 10000,
            },
            'gemini': {
                'model': 'gemini-1.5-flash',
                'max_tokens': 512,
                'temperature': 0.4,
            },
            'meta_fusion': {
                'weight_internal': 0.5,
                'weight_external': 0.5,
                'threshold_robuste': 0.80,
            },
            'hades': {
                'enabled': True,
            },
            'finance': {
                'kelly': {
                    'fraction': 0.25,
                    'max_bet_pct': 0.05,
                },
                'capital_references': [1000, 10000],
            }
        }
    
    def get(self, key: str, default=None):
        """Récupère une valeur de configuration avec support de clés imbriquées (ex: 'pipeline.max_courses_par_jour')"""
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
                if value is None:
                    return default
            else:
                return default
        return value
    
    def set(self, key: str, value):
        """Définit une valeur de configuration"""
        keys = key.split('.')
        config = self._config
        for k in keys[:-1]:
            if k not in config:
                config[k] = {}
            config = config[k]
        config[keys[-1]] = value
    
    def get_all(self):
        """Retourne toute la configuration"""
        return self._config
    
    def get_path(self, *parts):
        """
        Construit un chemin absolu depuis la racine du projet
        
        Args:
            *parts: Parties du chemin (ex: 'logs', 'hyperion.log')
        
        Returns:
            Chemin absolu
        """
        # Racine = 3 niveaux au-dessus de ce fichier (config.py est dans src/utils/)
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return os.path.join(root, *parts)
    
    def get_env(self, key: str, default=None):
        """
        Récupère une variable d'environnement
        
        Args:
            key: Nom de la variable (ex: 'GEMINI_API_KEY')
            default: Valeur par défaut si absente
        
        Returns:
            Valeur de la variable ou default
        """
        return os.environ.get(key, default)

# Instance globale unique
config = ConfigManager()
