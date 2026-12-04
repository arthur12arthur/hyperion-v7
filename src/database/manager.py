"""
Hyperion V7 - Gestionnaire Base de Données
Opérations CRUD et utilitaires SQLAlchemy
"""

from __future__ import annotations  # ← CRITIQUE : rend toutes les annotations lazy
                                     # évite NameError sur Session/Course/etc.
                                     # quand SQLAlchemy est absent au runtime

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from pathlib import Path
import hashlib
import json

# ── Guard import SQLAlchemy ──────────────────────────────────────────────────
# Grâce à `from __future__ import annotations`, les signatures comme
# `def get_session(self) -> Session:` ne sont JAMAIS évaluées à l'exécution
# si SQLAlchemy est absent — elles restent de simples strings.
try:
    from sqlalchemy import create_engine, func, and_, or_
    from sqlalchemy.orm import sessionmaker, Session
    from sqlalchemy.pool import StaticPool
    _SQLALCHEMY_AVAILABLE = True
except ImportError as _sqla_err:
    _SQLALCHEMY_AVAILABLE = False
    _SQLA_ERROR = str(_sqla_err)

from ..utils.config import config
from ..utils.logger import logger, log_success, log_error, log_warning

# ── Guard import models ──────────────────────────────────────────────────────
try:
    from .models import (
        Base, Course, Cheval, Prediction, ResultatReel,
        PerformanceModele, SignalManipulation, CacheSimulation
    )
    _MODELS_AVAILABLE = True
except ImportError as _models_err:
    _MODELS_AVAILABLE = False
    _MODELS_ERROR = str(_models_err)


