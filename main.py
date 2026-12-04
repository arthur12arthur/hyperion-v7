"""
Hyperion V7 - Orchestrateur Principal
Pipeline 12 étapes : LONAB → Gemini → Filtre → Scoring →
Monte Carlo → Consensus Interne → Consensus Externe →
Méta-Fusion → HADES → EV/Kelly → SQLite → Telegram
"""

import os
import re
import sys
import time
import json
from datetime import datetime, date
from typing import List, Dict, Any, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.utils.config import config
from src.utils.logger import logger, log_success, log_warning, log_error
from src.filter.hyperion_filter import HyperionFilter
from src.scoring.base_scorer import BaseScorer
from src.scoring.monte_carlo import MonteCarloSimulator
from src.consensus.internal_consensus import InternalConsensusBuilder
from src.consensus.meta_fusion import MetaFusion
from src.hades.anti_manipulation import HADESModule
from src.financial.ev_kelly import EVKellyCalculator
from src.telegram.bot import TelegramBot
from src.telegram.report_generator import ReportGenerator
from src.reports.rapport_generator import RapportGenerator

# ─────────────────────────────────────────────
#  Imports critiques — échec = arrêt immédiat
# ─────────────────────────────────────────────
try:
    from src.scraper.lonab_scraper import LONABScraper, ScraperStatus
except ImportError as e:
    print(f"[FATAL] LONABScraper manquant : {e}", file=sys.stderr)
    sys.exit(3)

try:
    from src.scraper.gemini_extractor import GeminiExtractor
except ImportError as e:
    print(f"[FATAL] GeminiExtractor manquant : {e}", file=sys.stderr)
    print("[FATAL] Vérifiez que 'google-genai' est dans requirements.txt", file=sys.stderr)
    sys.exit(3)

# ─────────────────────────────────────────────
#  Imports optionnels (dégradation acceptable)
# ─────────────────────────────────────────────
try:
    from src.consensus.external_consensus import ExternalConsensusBuilder
    EXTERNAL_CONSENSUS_AVAILABLE = True
except ImportError as e:
    EXTERNAL_CONSENSUS_AVAILABLE = False
    log_warning(f"⚠️ Consensus externe non disponible — fonctionnement sans\n   Raison : {e}")

try:
    from src.database.manager import DatabaseManager
    DB_AVAILABLE = True
except ImportError as e:
    DB_AVAILABLE = False
    log_warning(f"⚠️ DatabaseManager non disponible — SQLite désactivé\n   Raison : {e}")


