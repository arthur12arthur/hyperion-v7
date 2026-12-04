from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.reports.rapport_generator import RapportGenerator
from src.telegram.bot import TelegramBot
from src.telegram.report_generator import ReportGenerator
from src.database.manager import DatabaseManager
from src.scraper.lonab_scraper import ScraperResult, ScraperStatus
import main as main_mod


def test_rapport_generator_fallback_and_gemini(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    rg_off = RapportGenerator()
    course = {"hippodrome": "Vincennes", "distance": 2700, "nb_partants": 14, "terrain": "Bon"}
    prono = {
        "top5": [
            {"numero": 1, "nom": "Alpha", "meta_score": 0.85, "robuste": True, "cote": 3.2, "forme": "1p2p"},
            {"numero": 2, "nom": "Beta", "meta_score": 0.72, "robuste": False, "cote": 5.0, "forme": "2p3p"},
        ],
        "elimines": [],
        "confiance": 63.0,
    }
    fallback_txt = rg_off.generate(course, prono)
    assert "Vincennes" in fallback_txt
    assert "Alpha" in fallback_txt

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(text="Analyse complète Gemini.")
    with patch("src.reports.rapport_generator.genai.Client", return_value=mock_client):
        rg_on = RapportGenerator()
        txt = rg_on.generate(course, prono)
    assert txt == "Analyse complète Gemini."


def test_telegram_html_escaping_and_sync(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    bot = TelegramBot()
    assert bot.send_message_sync("hello") is False

    rg = ReportGenerator()
    msgs = rg.build_course_report(
        course={"id_course": "C1 <Test>", "hippodrome": "A & B", "distance": 2400, "nb_partants": 12},
        top5_final=[{"numero": 1, "nom": "Horse <1>", "meta_score": 0.85, "robuste": True}],
        hades_result={"niveau_global": "green", "chevaux_suspects": []},
        ev_kelly_data={"chevaux": {}, "value_bets": []},
        rapport_gemini="Texte avec <tag> & symbole",
    )
    assert len(msgs) == 3
    assert "A &amp; B" in msgs[0]
    assert "Horse &lt;1&gt;" in msgs[0]
    assert "&lt;tag&gt; &amp; symbole" in msgs[2]


def test_database_save_pronostic_idempotent_on_rerun(tmp_path):
    db_file = tmp_path / "test.db"
    db = DatabaseManager(db_path=str(db_file))
    target = date(2026, 12, 4)

    result = {
        "course": {
            "id_course": "R1C1",
            "nom": "Prix Test",
            "hippodrome": "Vincennes",
            "distance": 2700,
            "nb_partants": 2,
            "chevaux": [
                {"numero": 1, "nom": "Alpha", "cote": 3.0, "gains": 50000},
                {"numero": 2, "nom": "Beta", "cote": 5.5, "gains": 20000},
            ],
        },
        "chevaux_scores": [
            {"numero": 1, "nom": "Alpha", "cote": 3.0, "gains_totaux": 50000, "score_global": 8.2},
            {"numero": 2, "nom": "Beta", "cote": 5.5, "gains_totaux": 20000, "score_global": 6.8},
        ],
        "top5_final": [{"numero": 1, "nom": "Alpha", "meta_score": 0.85, "robuste": True}],
        "hades": {
            "niveau_global": "yellow",
            "signaux": [{"cheval_numero": 2, "cheval_nom": "Beta", "type": "ECART_COTE", "niveau": "yellow", "message": "test"}],
        },
        "ev_kelly": {"chevaux": {}, "value_bets": [], "nb_value_bets": 0},
    }

    # Deux exécutions le même jour ne doivent pas lever IntegrityError
    db.save_pronostic(result, target)
    db.save_pronostic(result, target)

    stats = db.get_db_stats()
    assert stats["courses"] == 1
    assert stats["chevaux"] == 2
    assert stats["predictions"] == 2
    assert stats["signaux_hades"] == 2

    course_obj = db.get_course_by_id("20261204_R1C1")
    assert course_obj is not None
    signaux = db.get_signaux_by_course(course_obj.id)
    assert signaux[0].cheval_numero == 2


def test_pipeline_end_to_end(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)

    fake_pdf = tmp_path / "prog.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n%fake")

    fake_raw_gemini = {
        "courses": [
            {
                "id": "R1C1",
                "nom": "Prix de Test",
                "hippodrome": "Ouaga",
                "date": "2026-12-04",
                "heure": "14h00",
                "distance": "2400m",
                "participants": [
                    {"numero": i, "nom": f"Cheval_{i}", "cote": 2.0 + i, "forme": "1p2p3p", "gains": 50000, "age": 5, "poids": "58 kg", "corde": i}
                    for i in range(1, 8)
                ],
            }
        ]
    }

    with patch("src.scraper.gemini_extractor.genai.Client"), \
         patch("src.consensus.external_consensus.genai.Client"), \
         patch("src.reports.rapport_generator.genai.Client"):
        pipeline = main_mod.HyperionPipeline(debug_mode=False)

    pipeline.db = DatabaseManager(db_path=str(tmp_path / "hyperion.db"))
    pipeline.monte_carlo.nb_simulations = 100
    pipeline.scraper.get_program_status = MagicMock(
        return_value=ScraperResult(ScraperStatus.FOUND, pdf_path=fake_pdf, url="https://lonab.bf/test.pdf")
    )
    pipeline.extractor.extract_with_fallback = MagicMock(return_value=fake_raw_gemini)
    pipeline.consensus_externe.collect_external_pronostics = MagicMock(return_value={"sources": [], "aggregation": {}})
    pipeline.rapport_gen.generate = MagicMock(return_value="Rapport simulé OK.")

    summary = pipeline.run(date(2026, 12, 4))
    assert summary["nb_courses"] == 1
    assert summary["nb_pronostics"] == 1
    assert summary["errors"] == []
    assert (tmp_path / "outputs" / "hyperion_20261204.json").exists()
