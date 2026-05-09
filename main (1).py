"""
Hyperion V7 - Orchestrateur Principal
Pipeline 12 étapes : LONAB → Gemini → Filtre → Scoring →
Monte Carlo → Consensus Interne → Consensus Externe →
Méta-Fusion → HADES → EV/Kelly → SQLite → Telegram
"""

import os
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

# Imports optionnels
try:
    from src.scraper.lonab_scraper import LONABScraper
    from src.scraper.gemini_extractor import GeminiExtractor
    SCRAPER_AVAILABLE = True
except ImportError:
    SCRAPER_AVAILABLE = False
    log_warning("Scraper LONAB non disponible")

try:
    from src.consensus.external_consensus import ExternalConsensusBuilder
    EXTERNAL_CONSENSUS_AVAILABLE = True
except ImportError:
    EXTERNAL_CONSENSUS_AVAILABLE = False
    log_warning("Consensus externe non disponible")

try:
    from src.database.manager import DatabaseManager
    DB_AVAILABLE = True
except ImportError:
    DB_AVAILABLE = False
    log_warning("DatabaseManager non disponible — SQLite désactivé")


class HyperionPipeline:
    """Orchestrateur principal Hyperion V7"""

    def __init__(self):
        logger.info("Initialisation HyperionPipeline V7...")

        self.scraper = LONABScraper() if SCRAPER_AVAILABLE else None
        self.extractor = GeminiExtractor() if SCRAPER_AVAILABLE else None

        self.filtre = HyperionFilter()
        self.scorer = BaseScorer()
        self.monte_carlo = MonteCarloSimulator()
        self.consensus_interne = InternalConsensusBuilder()
        self.meta_fusion = MetaFusion()
        self.hades = HADESModule()
        self.ev_kelly = EVKellyCalculator()

        self.consensus_externe = ExternalConsensusBuilder() if EXTERNAL_CONSENSUS_AVAILABLE else None

        self.rapport_gen = RapportGenerator()
        self.report_gen = ReportGenerator()
        self.telegram = TelegramBot()

        self.db = DatabaseManager() if DB_AVAILABLE else None

        self.test_mode = os.environ.get('HYPERION_TEST_MODE') == '1'
        self.max_courses = config.get('pipeline.max_courses_par_jour', 20)
        self.use_external_consensus = config.get('pipeline.use_external_consensus', True)
        self.use_gemini_rapport = config.get('pipeline.generate_rapport_gemini', True)

        log_success("HyperionPipeline V7 pret")

    def run(self, target_date: Optional[date] = None) -> Dict[str, Any]:
        start_time = time.time()
        target_date = target_date or date.today()
        date_str = target_date.strftime("%d/%m/%Y")
        run_id = datetime.now().strftime("%Y%m%d_%H%M")

        logger.info(f"HYPERION V7 — {date_str} (run {run_id})")

        summary = {
            'date': date_str,
            'run_id': run_id,
            'started_at': datetime.now().isoformat(),
            'nb_courses': 0,
            'nb_pronostics': 0,
            'errors': [],
            'results': []
        }

        # Etape 1 : Scraping LONAB
        logger.info("Etape 1/12 : Telechargement programme LONAB...")
        courses = self._scrape_lonab(target_date)

        if not courses:
            logger.info(f"Aucun programme LONAB pour {date_str}")
            if not self.test_mode:
                self.telegram.send_message_sync(self.report_gen.build_no_courses_message(date_str))
            return summary

        courses = courses[:self.max_courses]
        summary['nb_courses'] = len(courses)

        if not self.test_mode:
            self.telegram.send_message_sync(
                self.report_gen.build_start_message(len(courses), date_str, run_id)
            )

        all_results = []

        for i, course in enumerate(courses, 1):
            course_id = course.get('id_course', f"R{i}")
            hippodrome = course.get('hippodrome', '?')
            logger.info(f"[{i}/{len(courses)}] {hippodrome} — {course_id}")

            try:
                result = self._analyse_course(course)
                if result:
                    all_results.append(result)
                    summary['nb_pronostics'] += 1
                    if not self.test_mode:
                        self._send_course_telegram(result)
                    if self.db:
                        self._save_to_db(result, target_date)
            except Exception as e:
                log_warning(f"Erreur course {course_id}: {e}")
                summary['errors'].append(f"{course_id}: {str(e)[:100]}")

        duree = time.time() - start_time
        summary['results'] = all_results
        summary['duration_sec'] = round(duree, 1)
        summary['finished_at'] = datetime.now().isoformat()

        if not self.test_mode and all_results:
            self.telegram.send_message_sync(
                self.report_gen.build_daily_summary(all_results, date_str, duree)
            )

        log_success(
            f"PIPELINE TERMINE — Courses: {len(courses)} | Pronostics: {len(all_results)} | "
            f"Duree: {duree:.0f}s | Erreurs: {len(summary['errors'])}"
        )

        self._save_local_json(summary, target_date)
        return summary

    def _analyse_course(self, course: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        chevaux = course.get('chevaux', [])
        if not chevaux:
            return None

        # Etape 3 : Filtre
        chevaux_retenus, chevaux_elimines = self.filtre.filter_chevaux(chevaux)
        if not chevaux_retenus:
            return None

        # Etape 4 : Scoring
        chevaux_scores = self.scorer.score_chevaux(chevaux_retenus, course)

        # Etape 5 : Monte Carlo
        mc_result = self.monte_carlo.simulate(chevaux_scores)
        simulations = mc_result.get('simulations', [])
        consensus_mc = mc_result.get('consensus', chevaux_scores[:5])

        # Etape 6 : Consensus Interne
        consensus_int = self.consensus_interne.build_consensus(chevaux_scores, course)
        consensus_borda = consensus_int.get('consensus_borda', [])

        # Etape 7 : Consensus Externe (optionnel)
        external_aggregation = {}
        if self.consensus_externe and self.use_external_consensus:
            try:
                ext_result = self.consensus_externe.collect_external_pronostics(course)
                external_aggregation = ext_result.get('aggregation', {})
            except Exception as e:
                log_warning(f"Consensus externe echoue: {e}")

        # Etape 8 : Meta-Fusion
        top5_final = self.meta_fusion.fuse(
            consensus_mc, consensus_borda, external_aggregation, simulations
        )

        # Etape 9 : HADES
        hades_result = self.hades.analyze(chevaux, consensus_mc, external_aggregation)

        # Etape 10 : EV/Kelly
        ev_kelly_data = self.ev_kelly.calculate_all(top5_final, chevaux)

        # Etape 11 : Rapport Gemini
        rapport_gemini = None
        if self.use_gemini_rapport:
            try:
                pronostic_pour_rapport = {
                    'top5': top5_final,
                    'elimines': chevaux_elimines,
                    'confiance': self._compute_confiance(top5_final)
                }
                rapport_gemini = self.rapport_gen.generate(course, pronostic_pour_rapport)
            except Exception as e:
                log_warning(f"Rapport Gemini echoue: {e}")

        return {
            'course': course,
            'top5_final': top5_final,
            'elimines': chevaux_elimines,
            'hades': hades_result,
            'ev_kelly': ev_kelly_data,
            'rapport_gemini': rapport_gemini,
            'meta': {
                'nb_retenus': len(chevaux_retenus),
                'nb_elimines': len(chevaux_elimines),
                'nb_robustes': sum(1 for ch in top5_final if ch.get('robuste')),
                'nb_value_bets': ev_kelly_data.get('nb_value_bets', 0)
            },
            'generated_at': datetime.now().isoformat()
        }

    def _scrape_lonab(self, target_date: date) -> List[Dict[str, Any]]:
        if not self.scraper:
            return []
        try:
            pdf_path = self.scraper.download_programme(target_date)
            if not pdf_path:
                return []
            courses = self.extractor.extract_courses(pdf_path)
            log_success(f"{len(courses)} course(s) extraite(s) depuis LONAB")
            return courses
        except Exception as e:
            log_error(f"Erreur scraping LONAB: {e}")
            if not self.test_mode:
                self.telegram.send_message_sync(
                    self.report_gen.build_error_message("LONABScraper", str(e))
                )
            return []

    def _send_course_telegram(self, result: Dict[str, Any]):
        try:
            messages = self.report_gen.build_course_report(
                course=result['course'],
                top5_final=result['top5_final'],
                hades_result=result['hades'],
                ev_kelly_data=result['ev_kelly'],
                rapport_gemini=result.get('rapport_gemini')
            )
            for msg in messages:
                self.telegram.send_message_sync(msg)
                time.sleep(0.5)
        except Exception as e:
            log_warning(f"Erreur envoi Telegram: {e}")

    def _save_to_db(self, result: Dict[str, Any], target_date: date):
        try:
            self.db.save_pronostic(result, target_date)
        except Exception as e:
            log_warning(f"Erreur SQLite: {e}")

    def _compute_confiance(self, top5_final: List[Dict[str, Any]]) -> float:
        if not top5_final or len(top5_final) < 2:
            return 50.0
        s1 = top5_final[0].get('meta_score', 0)
        s2 = top5_final[1].get('meta_score', 0)
        return round(max(0, min(100, 50.0 + (s1 - s2) * 100)), 1)

    def _save_local_json(self, summary: Dict[str, Any], target_date: date):
        try:
            os.makedirs("outputs", exist_ok=True)
            filename = f"outputs/hyperion_{target_date.strftime('%Y%m%d')}.json"
            light = {
                'date': summary['date'],
                'run_id': summary.get('run_id'),
                'duration_sec': summary.get('duration_sec'),
                'nb_courses': summary['nb_courses'],
                'nb_pronostics': summary['nb_pronostics'],
                'errors': summary['errors'],
                'top5_par_course': [
                    {
                        'course': r['course'].get('id_course'),
                        'hippodrome': r['course'].get('hippodrome'),
                        'top5': [f"N{ch['numero']} {ch['nom']}" for ch in r['top5_final'][:5]],
                        'nb_value_bets': r['meta'].get('nb_value_bets', 0),
                        'hades_niveau': r['hades'].get('niveau_global', 'green')
                    }
                    for r in summary.get('results', [])
                ]
            }
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(light, f, ensure_ascii=False, indent=2)
            log_success(f"Resume sauve : {filename}")
        except Exception as e:
            log_warning(f"Sauvegarde locale echouee: {e}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Hyperion V7 — Analyse LONAB/PMU")
    parser.add_argument('--date', type=str, help="Date YYYY-MM-DD (defaut: aujourd'hui)")
    parser.add_argument('--test', action='store_true', help="Mode test (sans Telegram/DB)")
    args = parser.parse_args()

    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            print(f"Format invalide : {args.date} (attendu YYYY-MM-DD)")
            sys.exit(1)
    else:
        target_date = date.today()

    if args.test:
        os.environ['HYPERION_TEST_MODE'] = '1'

    pipeline = HyperionPipeline()
    result = pipeline.run(target_date)

    sys.exit(1 if (result['errors'] and result['nb_pronostics'] == 0) else 0)


if __name__ == "__main__":
    main()