class DatabaseManager:
    """Gestionnaire de base de données SQLite"""

    def __init__(self, db_path: Optional[str] = None):

        # ── Vérifications préalables ─────────────────────────────────────────
        if not _SQLALCHEMY_AVAILABLE:
            raise ImportError(
                f"SQLAlchemy non disponible : {_SQLA_ERROR}\n"
                "→ Exécutez : pip install sqlalchemy"
            )

        if not _MODELS_AVAILABLE:
            raise ImportError(
                f"Modèles ORM non disponibles : {_MODELS_ERROR}\n"
                "→ Vérifiez src/database/models.py"
            )

        # ── Initialisation DB ────────────────────────────────────────────────
        if db_path is None:
            db_path = config.get('database.sqlite.path', 'data/hyperion_v7.db')

        self.db_path = config.get_path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        echo = config.get('database.sqlite.echo', False)

        self.engine = create_engine(
            f'sqlite:///{self.db_path}',
            echo=echo,
            connect_args={'check_same_thread': False},
            poolclass=StaticPool
        )

        Base.metadata.create_all(self.engine)

        self.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=self.engine
        )

        log_success(f"Base de données initialisée : {self.db_path}")

    def get_session(self) -> Session:
        return self.SessionLocal()

    # ========================================
    # SAVE PRONOSTIC (appelé par pipeline)
    # ========================================

    def save_pronostic(self, result: Dict[str, Any], target_date) -> None:
        course_data = result.get('course', {})
        top5_final  = result.get('top5_final', [])
        hades       = result.get('hades', {})
        ev_kelly    = result.get('ev_kelly', {})

        try:
            raw_course_id = course_data.get('id_course', f"course_{target_date}")
            date_prefix = target_date.strftime('%Y%m%d')
            if str(raw_course_id).startswith(date_prefix):
                course_id = str(raw_course_id)
            else:
                course_id = f"{date_prefix}_{raw_course_id}"

            date_dt   = datetime.combine(target_date, datetime.min.time())

            course_obj = self.create_course(
                course_id   = course_id,
                date        = date_dt,
                hippodrome  = course_data.get('hippodrome', 'LONAB'),
                nom_course  = course_data.get('nom') or course_data.get('id_course', 'Course'),
                nb_partants = course_data.get('nb_partants', 0) or 0,
                distance    = course_data.get('distance'),
                terrain     = course_data.get('terrain'),
            )

            # Préférer les chevaux scorés s'ils sont disponibles
            chevaux_source = result.get('chevaux_scores') or course_data.get('chevaux', [])
            chevaux_data = []
            for ch in chevaux_source:
                chevaux_data.append({
                    'numero'                 : ch.get('numero', 0),
                    'nom'                    : ch.get('nom', '?'),
                    'age'                    : ch.get('age'),
                    'sexe'                   : ch.get('sexe'),
                    'poids'                  : ch.get('poids'),
                    'corde'                  : ch.get('corde'),
                    'forme'                  : ch.get('forme'),
                    'gains_totaux'           : ch.get('gains_totaux', ch.get('gains')),
                    'jockey'                 : ch.get('jockey'),
                    'entraineur'             : ch.get('entraineur'),
                    'proprietaire'           : ch.get('proprietaire'),
                    'cote_affichee'          : ch.get('cote'),
                    'score_global'           : ch.get('score_global'),
                    'score_historique'       : ch.get('score_historique'),
                    'score_forme'            : ch.get('score_forme'),
                    'score_terrain_distance' : ch.get('score_terrain_distance'),
                    'score_handicap'         : ch.get('score_handicap'),
                    'score_fraicheur'        : ch.get('score_fraicheur'),
                })

            if chevaux_data:
                self.upsert_chevaux(course_obj.id, chevaux_data)

            nb_sims = int(config.get('monte_carlo.nb_simulations', 10000))
            self.create_prediction(
                course_id             = course_obj.id,
                top5_final            = top5_final,
                nb_simulations        = nb_sims,
                version_hyperion      = '7.0.0',
                ev_kelly_data         = ev_kelly,
                niveau_alerte_hades   = hades.get('niveau_global', 'green'),
                rapport_telegram_sent = False,
            )

            for signal in hades.get('signaux', []):
                self.create_signal_manipulation(
                    course_id      = course_obj.id,
                    cheval_numero  = signal.get('cheval_numero', signal.get('numero', 0)),
                    type_signal    = signal.get('type', 'INCONNU'),
                    niveau         = signal.get('niveau', 'green'),
                    message        = signal.get('message', ''),
                    cheval_nom     = signal.get('cheval_nom'),
                    cote_affichee  = signal.get('cote_affichee'),
                    cote_theorique = signal.get('cote_theorique'),
                    ecart_pct      = signal.get('ecart_pct'),
                )

            log_success(f"✅ DB : pronostic sauvegardé — {course_id}")

        except Exception as e:
            log_error(f"❌ DB save_pronostic échoué : {e}")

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

        session = self.get_session()
        try:
            existing = session.query(Course).filter_by(course_id=course_id).first()
            if existing:
                log_warning(f"Course {course_id} existe déjà")
                return existing

            course = Course(
                course_id      = course_id,
                date           = date,
                hippodrome     = hippodrome,
                nom_course     = nom_course,
                distance       = distance,
                terrain        = terrain,
                nb_partants    = nb_partants,
                source_pdf_url = source_pdf_url,
                pdf_path       = pdf_path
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
        session = self.get_session()
        try:
            return session.query(Course).filter_by(course_id=course_id).first()
        finally:
            session.close()

    def get_courses_by_date(self, date: datetime) -> List[Course]:
        session = self.get_session()
        try:
            return session.query(Course).filter(
                func.date(Course.date) == date.date()
            ).all()
        finally:
            session.close()

    def get_recent_courses(self, days: int = 30) -> List[Course]:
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

    def create_cheval(self, course_id: int, numero: int, nom: str, **kwargs) -> Cheval:
        session = self.get_session()
        try:
            cheval = Cheval(course_id=course_id, numero=numero, nom=nom, **kwargs)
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
        session = self.get_session()
        try:
            chevaux = [Cheval(course_id=course_id, **data) for data in chevaux_data]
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

    def upsert_chevaux(self, course_id: int, chevaux_data: List[Dict]) -> List[Cheval]:
        """Crée ou met à jour les chevaux d'une course (évite IntegrityError sur re-run)."""
        session = self.get_session()
        try:
            existing_by_num = {
                ch.numero: ch
                for ch in session.query(Cheval).filter_by(course_id=course_id).all()
            }
            result_objs = []
            for data in chevaux_data:
                num = data.get('numero')
                if num in existing_by_num:
                    obj = existing_by_num[num]
                    for k, v in data.items():
                        if hasattr(obj, k) and v is not None:
                            setattr(obj, k, v)
                    result_objs.append(obj)
                else:
                    obj = Cheval(course_id=course_id, **data)
                    session.add(obj)
                    result_objs.append(obj)
            session.commit()
            return result_objs
        except Exception as e:
            session.rollback()
            log_error(f"Erreur upsert chevaux : {e}")
            raise
        finally:
            session.close()

    def get_chevaux_by_course(self, course_id: int, filtres: bool = False) -> List[Cheval]:
        session = self.get_session()
        try:
            query = session.query(Cheval).filter_by(course_id=course_id)
            if filtres is False:
                query = query.filter_by(filtre=False)
            return query.order_by(Cheval.numero).all()
        finally:
            session.close()

    def update_cheval_scores(self, cheval_id: int, scores: Dict[str, float]):
        session = self.get_session()
        try:
            cheval = session.get(Cheval, cheval_id)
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
        session = self.get_session()
        try:
            prediction = Prediction(
                course_id        = course_id,
                top5_final       = top5_final,
                nb_simulations   = nb_simulations,
                version_hyperion = version_hyperion,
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
        session = self.get_session()
        try:
            return session.query(Prediction).filter_by(
                course_id=course_id
            ).order_by(Prediction.date_prediction.desc()).first()
        finally:
            session.close()

    def get_latest_prediction(self) -> Optional[Prediction]:
        session = self.get_session()
        try:
            return session.query(Prediction).order_by(
                Prediction.date_prediction.desc()
            ).first()
        finally:
            session.close()

    def mark_telegram_sent(self, prediction_id: int):
        session = self.get_session()
        try:
            prediction = session.get(Prediction, prediction_id)
            if prediction:
                prediction.rapport_telegram_sent      = True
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
        session = self.get_session()
        try:
            existing = session.query(ResultatReel).filter_by(course_id=course_id).first()
            if existing:
                log_warning(f"Résultat pour course {course_id} existe déjà")
                return existing

            resultat = ResultatReel(
                course_id      = course_id,
                ordre_arrivee  = ordre_arrivee,
                numero_gagnant = numero_gagnant,
                nom_gagnant    = nom_gagnant,
                top3           = top3,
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
        session = self.get_session()
        try:
            signal = SignalManipulation(
                course_id     = course_id,
                cheval_numero = cheval_numero,
                type_signal   = type_signal,
                niveau        = niveau,
                message       = message,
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

    def get_signaux_by_course(
        self, course_id: int, niveau: Optional[str] = None
    ) -> List[SignalManipulation]:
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
        session = self.get_session()
        try:
            hash_input  = f"{course_id}_{json.dumps(scoring_config, sort_keys=True)}"
            course_hash = hashlib.sha256(hash_input.encode()).hexdigest()

            cache = session.query(CacheSimulation).filter_by(
                course_id_hash=course_hash
            ).first()

            if cache and not cache.is_expired():
                logger.info(f"✅ Cache simulation trouvé : {course_hash[:8]}...")
                return cache

            if cache and cache.is_expired():
                logger.info(f"🗑️ Cache expiré : {course_hash[:8]}...")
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
        session = self.get_session()
        try:
            hash_input  = f"{course_id}_{json.dumps(scoring_config, sort_keys=True)}"
            course_hash = hashlib.sha256(hash_input.encode()).hexdigest()
            expires_at  = datetime.utcnow() + timedelta(hours=ttl_hours)

            cache = CacheSimulation(
                course_id_hash   = course_hash,
                seed             = seed,
                simulations_json = simulations_json,
                stats_json       = stats_json,
                nb_simulations   = nb_simulations,
                variance_std     = variance_std,
                expires_at       = expires_at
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
        self, date_debut: datetime, date_fin: datetime
    ) -> Dict[str, Any]:
        session = self.get_session()
        try:
            courses = session.query(Course).join(Prediction).join(ResultatReel).filter(
                and_(Course.date >= date_debut, Course.date <= date_fin)
            ).all()

            if not courses:
                return {'nb_courses': 0, 'message': 'Aucune course avec résultats sur cette période'}

            nb_courses                = len(courses)
            nb_top3_correct           = 0
            nb_top5_correct           = 0
            nb_gagnant_correct        = 0
            precisions_positionnelles = {1: 0, 2: 0, 3: 0}

            for course in courses:
                prediction   = course.predictions[0]
                resultat     = course.resultats[0]
                pred_top5    = prediction.get_top5_numeros()
                reel_top3    = resultat.top3
                reel_top5    = resultat.ordre_arrivee[:5]
                reel_gagnant = resultat.numero_gagnant

                if len(set(pred_top5[:3]) & set(reel_top3)) >= 2:
                    nb_top3_correct += 1
                if len(set(pred_top5) & set(reel_top5)) >= 3:
                    nb_top5_correct += 1
                if pred_top5[0] == reel_gagnant:
                    nb_gagnant_correct += 1
                for pos in range(1, 4):
                    if pred_top5[pos-1] == reel_top5[pos-1]:
                        precisions_positionnelles[pos] += 1

            return {
                'nb_courses':           nb_courses,
                'precision_top3':       nb_top3_correct    / nb_courses,
                'precision_top5':       nb_top5_correct    / nb_courses,
                'precision_gagnant':    nb_gagnant_correct / nb_courses,
                'precision_position_1': precisions_positionnelles[1] / nb_courses,
                'precision_position_2': precisions_positionnelles[2] / nb_courses,
                'precision_position_3': precisions_positionnelles[3] / nb_courses,
            }
        finally:
            session.close()

    def save_performance_modele(
        self, date_debut: datetime, date_fin: datetime, metrics: Dict[str, Any]
    ) -> PerformanceModele:
        session = self.get_session()
        try:
            perf = PerformanceModele(
                date_debut           = date_debut,
                date_fin             = date_fin,
                nb_courses           = metrics['nb_courses'],
                precision_top3       = metrics.get('precision_top3'),
                precision_top5       = metrics.get('precision_top5'),
                precision_gagnant    = metrics.get('precision_gagnant'),
                precision_position_1 = metrics.get('precision_position_1'),
                precision_position_2 = metrics.get('precision_position_2'),
                precision_position_3 = metrics.get('precision_position_3'),
                roi_simule           = metrics.get('roi_simule'),
                details_json         = metrics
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
        session = self.get_session()
        try:
            return {
                'courses':       session.query(Course).count(),
                'chevaux':       session.query(Cheval).count(),
                'predictions':   session.query(Prediction).count(),
                'resultats':     session.query(ResultatReel).count(),
                'signaux_hades': session.query(SignalManipulation).count(),
                'caches':        session.query(CacheSimulation).count(),
            }
        finally:
            session.close()

    def backup_database(self, backup_dir: Optional[str] = None):
        import shutil

        if backup_dir is None:
            backup_dir = config.get('database.backup.local_backup_dir', 'data/backups')

        backup_path = Path(config.get_path(backup_dir))
        backup_path.mkdir(parents=True, exist_ok=True)

        timestamp   = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        backup_file = backup_path / f"hyperion_v7_{timestamp}.db"

        try:
            shutil.copy2(self.db_path, backup_file)
            log_success(f"Backup créé : {backup_file}")
            self._clean_old_backups(backup_path)
        except Exception as e:
            log_error(f"Erreur création backup : {e}")

    def _clean_old_backups(self, backup_dir: Path):
        retention_days = config.get('database.backup.retention_days', 90)
        date_limite    = datetime.utcnow() - timedelta(days=retention_days)

        for backup_file in backup_dir.glob("hyperion_v7_*.db"):
            if backup_file.stat().st_mtime < date_limite.timestamp():
                backup_file.unlink()
                logger.info(f"Ancien backup supprimé : {backup_file.name}")
