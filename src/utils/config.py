"""Configuration Hyperion V7"""
import os
import yaml
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


class ConfigManager:
    """Gestionnaire de configuration centralisé"""

    def __init__(self):
        # Charger .env s'il existe à la racine ou dans config/
        root = Path(__file__).parent.parent.parent
        if load_dotenv is not None:
            for env_file in (root / '.env', root / 'config' / '.env', root / 'config' / 'secrets.env'):
                if env_file.exists():
                    load_dotenv(env_file, override=False)
                    break

        # Valeurs par défaut (si config.yaml absent)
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
                'sqlite': {
                    'path': 'data/hyperion_v7.db',
                    'echo': False,
                },
                'backup': {
                    'enabled': True,
                    'firebase_enabled': False,
                    'local_backup_dir': 'data/backups',
                    'retention_days': 90,
                }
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
                'variance_std': 0.3,
                'deterministic': True,
            },
            'gemini': {
                'model':       'gemini-3.5-flash-lite',
                'model_vision': 'gemini-3.5-flash-lite',
                'model_text':   'gemini-3.5-flash-lite',
                'max_tokens':  512,
                'temperature': 0.4,
                'extraction': {
                    'temperature': 0.1,
                    'max_output_tokens': 16000,
                },
                'report': {
                    'temperature': 0.7,
                    'max_output_tokens': 4000,
                },
                'rate_limit': {
                    'requests_per_minute': 10,
                    'retry_after_seconds': 5,
                },
            },
            'consensus_internal': {
                'nb_variantes': 3,
                'variation_weights_pct': 0.05,
                'borda': {
                    'points_position_1': 5,
                    'points_position_2': 4,
                    'points_position_3': 3,
                    'points_position_4': 2,
                    'points_position_5': 1,
                }
            },
            'consensus_external': {
                'sources': [],
                'gemini_search': {
                    'model': 'gemini-3.5-flash-lite',
                    'max_sources': 7,
                    'timeout_seconds': 45,
                }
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
                'ev': {
                    'bookmaker_margin': 0.15,
                    'threshold_value_bet': 0.05,
                },
                'kelly': {
                    'fraction': 0.25,
                    'max_bet_pct': 0.05,
                },
                'capital_references': [1000, 10000],
            }
        }

        # Charger config.yaml et fusionner (écrase les défauts)
        self._load_yaml()

    def _load_yaml(self):
        """Charge config/config.yaml (ou config.yaml à la racine)"""
        root = Path(__file__).parent.parent.parent
        candidates = [
            root / 'config' / 'config.yaml',
            root / 'config' / 'config.yml',
            root / 'config.yaml',
            root / 'config.yml',
        ]
        yaml_path = next((p for p in candidates if p.exists()), None)

        if yaml_path is not None:
            try:
                with open(yaml_path, 'r', encoding='utf-8') as f:
                    yaml_config = yaml.safe_load(f)
                if yaml_config:
                    self._deep_merge(self._config, yaml_config)
            except Exception as e:
                print(f"⚠️ Impossible de charger {yaml_path} : {e}")

    def _deep_merge(self, base: dict, override: dict):
        """Fusionne override dans base récursivement"""
        for key, value in override.items():
            if (
                key in base
                and isinstance(base[key], dict)
                and isinstance(value, dict)
            ):
                self._deep_merge(base[key], value)
            else:
                base[key] = value

    def get(self, key: str, default=None):
        """Récupère valeur avec support clés imbriquées (ex: 'gemini.model_vision')"""
        keys  = key.split('.')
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
        keys   = key.split('.')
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
        Construit un Path absolu depuis la racine du projet

        Args:
            *parts: Parties du chemin (ex: 'logs', 'hyperion.log')
                    ou un chemin unique (ex: 'data/hyperion_v7.db')

        Returns:
            Path absolu
        """
        root = Path(__file__).parent.parent.parent

        # Si un seul argument avec séparateur, le traiter comme chemin
        if len(parts) == 1 and isinstance(parts[0], str):
            p = Path(parts[0])
            if p.is_absolute():
                return p
            return root / p

        return root.joinpath(*parts)

    def get_env(self, key: str, default=None):
        """Récupère variable d'environnement"""
        return os.environ.get(key, default)


# Instance globale unique
config = ConfigManager()
