"""
Hyperion V7 - Système de Logging
Configuration centralisée avec colorisation et rotation fichiers
"""

import logging
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import Optional

try:
    import colorlog
    COLORLOG_AVAILABLE = True
except ImportError:
    COLORLOG_AVAILABLE = False

from .config import config


def setup_logger(
    name: str = "hyperion",
    level: Optional[str] = None,
    log_file: Optional[str] = None
) -> logging.Logger:
    """
    Configure et retourne un logger
    
    Args:
        name: Nom du logger
        level: Niveau logging (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_file: Chemin fichier log (optionnel)
        
    Returns:
        Logger configuré
    """
    
    # Récupérer config
    if level is None:
        level = config.get('logging.level', 'INFO')
    
    log_level = getattr(logging, level.upper())
    
    # Créer logger
    logger = logging.getLogger(name)
    logger.setLevel(log_level)
    
    # Éviter duplication handlers
    if logger.handlers:
        return logger
    
    # Format
    log_format = config.get(
        'logging.format',
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Handler Console
    if config.get('logging.console.enabled', True):
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        
        # Colorisation si disponible
        if COLORLOG_AVAILABLE and config.get('logging.console.colorized', True):
            color_format = (
                '%(log_color)s%(levelname)-8s%(reset)s '
                '%(cyan)s%(name)s%(reset)s - %(message)s'
            )
            formatter = colorlog.ColoredFormatter(
                color_format,
                log_colors={
                    'DEBUG': 'blue',
                    'INFO': 'green',
                    'WARNING': 'yellow',
                    'ERROR': 'red',
                    'CRITICAL': 'red,bg_white',
                }
            )
        else:
            formatter = logging.Formatter(log_format)
        
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
    
    # Handler Fichier
    if config.get('logging.file.enabled', True):
        if log_file is None:
            log_file = config.get('logging.file.path', 'logs/hyperion_v7.log')
        
        
        log_path = config.get_path(log_file)
# Créer le dossier parent si nécessaire
import os
log_dir = os.path.dirname(log_path)
if log_dir:
    os.makedirs(log_dir, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=config.get('logging.file.max_bytes', 10485760),  # 10 MB
            backupCount=config.get('logging.file.backup_count', 5),
            encoding='utf-8'
        )
        file_handler.setLevel(log_level)
        
        file_formatter = logging.Formatter(log_format)
        file_handler.setFormatter(file_formatter)
        
        logger.addHandler(file_handler)
    
    return logger


# Logger global par défaut
logger = setup_logger()


def log_section(title: str, logger_instance: Optional[logging.Logger] = None):
    """
    Affiche une section visuelle dans les logs
    
    Args:
        title: Titre de la section
        logger_instance: Logger à utiliser (défaut: global)
    """
    if logger_instance is None:
        logger_instance = logger
    
    separator = "=" * 60
    logger_instance.info(separator)
    logger_instance.info(f"  {title}")
    logger_instance.info(separator)


def log_success(message: str, logger_instance: Optional[logging.Logger] = None):
    """Log message succès avec émoji"""
    if logger_instance is None:
        logger_instance = logger
    logger_instance.info(f"✅ {message}")


def log_error(message: str, logger_instance: Optional[logging.Logger] = None):
    """Log message erreur avec émoji"""
    if logger_instance is None:
        logger_instance = logger
    logger_instance.error(f"❌ {message}")


def log_warning(message: str, logger_instance: Optional[logging.Logger] = None):
    """Log message warning avec émoji"""
    if logger_instance is None:
        logger_instance = logger
    logger_instance.warning(f"⚠️ {message}")


def log_processing(message: str, logger_instance: Optional[logging.Logger] = None):
    """Log message traitement avec émoji"""
    if logger_instance is None:
        logger_instance = logger
    logger_instance.info(f"🔄 {message}")
