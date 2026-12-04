from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import requests

from src.scraper.lonab_scraper import LONABScraper, ScraperStatus
from src.scraper.gemini_extractor import GeminiExtractor


def test_lonab_date_patterns_and_exact_match(tmp_path):
    scraper = LONABScraper()
    scraper.cache_dir = tmp_path

    html = """
    <html><body>
      <a href="/sites/default/files/JH_PMUB_DU_12-05_2026_0.pdf">Programme 12 mai</a>
      <a href="/sites/default/files/JH_PMUB_DU_13-05-2026.pdf">Programme 13 mai</a>
      <a href="/sites/default/files/prog_iso.pdf">Programme du 14/05/2026</a>
    </body></html>
    """

    assert scraper._find_pdf_url_for_date(html, datetime(2026, 5, 12)).endswith("12-05_2026_0.pdf")
    assert scraper._find_pdf_url_for_date(html, datetime(2026, 5, 13)).endswith("13-05-2026.pdf")
    assert scraper._find_pdf_url_for_date(html, datetime(2026, 5, 14)).endswith("prog_iso.pdf")
    # Aucune correspondance pour une autre date -> None (pas de faux fallback)
    assert scraper._find_pdf_url_for_date(html, datetime(2026, 5, 15)) is None


def test_lonab_fetch_retries_on_request_exception(tmp_path):
    scraper = LONABScraper()
    scraper.cache_dir = tmp_path
    scraper.retry_attempts = 3
    scraper.retry_delay = 0

    ok_resp = MagicMock(status_code=200, text="<html>ok</html>")
    with patch("src.scraper.lonab_scraper.requests.get", side_effect=[
        requests.exceptions.ConnectionError("reset"),
        requests.exceptions.Timeout("slow"),
        ok_resp,
    ]) as mock_get:
        html = scraper._fetch_index_page()

    assert html == "<html>ok</html>"
    assert mock_get.call_count == 3


def test_lonab_get_program_status_not_found(tmp_path):
    scraper = LONABScraper()
    scraper.cache_dir = tmp_path
    with patch.object(scraper, "_fetch_index_page", return_value="<html><body></body></html>"):
        res = scraper.get_program_status(datetime(2026, 12, 4))
    assert res.status == ScraperStatus.NOT_FOUND


def test_gemini_extractor_parse_and_validate(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    with patch("src.scraper.gemini_extractor.genai.Client"):
        ext = GeminiExtractor()

    fenced = SimpleNamespace(text='```json\n{"courses": [{"nom": "C1", "hippodrome": "Vincennes", "participants": [{"numero": 1, "nom": "A"}],}],}\n```')
    parsed = ext._parse_response(fenced)
    assert isinstance(parsed, dict)
    assert ext._validate_extracted_data(parsed) is True

    # Liste vide de partants -> invalide
    assert ext._validate_extracted_data({"courses": [{"nom": "C1", "partants": []}]}) is False
    # Format 'partants' valide
    assert ext._validate_extracted_data({"courses": [{"nom": "C1", "partants": [{"numero": 1, "nom": "B"}]}]}) is True


def test_gemini_extractor_model_fallback_and_file_cleanup(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    pdf = tmp_path / "prog.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%fake")

    mock_client = MagicMock()
    uploaded = SimpleNamespace(name="files/abc123", state=SimpleNamespace(name="ACTIVE"))
    mock_client.files.upload.return_value = uploaded
    mock_client.models.generate_content.side_effect = [
        RuntimeError("404 models/gemini-3.5-flash-lite is not found"),
        SimpleNamespace(text='{"courses": [{"id": "C1", "hippodrome": "LONAB", "partants": [{"numero": 1, "nom": "A"}]}]}'),
    ]

    with patch("src.scraper.gemini_extractor.genai.Client", return_value=mock_client):
        ext = GeminiExtractor()
        ext.requests_per_minute = 10000
        data = ext.extract_course_data(pdf)

    assert data is not None
    assert len(data["courses"]) == 1
    mock_client.files.delete.assert_called_once_with(name="files/abc123")
