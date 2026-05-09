"""
Hyperion V7 - Modèles SQLAlchemy
Définition schéma base de données SQLite
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from sqlalchemy import (
    Column, Integer, String, Float, DateTime, Boolean, 
    Text, ForeignKey, JSON, UniqueConstraint, Index
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
import json

Base = declarative_base()


class Course(Base):
    """Table courses hippiques"""
    
    __tablename__ = 'courses'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    course_id = Column(String(100), unique=True, nullable=False, index=True)
    
    # Métadonnées course
    date = Column(DateTime, nullable=False, index=True)
    hippodrome = Column(String(100), nullable=False)
    nom_course = Column(String(200), nullable=False)
    distance = Column(Integer, nullable=True)  # mètres
    terrain = Column(String(50), nullable=True)  # BON, SOUPLE, LOURD, etc.
    nb_partants = Column(Integer, nullable=False)
    
    # Source
    source_pdf_url = Column(String(500), nullable=True)
    pdf_path = Column(String(500), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relations
    chevaux = relationship("Cheval", back_populates="course", cascade="all, delete-orphan")
    predictions = relationship("Prediction", back_populates="course", cascade="all, delete-orphan")
    resultats = relationship("ResultatReel", back_populates="course", cascade="all, delete-orphan")
    signaux_hades = relationship("SignalManipulation", back_populates="course", cascade="all, delete-orphan")
    
    # Indexes
    __table_args__ = (
        Index('idx_course_date_hippodrome', 'date', 'hippodrome'),
    )
    
    def __repr__(self):
        return f"<Course {self.course_id} - {self.nom_course}>"


class Cheval(Base):
    """Table chevaux (partants d'une course)"""
    
    __tablename__ = 'chevaux'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    course_id = Column(Integer, ForeignKey('courses.id', ondelete='CASCADE'), nullable=False)
    
    # Identité
    numero = Column(Integer, nullable=False)
    nom = Column(String(100), nullable=False)
    
    # Caractéristiques
    age = Column(Integer, nullable=True)
    sexe = Column(String(10), nullable=True)  # M, F, H
    poids = Column(Float, nullable=True)  # kg
    corde = Column(Integer, nullable=True)
    
    # Performances
    forme = Column(String(50), nullable=True)  # Ex: "1p2p3p4a5p"
    gains_totaux = Column(Float, nullable=True)  # FCFA
    
    # Connections
    jockey = Column(String(100), nullable=True)
    entraineur = Column(String(100), nullable=True)
    proprietaire = Column(String(100), nullable=True)
    
    # Marché
    cote_affichee = Column(Float, nullable=True)
    cote_theorique = Column(Float, nullable=True)
    
    # Scores Hyperion
    score_historique = Column(Float, nullable=True)
    score_forme = Column(Float, nullable=True)
    score_terrain_distance = Column(Float, nullable=True)
    score_handicap = Column(Float, nullable=True)
    score_fraicheur = Column(Float, nullable=True)
    score_global = Column(Float, nullable=True)
    
    # Statut filtrage
    filtre = Column(Boolean, default=False)  # True = éliminé par filtre
    motif_elimination = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relations
    course = relationship("Course", back_populates="chevaux")
    
    # Indexes
    __table_args__ = (
        Index('idx_cheval_course_numero', 'course_id', 'numero'),
        UniqueConstraint('course_id', 'numero', name='uq_course_cheval'),
    )
    
    def __repr__(self):
        return f"<Cheval {self.numero} - {self.nom}>"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convertit en dictionnaire"""
        return {
            'numero': self.numero,
            'nom': self.nom,
            'age': self.age,
            'sexe': self.sexe,
            'poids': self.poids,
            'corde': self.corde,
            'forme': self.forme,
            'gains_totaux': self.gains_totaux,
            'jockey': self.jockey,
            'entraineur': self.entraineur,
            'cote_affichee': self.cote_affichee,
            'cote_theorique': self.cote_theorique,
            'score_global': self.score_global,
            'filtre': self.filtre,
            'motif_elimination': self.motif_elimination
        }


class Prediction(Base):
    """Table prédictions Hyperion"""
    
    __tablename__ = 'predictions'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    course_id = Column(Integer, ForeignKey('courses.id', ondelete='CASCADE'), nullable=False)
    
    # Métadonnées prédiction
    date_prediction = Column(DateTime, default=datetime.utcnow, nullable=False)
    version_hyperion = Column(String(20), nullable=False)
    
    # Consensus Monte Carlo
    nb_simulations = Column(Integer, nullable=False)
    seed_monte_carlo = Column(Integer, nullable=True)
    simulations_raw = Column(JSON, nullable=True)  # Liste des 100 simulations
    
    # Top 5 Final (Meta-Consensus)
    top5_final = Column(JSON, nullable=False)
    # Format: [
    #   {"position": 1, "numero": 4, "nom": "HOOPER", "meta_score": 0.87, "robuste": true},
    #   ...
    # ]
    
    # Scores consensus
    score_confiance_global = Column(Float, nullable=True)  # 0-1
    score_stabilite = Column(Float, nullable=True)  # 0-1
    
    # Consensus interne (variantes)
    consensus_interne = Column(JSON, nullable=True)
    # Format: {"variante_1": [4,7,2,9,1], "variante_2": [...], ...}
    
    # Consensus externe (sources experts)
    consensus_externe = Column(JSON, nullable=True)
    # Format: [
    #   {"source": "Equidia", "top5": [7,4,11,2,9], "url": "..."},
    #   ...
    # ]
    
    # Expected Value & Kelly
    ev_kelly_data = Column(JSON, nullable=True)
    # Format: {
    #   "4": {"ev": 0.15, "kelly": 0.03, "mise_1k": 30, "mise_10k": 300},
    #   ...
    # }
    
    # Recommandations
    combinaison_principale = Column(String(50), nullable=True)  # Ex: "4-7-2"
    combinaison_alternative = Column(String(50), nullable=True)  # Ex: "4-7-11"
    
    # Niveau alerte HADES
    niveau_alerte_hades = Column(String(10), nullable=True)  # green, yellow, red
    
    # Rapport Telegram
    rapport_telegram_sent = Column(Boolean, default=False)
    rapport_telegram_timestamp = Column(DateTime, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relations
    course = relationship("Course", back_populates="predictions")
    
    # Index
    __table_args__ = (
        Index('idx_prediction_date', 'date_prediction'),
    )
    
    def __repr__(self):
        return f"<Prediction course_id={self.course_id} date={self.date_prediction}>"
    
    def get_top5_numeros(self) -> List[int]:
        """Retourne liste numéros chevaux top 5"""
        if not self.top5_final:
            return []
        return [cheval['numero'] for cheval in self.top5_final]


class ResultatReel(Base):
    """Table résultats réels courses (pour backtesting)"""
    
    __tablename__ = 'resultats_reels'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    course_id = Column(Integer, ForeignKey('courses.id', ondelete='CASCADE'), nullable=False, unique=True)
    
    # Arrivée officielle
    ordre_arrivee = Column(JSON, nullable=False)
    # Format: [4, 7, 12, 2, 9, ...]  (numéros chevaux dans l'ordre)
    
    # Vainqueur
    numero_gagnant = Column(Integer, nullable=False)
    nom_gagnant = Column(String(100), nullable=False)
    
    # Top 3
    top3 = Column(JSON, nullable=False)
    # Format: [4, 7, 12]
    
    # Non-partants / Disqualifiés
    non_partants = Column(JSON, nullable=True)  # Liste numéros
    disqualifies = Column(JSON, nullable=True)  # Liste numéros
    
    # Rapports PMU (optionnel)
    rapports = Column(JSON, nullable=True)
    # Format: {"simple_gagnant": 3.5, "simple_place": [2.1, 3.2, 5.0], ...}
    
    # Source résultat
    source_url = Column(String(500), nullable=True)
    
    # Timestamps
    date_saisie = Column(DateTime, default=datetime.utcnow)
    date_course_reelle = Column(DateTime, nullable=True)
    
    # Relations
    course = relationship("Course", back_populates="resultats")
    
    def __repr__(self):
        return f"<ResultatReel course_id={self.course_id} gagnant={self.numero_gagnant}>"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convertit en dictionnaire"""
        return {
            'ordre_arrivee': self.ordre_arrivee,
            'numero_gagnant': self.numero_gagnant,
            'nom_gagnant': self.nom_gagnant,
            'top3': self.top3,
            'non_partants': self.non_partants,
            'disqualifies': self.disqualifies,
            'rapports': self.rapports
        }


class PerformanceModele(Base):
    """Table performances modèle (backtesting agrégé)"""
    
    __tablename__ = 'performances_modeles'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Période
    date_debut = Column(DateTime, nullable=False)
    date_fin = Column(DateTime, nullable=False)
    nb_courses = Column(Integer, nullable=False)
    
    # Métriques précision
    precision_top3 = Column(Float, nullable=True)  # % chevaux prédits dans top 3 réel
    precision_top5 = Column(Float, nullable=True)
    precision_gagnant = Column(Float, nullable=True)  # % prédictions position 1 correctes
    
    # Métriques positionnelles
    precision_position_1 = Column(Float, nullable=True)
    precision_position_2 = Column(Float, nullable=True)
    precision_position_3 = Column(Float, nullable=True)
    
    # ROI simulé
    roi_simule = Column(Float, nullable=True)  # Basé sur mises Kelly théoriques
    gain_simule_total = Column(Float, nullable=True)
    perte_simulee_totale = Column(Float, nullable=True)
    
    # Robustesse
    taux_predictions_robustes = Column(Float, nullable=True)  # % avec meta_score > 0.80
    
    # Comparaison sources externes
    taux_superiorite_vs_externe = Column(Float, nullable=True)  # % courses meilleures qu'experts
    
    # Détails JSON
    details_json = Column(JSON, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Index
    __table_args__ = (
        Index('idx_perf_periode', 'date_debut', 'date_fin'),
    )
    
    def __repr__(self):
        return f"<PerformanceModele {self.date_debut} → {self.date_fin} ({self.nb_courses} courses)>"


class SignalManipulation(Base):
    """Table signaux anti-manipulation HADES"""
    
    __tablename__ = 'signaux_manipulation'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    course_id = Column(Integer, ForeignKey('courses.id', ondelete='CASCADE'), nullable=False)
    
    # Cheval concerné
    cheval_numero = Column(Integer, nullable=False)
    cheval_nom = Column(String(100), nullable=True)
    
    # Type signal
    type_signal = Column(String(50), nullable=False)
    # Valeurs possibles: 
    # - "ECART_COTE"
    # - "MOUVEMENT_SUSPECT"
    # - "FAVORI_ARTIFICIEL"
    # - "INCOHERENCE_DONNEES"
    
    # Niveau alerte
    niveau = Column(String(10), nullable=False)  # green, yellow, red
    
    # Message descriptif
    message = Column(Text, nullable=False)
    
    # Données contextuelles
    cote_affichee = Column(Float, nullable=True)
    cote_theorique = Column(Float, nullable=True)
    ecart_pct = Column(Float, nullable=True)
    
    # Données temporelles (si scraping temps réel)
    cote_historique = Column(JSON, nullable=True)
    # Format: [{"timestamp": "...", "cote": 4.5}, ...]
    
    # Timestamps
    detected_at = Column(DateTime, default=datetime.utcnow)
    
    # Relations
    course = relationship("Course", back_populates="signaux_hades")
    
    # Index
    __table_args__ = (
        Index('idx_signal_course_niveau', 'course_id', 'niveau'),
    )
    
    def __repr__(self):
        return f"<SignalManipulation {self.type_signal} - Cheval {self.cheval_numero} ({self.niveau})>"


class CacheSimulation(Base):
    """Table cache simulations Monte Carlo (optimisation)"""
    
    __tablename__ = 'cache_simulations'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Clé unique simulation
    course_id_hash = Column(String(64), unique=True, nullable=False, index=True)
    # Hash basé sur course_id + configuration scoring
    
    # Seed Monte Carlo
    seed = Column(Integer, nullable=False)
    
    # Résultats simulations
    simulations_json = Column(JSON, nullable=False)
    # Format: [
    #   {"iteration": 1, "top5": [4,7,2,9,1]},
    #   ...
    # ]
    
    # Statistiques agrégées
    stats_json = Column(JSON, nullable=True)
    # Format: {
    #   "4": {"confiance_mc": 0.87, "prob_gagnant": 0.45, ...},
    #   ...
    # }
    
    # Métadonnées
    nb_simulations = Column(Integer, nullable=False)
    variance_std = Column(Float, nullable=False)
    
    # TTL
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    
    # Index
    __table_args__ = (
        Index('idx_cache_expires', 'expires_at'),
    )
    
    def is_expired(self) -> bool:
        """Vérifie si le cache est expiré"""
        return datetime.utcnow() > self.expires_at
    
    def __repr__(self):
        return f"<CacheSimulation hash={self.course_id_hash[:8]}... seed={self.seed}>"
