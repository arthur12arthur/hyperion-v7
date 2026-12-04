from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.consensus.internal_consensus import InternalConsensusBuilder
from src.consensus.external_consensus import ExternalConsensusBuilder
from src.consensus.meta_fusion import MetaFusion
from src.hades.anti_manipulation import HADESModule
from src.financial.ev_kelly import EVKellyCalculator


def test_internal_consensus():
    builder = InternalConsensusBuilder()
    chevaux = [
        {"numero": i, "nom": f"H{i}", "cote": 2.0 + i, "forme": f"{min(i,6)}p2p", "gains_totaux": 50000 // i}
        for i in range(1, 7)
    ]
    res = builder.build_consensus(chevaux, {"distance": 2100})
    assert len(res["consensus_borda"]) == 5
    assert builder.build_consensus([], {})["consensus_borda"] == []


def test_external_consensus_model_fallback_and_none_date(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        RuntimeError("404 model not found"),
        SimpleNamespace(text='{"sources":[{"nom":"Equidia","url":"https://equidia.fr","top5":[1,2,3,4,5]}]}'),
    ]

    with patch("src.consensus.external_consensus.genai.Client", return_value=mock_client):
        ext = ExternalConsensusBuilder()
        res = ext.collect_external_pronostics({"id_course": "R1C1", "hippodrome": "Vincennes", "date": None})

    assert res["nb_sources"] == 1
    assert res["aggregation"]["consensus_externe"] == [1, 2, 3, 4, 5]


def test_meta_fusion_without_external_does_not_halve_scores():
    fusion = MetaFusion()
    consensus_mc = [
        {"numero": 1, "nom": "Alpha", "confiance_mc": 0.90},
        {"numero": 2, "nom": "Beta", "confiance_mc": 0.80},
        {"numero": 3, "nom": "Gamma", "confiance_mc": 0.60},
        {"numero": 4, "nom": "Delta", "confiance_mc": 0.40},
        {"numero": 5, "nom": "Epsilon", "confiance_mc": 0.30},
    ]
    sims = [{"top5": [1, 2, 3, 4, 5]} for _ in range(10)]
    top5 = fusion.fuse(consensus_mc, [1, 2, 3, 4, 5], {}, sims)
    assert top5[0]["numero"] == 1
    assert top5[0]["meta_score"] == 0.9
    assert top5[0]["robuste"] is True


def test_hades_and_ev_kelly_html():
    hades = HADESModule()
    chevaux = [
        {"numero": 1, "nom": "A & B", "cote": 10.0, "cote_theorique": 4.0},
        {"numero": 2, "nom": "C < D", "cote": "3.5"},
    ]
    mc = [{"numero": 1, "prob_gagnant_mc": 0.05}, {"numero": 2, "prob_gagnant_mc": 0.30}]
    ext = {"chevaux_stats": {1: {"external_frequency": 0.75}}}

    h_res = hades.analyze(chevaux, mc, ext)
    assert h_res["niveau_global"] == "red"
    assert len(h_res["signaux"]) == 2

    ev = EVKellyCalculator()
    top5 = [
        {"numero": 1, "nom": "A & B", "meta_score": 0.60, "score_mc": 0.80},
        {"numero": 2, "nom": "C < D", "meta_score": 0.45, "score_mc": 0.50},
    ]
    ev_res = ev.calculate_all(top5, chevaux)
    assert 1 in ev_res["value_bets"]
    summary_html = ev.format_financial_summary(ev_res)
    assert "<b>" in summary_html
    assert "**" not in summary_html
    assert "A &amp; B" in summary_html