class HyperionPipeline:
    """Orchestrateur principal Hyperion V7"""

    def __init__(self, debug_mode: bool = False):
        logger.info("Initialisation HyperionPipeline V7...")

        self.debug_mode = bool(debug_mode)

        self.scraper   = LONABScraper()
        self.extractor = GeminiExtractor()

        # transmettre le mode debug au filtre pour le dry-run/diagnostic
        self.filtre            = HyperionFilter(debug=self.debug_mode)
        self.scorer            = BaseScorer()
        self.monte_carlo       = MonteCarloSimulator()
        self.consensus_interne = InternalConsensusBuilder()
        self.meta_fusion       = MetaFusion()
        self.hades             = HADESModule()
        self.ev_kelly          = EVKellyCalculator()

        self.consensus_externe = ExternalConsensusBuilder() if EXTERNAL_CONSENSUS_AVAILABLE else None

        self.rapport_gen = RapportGenerator()
        self.report_gen  = ReportGenerator()
        self.telegram    = TelegramBot()

        # Instanciation protégée : DB_AVAILABLE confirme que l'import a réussi,
        # mais SQLAlchemy peut manquer et lever une ImportError dans __init__.
        if DB_AVAILABLE:
            try:
                self.db = DatabaseManager()
            except (ImportError, Exception) as e:
                log_warning(f"⚠️ DatabaseManager non instanciable — SQLite désactivé\n   Raison : {e}")
                self.db = None
        else:
            self.db = None

        self.max_courses            = config.get('pipeline.max_courses_par_jour', 20)
        self.use_external_consensus = config.get('pipeline.use_external_consensus', True)
        self.use_gemini_rapport     = config.get('pipeline.generate_rapport_gemini', True)

        log_success("✅ HyperionPipeline V7 prêt")

    # ═══════════════════════════════════════════════════════════════[...]
    #  POINT D'ENTRÉE PRINCIPAL
    # ═══════════════════════════════════════════════════════════════[...]

    def run(self, target_date: Optional[date] = None) -> Dict[str, Any]:
        start_time  = time.time()
        target_date = target_date or date.today()
        date_str    = target_date.strftime("%d/%m/%Y")
        run_id      = datetime.now().strftime("%Y%m%d_%H%M")

        logger.info(f"HYPERION V7 — {date_str} (run {run_id})")

        summary = {
            'date':          date_str,
            'run_id':        run_id,
            'started_at':    datetime.now().isoformat(),
            'nb_courses':    0,
            'nb_pronostics': 0,
            'errors':        [],
            'results':       []
        }

        logger.info("Étape 1/12 : Téléchargement programme LONAB...")
        scraper_result = self._scrape_lonab(target_date)

        if scraper_result['status'] == 'unavailable':
            msg = f"❌ Scraper LONAB indisponible : {scraper_result['reason']}"
            log_error(msg)
            self.telegram.send_message_sync(
                self.report_gen.build_error_message("LONABScraper", scraper_result['reason'])
            )
            summary['errors'].append(msg)
            self._save_local_json(summary, target_date)
            sys.exit(2)

        if scraper_result['status'] == 'not_found':
            logger.info(f"ℹ️ Aucun programme LONAB publié pour {date_str}")
            self.telegram.send_message_sync(
                self.report_gen.build_no_courses_message(date_str)
            )
            self._save_local_json(summary, target_date)
            return summary

        courses = scraper_result['courses'][:self.max_courses]
        summary['nb_courses'] = len(courses)

        self.telegram.send_message_sync(
            self.report_gen.build_start_message(len(courses), date_str, run_id)
        )

        all_results = []

        for i, course in enumerate(courses, 1):
            course_id  = course.get('id_course', f"R{i}")
            hippodrome = course.get('hippodrome', '?')
            logger.info(f"[{i}/{len(courses)}] {hippodrome} — {course_id}")

            # DEBUG: afficher nombre de chevaux et example (pour vérifier normalisation)
            try:
                nb_chevaux = len(course.get('chevaux', []))
            except Exception:
                nb_chevaux = 0
            logger.info(f"[DEBUG] Course {course_id}: nb_chevaux={nb_chevaux} sample_chevaux={course.get('chevaux', [])[:3]}")

            try:
                result = self._analyse_course(course)
                if result:
                    all_results.append(result)
                    summary['nb_pronostics'] += 1
                    self._send_course_telegram(result)
                    if self.db:
                        self._save_to_db(result, target_date)
            except Exception as e:
                log_warning(f"Erreur course {course_id} : {e}")
                summary['errors'].append(f"{course_id}: {str(e)[:100]}")

        duree = time.time() - start_time
        summary['results']      = all_results
        summary['duration_sec'] = round(duree, 1)
        summary['finished_at']  = datetime.now().isoformat()

        if all_results:
            self.telegram.send_message_sync(
                self.report_gen.build_daily_summary(all_results, date_str, duree)
            )

        log_success(
            f"PIPELINE TERMINÉ — Courses : {len(courses)} | "
            f"Pronostics : {len(all_results)} | "
            f"Durée : {duree:.0f}s | "
            f"Erreurs : {len(summary['errors'])}"
        )

        self._save_local_json(summary, target_date)
        return summary

    # ═══════════════════════════════════════════════════════════════[...]
    #  SCRAPING + EXTRACTION GEMINI
    # ═══════════════════════════════════════════════════════════════[...]

    def _scrape_lonab(self, target_date: date) -> Dict[str, Any]:
        try:
            target_dt = datetime.combine(target_date, datetime.min.time())
            result    = self.scraper.get_program_status(date=target_dt)

            if result.status == ScraperStatus.UNAVAILABLE:
                return {'status': 'unavailable', 'reason': result.reason, 'courses': []}

            if result.status == ScraperStatus.NOT_FOUND:
                return {'status': 'not_found', 'reason': result.reason, 'courses': []}

            logger.info("Étape 2/12 : Extraction des données via Gemini...")
            raw_data = self.extractor.extract_with_fallback(result.pdf_path, max_retries=2)

            if not raw_data:
                return {
                    'status': 'unavailable',
                    'reason': "Gemini n'a pas pu extraire les données du PDF",
                    'courses': []
                }

            courses = self._normalize_gemini_data(raw_data)

            if not courses:
                return {
                    'status': 'unavailable',
                    'reason': 'Données Gemini extraites mais structure invalide',
                    'courses': []
                }

            log_success(f"✅ {len(courses)} course(s) prête(s) pour analyse")
            return {'status': 'found', 'reason': '', 'courses': courses}

        except Exception as e:
            log_error(f"Exception inattendue dans _scrape_lonab : {e}")
            return {'status': 'unavailable', 'reason': str(e), 'courses': []}

    def _normalize_gemini_data(self, raw_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        courses = []

        if isinstance(raw_data, list):
            for i, item in enumerate(raw_data, 1):
                course = self._build_course_dict(item, index=i)
                if course:
                    courses.append(course)
            return courses

        if isinstance(raw_data, dict):
            if 'courses' in raw_data and isinstance(raw_data['courses'], list):
                for i, item in enumerate(raw_data['courses'], 1):
                    course = self._build_course_dict(item, index=i)
                    if course:
                        courses.append(course)
                return courses

            course = self._build_course_dict(raw_data, index=1)
            if course:
                courses.append(course)

        return courses

    @staticmethod
    def _parse_int(val: Any, default: Optional[int] = None) -> Optional[int]:
        if val is None or isinstance(val, bool):
            return default
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            return int(val)
        if isinstance(val, str):
            digits = ''.join(ch for ch in val if ch.isdigit())
            if digits:
                try:
                    return int(digits)
                except ValueError:
                    return default
        return default

    @staticmethod
    def _parse_float(val: Any, default: Optional[float] = None) -> Optional[float]:
        if val is None or isinstance(val, bool):
            return default
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            s = val.strip().replace(',', '.')
            m = re.search(r'\d+(?:\.\d+)?', s)
            if m:
                try:
                    return float(m.group(0))
                except ValueError:
                    return default
        return default

    def _build_course_dict(self, raw: Dict[str, Any], index: int) -> Optional[Dict[str, Any]]:
        try:
            if 'course' in raw and isinstance(raw['course'], dict):
                meta = raw['course']
                partants = (
                    raw.get('partants')
                    or raw.get('participants')
                    or raw.get('chevaux')
                    or meta.get('partants')
                    or meta.get('participants')
                    or meta.get('chevaux')
                    or []
                )
            else:
                meta = raw
                partants = (
                    raw.get('partants')
                    or raw.get('participants')
                    or raw.get('chevaux')
                    or []
                )

            if not isinstance(partants, list) or not partants:
                return None

            chevaux = []
            for idx_p, p in enumerate(partants, 1):
                if not isinstance(p, dict):
                    continue
                # Extraction robuste des gains : accepter plusieurs variantes de noms
                gains_val = (
                    p.get('gains_totaux') or p.get('gains') or p.get('gains_total') or
                    p.get('prize_money') or p.get('gainsTotal') or p.get('total_gains') or 0
                )
                gains_int = self._parse_int(gains_val, default=0) or 0
                numero = self._parse_int(p.get('numero'), default=idx_p) or idx_p

                cheval = {
                    'numero':       numero,
                    'nom':          p.get('nom') or f"Cheval {numero}",
                    'age':          self._parse_int(p.get('age')),
                    'sexe':         p.get('sexe'),
                    'poids':        self._parse_float(p.get('poids')),
                    'corde':        self._parse_int(p.get('corde')),
                    'forme':        p.get('forme') if isinstance(p.get('forme'), str) else (str(p.get('forme')) if p.get('forme') is not None else None),
                    'gains':        gains_int,
                    'gains_totaux': gains_int,   # clé utilisée par le filtre
                    'jockey':       p.get('jockey'),
                    'entraineur':   p.get('entraineur'),
                    'proprietaire': p.get('proprietaire'),
                    'cote':         self._parse_float(p.get('cote')),
                }
                chevaux.append(cheval)

            if not chevaux:
                return None

            nom_course = meta.get('nom') or meta.get('id') or meta.get('id_course') or f"Course_{index}"
            id_course = meta.get('id') or meta.get('nom') or meta.get('id_course') or f"Course_{index}"

            return {
                'id_course':   id_course,
                'nom':         nom_course,
                'hippodrome':  meta.get('hippodrome') or 'LONAB',
                'date':        meta.get('date'),
                'heure':       meta.get('heure'),
                'distance':    self._parse_int(meta.get('distance')),
                'terrain':     meta.get('terrain'),
                'discipline':  meta.get('discipline'),
                'nb_partants': self._parse_int(meta.get('nb_partants'), default=len(chevaux)) or len(chevaux),
                'chevaux':     chevaux,
            }

        except Exception as e:
            log_warning(f"Erreur normalisation course #{index} : {e}")
            return None

    # ═══════════════════════════════════════════════════════════════[...]
    #  ANALYSE D'UNE COURSE (étapes 3 à 11)
    # ═══════════════════════════════════════════════════════════════[...]

    def _analyse_course(self, course: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        chevaux = course.get('chevaux', [])
        if not chevaux:
            return None

        # DEBUG : inspecter structure chevaux reçus
        try:
            logger.info(f"[DEBUG _analyse_course] nombre chevaux = {len(chevaux)}")
            if len(chevaux) > 0:
                logger.info(f"[DEBUG _analyse_course] clefs cheval exemple = {list(chevaux[0].keys())}")
        except Exception as e:
            logger.info(f"[DEBUG _analyse_course] erreur debug: {e}")

        # Étape 3 : Filtre Hyperion
        chevaux_retenus, chevaux_elimines = self.filtre.filter_chevaux(chevaux)
        if not chevaux_retenus:
            return None

        # Étape 4 : Scoring multicritères
        chevaux_scores = self.scorer.score_chevaux(chevaux_retenus, course)

        # Étape 5 : Monte Carlo
        mc_result    = self.monte_carlo.simulate(chevaux_scores, course_id=course.get('id_course', 'default'))
        simulations  = mc_result.get('simulations', [])
        consensus_mc = mc_result.get('consensus', chevaux_scores[:5])

        # Étape 6 : Consensus Interne
        consensus_int   = self.consensus_interne.build_consensus(chevaux_scores, course)
        consensus_borda = consensus_int.get('consensus_borda', [])

        # Étape 7 : Consensus Externe (optionnel)
        external_aggregation = {}
        if self.consensus_externe and self.use_external_consensus:
            try:
                ext_result           = self.consensus_externe.collect_external_pronostics(course)
                external_aggregation = ext_result.get('aggregation', {})
            except Exception as e:
                log_warning(f"Consensus externe échoué : {e}")

        # Étape 8 : Méta-Fusion
        top5_final = self.meta_fusion.fuse(
            consensus_mc, consensus_borda, external_aggregation, simulations
        )

        # ── Enrichissement top5 avec données originales ──────────────────
        scores_par_numero = {ch['numero']: ch for ch in chevaux_scores}
        all_par_numero = {ch['numero']: ch for ch in chevaux}
        for ch in top5_final:
            original = scores_par_numero.get(ch['numero']) or all_par_numero.get(ch['numero'], {})
            if (not ch.get('nom') or str(ch.get('nom')).startswith('Cheval ')) and original.get('nom'):
                ch['nom'] = original['nom']
            ch.setdefault('cote',         original.get('cote'))
            ch.setdefault('forme',        original.get('forme'))
            ch.setdefault('score_global', original.get('score_global'))
            ch.setdefault('age',          original.get('age'))
            ch.setdefault('poids',        original.get('poids'))
            ch.setdefault('jockey',       original.get('jockey'))
        # ─────────────────────────────────────────────────────────────��[...]

        # Étape 9 : HADES
        hades_result = self.hades.analyze(chevaux, consensus_mc, external_aggregation)

        # Étape 10 : EV/Kelly
        ev_kelly_data = self.ev_kelly.calculate_all(top5_final, chevaux)

        # Étape 11 : Rapport Gemini
        rapport_gemini = None
        if self.use_gemini_rapport:
            try:
                pronostic_pour_rapport = {
                    'top5':      top5_final,
                    'elimines':  chevaux_elimines,
                    'confiance': self._compute_confiance(top5_final)
                }
                rapport_gemini = self.rapport_gen.generate(course, pronostic_pour_rapport)
            except Exception as e:
                log_warning(f"Rapport Gemini échoué : {e}")

        return {
            'course':         course,
            'chevaux_scores': chevaux_scores,
            'top5_final':     top5_final,
            'elimines':       chevaux_elimines,
            'hades':          hades_result,
            'ev_kelly':       ev_kelly_data,
            'rapport_gemini': rapport_gemini,
            'meta': {
                'nb_retenus':    len(chevaux_retenus),
                'nb_elimines':   len(chevaux_elimines),
                'nb_robustes':   sum(1 for ch in top5_final if ch.get('robuste')),
                'nb_value_bets': ev_kelly_data.get('nb_value_bets', 0)
            },
            'generated_at': datetime.now().isoformat()
        }

    # ═══════════════════════════════════════════════════════════════[...]
    #  ENVOI TELEGRAM
    # ═══════════════════════════════════════════════════════════════[...]

    def _send_course_telegram(self, result: Dict[str, Any]):
        try:
            messages = self.report_gen.build_course_report(
                course         = result['course'],
                top5_final     = result['top5_final'],
                hades_result   = result['hades'],
                ev_kelly_data  = result['ev_kelly'],
                rapport_gemini = result.get('rapport_gemini')
            )
            for msg in messages:
                self.telegram.send_message_sync(msg)
                time.sleep(0.5)
        except Exception as e:
            log_warning(f"Erreur envoi Telegram : {e}")

    # ═══════════════════════════════════════════════════════════════[...]
    #  BASE DE DONNÉES
    # ═══════════════════════════════════════════════════════════════[...]

    def _save_to_db(self, result: Dict[str, Any], target_date: date):
        try:
            self.db.save_pronostic(result, target_date)
        except Exception as e:
            log_warning(f"Erreur SQLite : {e}")

    # ═══════════════════════════════════════════════════════════════[...]
    #  UTILITAIRES
    # ═══════════════════════════════════════════════════════════════[...]

    def _compute_confiance(self, top5_final: List[Dict[str, Any]]) -> float:
        if not top5_final or len(top5_final) < 2:
            return 50.0
        s1 = top5_final[0].get('meta_score', 0)
        s2 = top5_final[1].get('meta_score', 0)
        return round(max(0.0, min(100.0, 50.0 + (s1 - s2) * 100)), 1)

    def _save_local_json(self, summary: Dict[str, Any], target_date: date):
        try:
            os.makedirs("outputs", exist_ok=True)
            filename = f"outputs/hyperion_{target_date.strftime('%Y%m%d')}.json"
            light = {
                'date':          summary['date'],
                'run_id':        summary.get('run_id'),
                'duration_sec':  summary.get('duration_sec'),
                'nb_courses':    summary['nb_courses'],
                'nb_pronostics': summary['nb_pronostics'],
                'errors':        summary['errors'],
                'top5_par_course': [
                    {
                        'course':        r['course'].get('id_course'),
                        'hippodrome':    r['course'].get('hippodrome'),
                        'top5':          [f"N{ch['numero']} {ch['nom']}" for ch in r['top5_final'][:5]],
                        'nb_value_bets': r['meta'].get('nb_value_bets', 0),
                        'hades_niveau':  r['hades'].get('niveau_global', 'green')
                    }
                    for r in summary.get('results', [])
                ]
            }
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(light, f, ensure_ascii=False, indent=2)
            log_success(f"Résumé sauvegardé : {filename}")
        except Exception as e:
            log_warning(f"Sauvegarde locale échouée : {e}")


# ════════════════════════════════════════════════════════════════�[...]
#  POINT D'ENTRÉE CLI
# ════════════════════════════════════════════════════════════════�[...]

def main():
    import argparse

    parser = argparse.ArgumentParser(description="Hyperion V7 — Analyse LONAB/PMU")
    parser.add_argument(
        '--date',
        type=str,
        help="Date cible au format YYYY-MM-DD (défaut : aujourd'hui)"
    )
    parser.add_argument(
        '--debug',
        action='store_true',
        help='Mode debug / dry-run : ne supprime aucun cheval et affiche des diagnostics'
    )
    args = parser.parse_args()

    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            print(f"[ERREUR] Format de date invalide : {args.date} (attendu YYYY-MM-DD)", file=sys.stderr)
            sys.exit(1)
    else:
        target_date = date.today()

    pipeline = HyperionPipeline(debug_mode=args.debug)
    result   = pipeline.run(target_date)

    if result['errors'] and result['nb_pronostics'] == 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
