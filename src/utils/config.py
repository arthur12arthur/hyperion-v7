"""Configuration Hyperion V7"""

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


# Instance globale unique
config = ConfigManager()
