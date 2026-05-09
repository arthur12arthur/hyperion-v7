"""
Hyperion V7 - Client Firestore
Sauvegarde pronostics dans Firebase Firestore
"""

import os
import json
from datetime import datetime
from typing import Dict, Any, List, Optional

from ..utils.logger import logger, log_success, log_warning


class FirestoreClient:
    """Client Firebase Firestore pour persistance des pronostics"""

    COLLECTION_PRONOSTICS = "pronostics"
    COLLECTION_STATS = "stats_journalieres"

    def __init__(self):
        self.project_id = (
            os.environ.get('FIREBASE_PROJECT_ID')
            or self._from_credentials('project_id')
        )
        self.db = None
        self._init_firebase()

    def _init_firebase(self):
        """Initialise connexion Firebase Admin SDK"""
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore

            # Vérifier si déjà initialisé
            if not firebase_admin._apps:
                creds_json = os.environ.get('FIREBASE_CREDENTIALS')
                creds_file = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')

                if creds_json:
                    # Credentials depuis variable d'environnement (GitHub Actions)
                    creds_dict = json.loads(creds_json)
                    cred = credentials.Certificate(creds_dict)
                elif creds_file and os.path.exists(creds_file):
                    # Credentials depuis fichier
                    cred = credentials.Certificate(creds_file)
                else:
                    raise ValueError(
                        "Aucun credentials Firebase trouvé. "
                        "Définir FIREBASE_CREDENTIALS ou GOOGLE_APPLICATION_CREDENTIALS"
                    )

                firebase_admin.initialize_app(cred)

            self.db = firestore.client()
            log_success(f"✅ Firestore connecté — projet: {self.project_id}")

        except ImportError:
            raise ImportError(
                "firebase-admin non installé. Lance : pip install firebase-admin"
            )
        except Exception as e:
            raise RuntimeError(f"Erreur init Firebase: {e}")

    def save_pronostic(self, doc_id: str, data: Dict[str, Any]) -> bool:
        """
        Sauvegarde un pronostic dans Firestore

        Args:
            doc_id: ID document (ex: "2025-01-15_R1C3")
            data: Dict données pronostic

        Returns:
            True si succès
        """
        try:
            data['saved_at'] = datetime.now().isoformat()
            self.db.collection(self.COLLECTION_PRONOSTICS).document(doc_id).set(data)
            logger.info(f"💾 Firestore sauvé : {doc_id}")
            return True
        except Exception as e:
            log_warning(f"Firestore save_pronostic error ({doc_id}): {e}")
            return False

    def get_pronostic(self, doc_id: str) -> Optional[Dict[str, Any]]:
        """Récupère un pronostic par ID"""
        try:
            doc = self.db.collection(self.COLLECTION_PRONOSTICS).document(doc_id).get()
            return doc.to_dict() if doc.exists else None
        except Exception as e:
            log_warning(f"Firestore get_pronostic error: {e}")
            return None

    def get_pronostics_du_jour(self, date_str: str) -> List[Dict[str, Any]]:
        """
        Récupère tous les pronostics d'une journée

        Args:
            date_str: Format "YYYY-MM-DD"
        """
        try:
            docs = (
                self.db.collection(self.COLLECTION_PRONOSTICS)
                .where('date', '==', date_str)
                .stream()
            )
            return [doc.to_dict() for doc in docs]
        except Exception as e:
            log_warning(f"Firestore get_pronostics_du_jour error: {e}")
            return []

    def save_stats_journalieres(self, date_str: str, stats: Dict[str, Any]) -> bool:
        """Sauvegarde stats de la journée"""
        try:
            self.db.collection(self.COLLECTION_STATS).document(date_str).set(stats)
            return True
        except Exception as e:
            log_warning(f"Firestore save_stats error: {e}")
            return False

    def _from_credentials(self, key: str) -> Optional[str]:
        """Extrait une valeur des credentials JSON si disponibles"""
        try:
            creds_json = os.environ.get('FIREBASE_CREDENTIALS', '{}')
            return json.loads(creds_json).get(key)
        except Exception:
            return None
