from src.filter.hyperion_filter import HyperionFilter, FormuleBorda
from src.scoring.base_scorer import BaseScorer
from src.scoring.monte_carlo import MonteCarloSimulator


def _sample_chevaux():
    return [
        {"numero": 1, "nom": "Alpha", "cote": 2.5, "forme": "1p2p1p", "gains_totaux": 150000, "age": 5, "poids": 58.0, "corde": 2},
        {"numero": 2, "nom": "Beta", "cote": None, "forme": "3p4p2p", "gains_totaux": "80 000", "age": "4 ans", "poids": "57,5 kg", "corde": "4"},
        {"numero": 3, "nom": "Gamma", "cote": "6.5", "forme": "2p5p3p", "gains_totaux": 50000, "age": 6, "poids": 59.0, "corde": 5},
        {"numero": 4, "nom": "Delta", "cote": 12.0, "forme": "4p6p5p", "gains_totaux": 25000, "age": 7, "poids": 56.5, "corde": 7},
        {"numero": 5, "nom": "Epsilon", "cote": 85.0, "forme": "11p12p14p", "gains_totaux": 0, "age": 9, "poids": 61.0, "corde": 12},
        {"numero": 6, "nom": "Zeta", "cote": None, "forme": None, "gains_totaux": 0, "age": None, "poids": None, "corde": None},
    ]


def test_filter_handles_none_and_strings():
    f = HyperionFilter(debug=False)
    chevaux = _sample_chevaux()
    retenus, elimines = f.filter_chevaux(chevaux)
    assert len(retenus) >= f.min_chevaux_retenus
    assert len(retenus) + len(elimines) == len(chevaux)


def test_filter_debug_bypass():
    f = HyperionFilter(debug=True)
    chevaux = _sample_chevaux()
    retenus, elimines = f.filter_chevaux(chevaux)
    assert len(retenus) == len(chevaux)
    assert elimines == []


def test_borda_aggregation():
    rankings = [[4, 7, 2, 9, 1], [4, 2, 7, 1, 9], [7, 4, 2, 9, 1]]
    assert FormuleBorda.aggregate_rankings(rankings)[0] == 4


def test_base_scorer_handles_dirty_gemini_types():
    scorer = BaseScorer()
    chevaux = _sample_chevaux()
    scored = scorer.score_chevaux(chevaux, {"distance": "2400m"})
    assert len(scored) == len(chevaux)
    assert all(0 <= ch["score_global"] <= 10 for ch in scored)
    assert scored == sorted(scored, key=lambda x: x["score_global"], reverse=True)
    assert scorer.score_chevaux([], {}) == []


def test_monte_carlo_deterministic_per_course():
    scorer = BaseScorer()
    scored = scorer.score_chevaux(_sample_chevaux(), {"distance": 2400})
    mc = MonteCarloSimulator()
    mc.nb_simulations = 200

    res1 = mc.simulate(scored, course_id="R1C1")
    res2 = mc.simulate(scored, course_id="R1C1")
    assert res1["seed"] == res2["seed"]
    assert res1["consensus"] == res2["consensus"]
    assert len(res1["consensus"]) == 5
