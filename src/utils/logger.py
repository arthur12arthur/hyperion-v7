"""
Hyperion V7 - Système de logging
"""

import logging
import os
from datetime import datetime
from .config import config


def setup_logger():
    """Configure et retourne le logger principal"""
    
    # Nom fichier log avec date
    log_file = f"logs/hyperion_{datetime.now().strftime('%Y%m%d')}.log"
    log_path = config.get_path(log_file)
    
    # Créer le dossier logs/ si nécessaire
    log_dir = os.path.dirname(log_path)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
    
    # Créer logger
    logger_instance = logging.getLogger('hyperion')
    logger_instance.setLevel(logging.INFO)
    
    # Éviter les handlers dupliqués
    if logger_instance.handlers:
        return logger_instance
    
    # Handler fichier
    file_handler = logging.FileHandler(log_path, encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(message)s',
        datefmt='%H:%M:%S'
    )
    file_handler.setFormatter(file_formatter)
    
    # Handler console
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_formatter = logging.Formatter('%(message)s')
    console_handler.setFormatter(console_formatter)
    
    logger_instance.addHandler(file_handler)
    logger_instance.addHandler(console_handler)
    
    return logger_instance


# Fonctions helper pour logging coloré/formaté
def log_success(message: str):
    """Log un message de succès"""
    logger.info(f"✅ {message}")


def log_warning(message: str):
    """Log un avertissement"""
    logger.warning(f"⚠️ {message}")


def log_error(message: str):
    """Log une erreur"""
    logger.error(f"❌ {message}")


def log_processing(message: str):
    """Log une étape en cours"""
    logger.info(f"🔄 {message}")


# Instance globale
logger = setup_logger()
