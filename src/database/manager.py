"""
Hyperion V7 - Gestionnaire Base de Données
Opérations CRUD et utilitaires SQLAlchemy
"""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from pathlib import Path
import hashlib
import json

from sqlalchemy import create_engine, func, and_, or_
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from .models import (
    Base, Course, Cheval, Prediction, ResultatReel, 
    PerformanceModele, SignalManipulation, CacheSimulation
)
from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning


class DatabaseManager:
    """Gestionnaire de base de données SQLite"""
    
    def __init__(self, db_path: Optional[str] = None):
        """
        Initialise connexion DB
        
        Args:
            db_path: Chemin DB SQLite (défaut: config)
        """
        
        if db_path is None:
            db_path = config.get('database.sqlite.path', 'data/hyperion_v7.db')
        
        self.db_path = config.get_path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Créer engine
        echo = config.get('database.sqlite.echo', False)
        
        self.engine = create_engine(
            f'sqlite:///{self.db_path}',
            echo=echo,
            connect_args={'check_same_thread': False},
            poolclass=StaticPool
        )
        
        # Créer tables
        Base.metadata.create_all(self.engine)
        
        # Session factory
        self.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=self.engine
        )
        
        log_success(f"Base de données initialisée : {self.db_path}")
    
    def get_session(self) -> Session:
        """Retourne nouvelle session DB"""
        return self.SessionLocal()
    
    # ========================================
    # COURSES
    # ========================================
    
    def create_course(
        self,
        course_id: str,
        date: datetime,
        hippodrome: str,
        nom_course: str,
        nb_partants: int,
        distance: Optional[int] = None,
        terrain: Optional[str] = None,
        source_pdf_url: Optional[str] = None,
        pdf_path: Optional[str] = None
    ) -> Course:
        """
        Crée une nouvelle course
        
        Returns:
            Course créée
        """
        session = self.get_session()
        
        try:
            # Vérifier si existe déjà
            existing = session.query(Course).filter_by(course_id=course_id).first()
            if existing:
                log_warning(f"Course {course_id} existe déjà")
                return existing
            
            course = Course(
                course_id=course_id,
                date=date,
                hippodrome=hippodrome,
                nom_course=nom_course,
                distance=distance,
                terrain=terrain,
                nb_partants=nb_partants,
                source_pdf_url=source_pdf_url,
                pdf_path=pdf_path
            )
            
            session.add(course)
            session.commit()
            session.refresh(course)
            
            log_success(f"Course créée : {course_id}")
            return course
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur création course : {e}")
            raise
        finally:
            session.close()
    
    def get_course_by_id(self, course_id: str) -> Optional[Course]:
        """Récupère course par ID"""
        session = self.get_session()
        try:
            return session.query(Course).filter_by(course_id=course_id).first()
        finally:
            session.close()
    
    def get_courses_by_date(self, date: datetime) -> List[Course]:
        """Récupère toutes les courses d'une date"""
        session = self.get_session()
        try:
            return session.query(Course).filter(
                func.date(Course.date) == date.date()
            ).all()
        finally:
            session.close()
    
    def get_recent_courses(self, days: int = 30) -> List[Course]:
        """Récupère courses récentes"""
        session = self.get_session()
        try:
            date_limite = datetime.utcnow() - timedelta(days=days)
            return session.query(Course).filter(
                Course.date >= date_limite
            ).order_by(Course.date.desc()).all()
        finally:
            session.close()
    
    # ========================================
    # CHEVAUX
    # ========================================
    
    def create_cheval(
        self,
        course_id: int,
        numero: int,
        nom: str,
        **kwargs
    ) -> Cheval:
        """
        Crée un cheval
        
        Args:
            course_id: ID course (clé étrangère)
            numero: Numéro cheval
            nom: Nom cheval
            **kwargs: Autres attributs (age, sexe, poids, etc.)
            
        Returns:
            Cheval créé
        """
        session = self.get_session()
        
        try:
            cheval = Cheval(
                course_id=course_id,
                numero=numero,
                nom=nom,
                **kwargs
            )
            
            session.add(cheval)
            session.commit()
            session.refresh(cheval)
            
            return cheval
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur création cheval {numero} : {e}")
            raise
        finally:
            session.close()
    
    def bulk_create_chevaux(self, course_id: int, chevaux_data: List[Dict]) -> List[Cheval]:
        """
        Crée plusieurs chevaux en batch
        
        Args:
            course_id: ID course
            chevaux_data: Liste dictionnaires données chevaux
            
        Returns:
            Liste chevaux créés
        """
        session = self.get_session()
        
        try:
            chevaux = []
            for data in chevaux_data:
                cheval = Cheval(course_id=course_id, **data)
                chevaux.append(cheval)
            
            session.bulk_save_objects(chevaux, return_defaults=True)
            session.commit()
            
            log_success(f"{len(chevaux)} chevaux créés pour course {course_id}")
            return chevaux
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur création batch chevaux : {e}")
            raise
        finally:
            session.close()
    
    def get_chevaux_by_course(self, course_id: int, filtres: bool = False) -> List[Cheval]:
        """
        Récupère chevaux d'une course
        
        Args:
            course_id: ID course
            filtres: Si True, retourne seulement non-filtrés
            
        Returns:
            Liste chevaux
        """
        session = self.get_session()
        try:
            query = session.query(Cheval).filter_by(course_id=course_id)
            
            if filtres is False:
                query = query.filter_by(filtre=False)
            
            return query.order_by(Cheval.numero).all()
        finally:
            session.close()
    
    def update_cheval_scores(
        self,
        cheval_id: int,
        scores: Dict[str, float]
    ):
        """
        Met à jour scores d'un cheval
        
        Args:
            cheval_id: ID cheval
            scores: Dict scores (score_global, score_forme, etc.)
        """
        session = self.get_session()
        
        try:
            cheval = session.query(Cheval).get(cheval_id)
            if not cheval:
                raise ValueError(f"Cheval {cheval_id} introuvable")
            
            for key, value in scores.items():
                if hasattr(cheval, key):
                    setattr(cheval, key, value)
            
            session.commit()
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur update scores cheval {cheval_id} : {e}")
            raise
        finally:
            session.close()
    
    # ========================================
    # PREDICTIONS
    # ========================================
    
    def create_prediction(
        self,
        course_id: int,
        top5_final: List[Dict],
        nb_simulations: int,
        version_hyperion: str,
        **kwargs
    ) -> Prediction:
        """
        Crée une prédiction
        
        Args:
            course_id: ID course
            top5_final: Liste dicts top 5 meta-consensus
            nb_simulations: Nombre simulations MC
            version_hyperion: Version système
            **kwargs: Autres attributs
            
        Returns:
            Prediction créée
        """
        session = self.get_session()
        
        try:
            prediction = Prediction(
                course_id=course_id,
                top5_final=top5_final,
                nb_simulations=nb_simulations,
                version_hyperion=version_hyperion,
                **kwargs
            )
            
            session.add(prediction)
            session.commit()
            session.refresh(prediction)
            
            log_success(f"Prédiction créée pour course {course_id}")
            return prediction
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur création prédiction : {e}")
            raise
        finally:
            session.close()
    
    def get_prediction_by_course(self, course_id: int) -> Optional[Prediction]:
        """Récupère dernière prédiction d'une course"""
        session = self.get_session()
        try:
            return session.query(Prediction).filter_by(
                course_id=course_id
            ).order_by(Prediction.date_prediction.desc()).first()
        finally:
            session.close()
    
    def get_latest_prediction(self) -> Optional[Prediction]:
        """Récupère toute dernière prédiction"""
        session = self.get_session()
        try:
            return session.query(Prediction).order_by(
                Prediction.date_prediction.desc()
            ).first()
        finally:
            session.close()
    
    def mark_telegram_sent(self, prediction_id: int):
        """Marque prédiction comme envoyée sur Telegram"""
        session = self.get_session()
        try:
            prediction = session.query(Prediction).get(prediction_id)
            if prediction:
                prediction.rapport_telegram_sent = True
                prediction.rapport_telegram_timestamp = datetime.utcnow()
                session.commit()
        except Exception as e:
            session.rollback()
            log_error(f"Erreur marking Telegram sent : {e}")
        finally:
            session.close()
    
    # ========================================
    # RESULTATS REELS
    # ========================================
    
    def create_resultat_reel(
        self,
        course_id: int,
        ordre_arrivee: List[int],
        numero_gagnant: int,
        nom_gagnant: str,
        top3: List[int],
        **kwargs
    ) -> ResultatReel:
        """
        Crée un résultat réel
        
        Args:
            course_id: ID course
            ordre_arrivee: Liste numéros chevaux dans l'ordre
            numero_gagnant: Numéro vainqueur
            nom_gagnant: Nom vainqueur
            top3: Liste 3 premiers numéros
            **kwargs: Autres attributs (non_partants, rapports, etc.)
            
        Returns:
            ResultatReel créé
        """
        session = self.get_session()
        
        try:
            # Vérifier si existe déjà
            existing = session.query(ResultatReel).filter_by(course_id=course_id).first()
            if existing:
                log_warning(f"Résultat pour course {course_id} existe déjà")
                return existing
            
            resultat = ResultatReel(
                course_id=course_id,
                ordre_arrivee=ordre_arrivee,
                numero_gagnant=numero_gagnant,
                nom_gagnant=nom_gagnant,
                top3=top3,
                **kwargs
            )
            
            session.add(resultat)
            session.commit()
            session.refresh(resultat)
            
            log_success(f"Résultat réel créé pour course {course_id}")
            return resultat
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur création résultat : {e}")
            raise
        finally:
            session.close()
    
    def get_resultat_by_course(self, course_id: int) -> Optional[ResultatReel]:
        """Récupère résultat d'une course"""
        session = self.get_session()
        try:
            return session.query(ResultatReel).filter_by(course_id=course_id).first()
        finally:
            session.close()
    
    # ========================================
    # SIGNAUX HADES
    # ========================================
    
    def create_signal_manipulation(
        self,
        course_id: int,
        cheval_numero: int,
        type_signal: str,
        niveau: str,
        message: str,
        **kwargs
    ) -> SignalManipulation:
        """
        Crée un signal anti-manipulation
        
        Args:
            course_id: ID course
            cheval_numero: Numéro cheval concerné
            type_signal: Type signal (ECART_COTE, MOUVEMENT_SUSPECT, etc.)
            niveau: Niveau alerte (green, yellow, red)
            message: Message descriptif
            **kwargs: Autres attributs
            
        Returns:
            SignalManipulation créé
        """
        session = self.get_session()
        
        try:
            signal = SignalManipulation(
                course_id=course_id,
                cheval_numero=cheval_numero,
                type_signal=type_signal,
                niveau=niveau,
                message=message,
                **kwargs
            )
            
            session.add(signal)
            session.commit()
            session.refresh(signal)
            
            return signal
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur création signal HADES : {e}")
            raise
        finally:
            session.close()
    
    def get_signaux_by_course(self, course_id: int, niveau: Optional[str] = None) -> List[SignalManipulation]:
        """
        Récupère signaux d'une course
        
        Args:
            course_id: ID course
            niveau: Filtrer par niveau (optionnel)
            
        Returns:
            Liste signaux
        """
        session = self.get_session()
        try:
            query = session.query(SignalManipulation).filter_by(course_id=course_id)
            
            if niveau:
                query = query.filter_by(niveau=niveau)
            
            return query.all()
        finally:
            session.close()
    
    # ========================================
    # CACHE SIMULATIONS
    # ========================================
    
    def get_or_create_cache_simulation(
        self,
        course_id: str,
        scoring_config: Dict,
        nb_simulations: int,
        variance_std: float
    ) -> Optional[CacheSimulation]:
        """
        Récupère cache simulation si existe et valide, sinon retourne None
        
        Args:
            course_id: ID course
            scoring_config: Configuration scoring (pour hash)
            nb_simulations: Nombre simulations
            variance_std: Écart-type variance
            
        Returns:
            CacheSimulation si existe et valide, None sinon
        """
        session = self.get_session()
        
        try:
            # Générer hash unique
            hash_input = f"{course_id}_{json.dumps(scoring_config, sort_keys=True)}"
            course_hash = hashlib.sha256(hash_input.encode()).hexdigest()
            
            # Chercher cache
            cache = session.query(CacheSimulation).filter_by(
                course_id_hash=course_hash
            ).first()
            
            # Vérifier validité
            if cache and not cache.is_expired():
                logger.info(f"✅ Cache simulation trouvé et valide : {course_hash[:8]}...")
                return cache
            
            # Cache expiré ou inexistant
            if cache and cache.is_expired():
                logger.info(f"🗑️ Cache expiré, suppression : {course_hash[:8]}...")
                session.delete(cache)
                session.commit()
            
            return None
            
        finally:
            session.close()
    
    def save_cache_simulation(
        self,
        course_id: str,
        scoring_config: Dict,
        seed: int,
        simulations_json: List[Dict],
        stats_json: Dict,
        nb_simulations: int,
        variance_std: float,
        ttl_hours: int = 24
    ) -> CacheSimulation:
        """
        Sauvegarde cache simulation
        
        Args:
            course_id: ID course
            scoring_config: Configuration scoring
            seed: Seed Monte Carlo
            simulations_json: Résultats simulations
            stats_json: Statistiques agrégées
            nb_simulations: Nombre simulations
            variance_std: Écart-type
            ttl_hours: Durée validité cache (heures)
            
        Returns:
            CacheSimulation créé
        """
        session = self.get_session()
        
        try:
            # Générer hash
            hash_input = f"{course_id}_{json.dumps(scoring_config, sort_keys=True)}"
            course_hash = hashlib.sha256(hash_input.encode()).hexdigest()
            
            # Calculer expiration
            expires_at = datetime.utcnow() + timedelta(hours=ttl_hours)
            
            cache = CacheSimulation(
                course_id_hash=course_hash,
                seed=seed,
                simulations_json=simulations_json,
                stats_json=stats_json,
                nb_simulations=nb_simulations,
                variance_std=variance_std,
                expires_at=expires_at
            )
            
            session.add(cache)
            session.commit()
            session.refresh(cache)
            
            logger.info(f"✅ Cache simulation sauvegardé : {course_hash[:8]}...")
            return cache
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur sauvegarde cache : {e}")
            raise
        finally:
            session.close()
    
    def clean_expired_caches(self):
        """Nettoie caches expirés"""
        session = self.get_session()
        try:
            deleted = session.query(CacheSimulation).filter(
                CacheSimulation.expires_at < datetime.utcnow()
            ).delete()
            
            session.commit()
            
            if deleted > 0:
                log_success(f"{deleted} caches expirés nettoyés")
                
        except Exception as e:
            session.rollback()
            log_error(f"Erreur nettoyage caches : {e}")
        finally:
            session.close()
    
    # ========================================
    # BACKTESTING
    # ========================================
    
    def calculate_backtest_metrics(
        self,
        date_debut: datetime,
        date_fin: datetime
    ) -> Dict[str, Any]:
        """
        Calcule métriques backtesting sur période
        
        Args:
            date_debut: Date début
            date_fin: Date fin
            
        Returns:
            Dict métriques
        """
        session = self.get_session()
        
        try:
            # Récupérer courses avec prédictions ET résultats
            courses = session.query(Course).join(Prediction).join(ResultatReel).filter(
                and_(
                    Course.date >= date_debut,
                    Course.date <= date_fin
                )
            ).all()
            
            if not courses:
                return {
                    'nb_courses': 0,
                    'message': 'Aucune course avec résultats sur cette période'
                }
            
            # Initialiser compteurs
            nb_courses = len(courses)
            nb_top3_correct = 0
            nb_top5_correct = 0
            nb_gagnant_correct = 0
            
            precisions_positionnelles = {1: 0, 2: 0, 3: 0}
            
            for course in courses:
                prediction = course.predictions[0]  # Dernière prédiction
                resultat = course.resultats[0]
                
                pred_top5 = prediction.get_top5_numeros()
                reel_top3 = resultat.top3
                reel_top5 = resultat.ordre_arrivee[:5]
                reel_gagnant = resultat.numero_gagnant
                
                # Top 3
                if len(set(pred_top5[:3]) & set(reel_top3)) >= 2:
                    nb_top3_correct += 1
                
                # Top 5
                if len(set(pred_top5) & set(reel_top5)) >= 3:
                    nb_top5_correct += 1
                
                # Gagnant
                if pred_top5[0] == reel_gagnant:
                    nb_gagnant_correct += 1
                
                # Positionnelles
                for pos in range(1, 4):
                    if pred_top5[pos-1] == reel_top5[pos-1]:
                        precisions_positionnelles[pos] += 1
            
            # Calcul métriques
            metrics = {
                'nb_courses': nb_courses,
                'precision_top3': nb_top3_correct / nb_courses,
                'precision_top5': nb_top5_correct / nb_courses,
                'precision_gagnant': nb_gagnant_correct / nb_courses,
                'precision_position_1': precisions_positionnelles[1] / nb_courses,
                'precision_position_2': precisions_positionnelles[2] / nb_courses,
                'precision_position_3': precisions_positionnelles[3] / nb_courses,
            }
            
            return metrics
            
        finally:
            session.close()
    
    def save_performance_modele(
        self,
        date_debut: datetime,
        date_fin: datetime,
        metrics: Dict[str, Any]
    ) -> PerformanceModele:
        """
        Sauvegarde performance modèle
        
        Args:
            date_debut: Date début période
            date_fin: Date fin période
            metrics: Dict métriques calculées
            
        Returns:
            PerformanceModele créé
        """
        session = self.get_session()
        
        try:
            perf = PerformanceModele(
                date_debut=date_debut,
                date_fin=date_fin,
                nb_courses=metrics['nb_courses'],
                precision_top3=metrics.get('precision_top3'),
                precision_top5=metrics.get('precision_top5'),
                precision_gagnant=metrics.get('precision_gagnant'),
                precision_position_1=metrics.get('precision_position_1'),
                precision_position_2=metrics.get('precision_position_2'),
                precision_position_3=metrics.get('precision_position_3'),
                roi_simule=metrics.get('roi_simule'),
                details_json=metrics
            )
            
            session.add(perf)
            session.commit()
            session.refresh(perf)
            
            log_success(f"Performance modèle sauvegardée : {date_debut.date()} → {date_fin.date()}")
            return perf
            
        except Exception as e:
            session.rollback()
            log_error(f"Erreur sauvegarde performance : {e}")
            raise
        finally:
            session.close()
    
    # ========================================
    # UTILITAIRES
    # ========================================
    
    def get_db_stats(self) -> Dict[str, int]:
        """Retourne statistiques base de données"""
        session = self.get_session()
        try:
            return {
                'courses': session.query(Course).count(),
                'chevaux': session.query(Cheval).count(),
                'predictions': session.query(Prediction).count(),
                'resultats': session.query(ResultatReel).count(),
                'signaux_hades': session.query(SignalManipulation).count(),
                'caches': session.query(CacheSimulation).count(),
            }
        finally:
            session.close()
    
    def backup_database(self, backup_dir: Optional[str] = None):
        """
        Crée backup de la base de données
        
        Args:
            backup_dir: Répertoire backup (défaut: config)
        """
        import shutil
        
        if backup_dir is None:
            backup_dir = config.get('database.backup.local_backup_dir', 'data/backups')
        
        backup_path = config.get_path(backup_dir)
        backup_path.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        backup_file = backup_path / f"hyperion_v7_{timestamp}.db"
        
        try:
            shutil.copy2(self.db_path, backup_file)
            log_success(f"Backup créé : {backup_file}")
            
            # Nettoyage anciens backups
            self._clean_old_backups(backup_path)
            
        except Exception as e:
            log_error(f"Erreur création backup : {e}")
    
    def _clean_old_backups(self, backup_dir: Path):
        """Nettoie backups > retention_days"""
        retention_days = config.get('database.backup.retention_days', 90)
        date_limite = datetime.utcnow() - timedelta(days=retention_days)
        
        for backup_file in backup_dir.glob("hyperion_v7_*.db"):
            if backup_file.stat().st_mtime < date_limite.timestamp():
                backup_file.unlink()
                logger.info(f"Ancien backup supprimé : {backup_file.name}")
