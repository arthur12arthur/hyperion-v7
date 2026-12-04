"""
Hyperion V7 - Bot Telegram
Notifications courses + commandes utilisateur
"""

import asyncio
import html
import json
import os
from datetime import datetime
from typing import Dict, Any, List, Optional

import httpx

from ..utils.config import config
from ..utils.logger import logger, log_success, log_warning


class TelegramBot:
    """Bot Telegram pour notifications Hyperion"""

    BASE_URL = "https://api.telegram.org/bot{token}"

    def __init__(self):
        self.token = config.get('telegram.bot_token') or os.environ.get('TELEGRAM_BOT_TOKEN')
        self.chat_id = config.get('telegram.chat_id') or os.environ.get('TELEGRAM_CHAT_ID')

        if not self.token or not self.chat_id:
            log_warning("⚠️ Telegram non configuré (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID manquants)")
            self.enabled = False
        else:
            self.enabled = True
            self.api_url = self.BASE_URL.format(token=self.token)
            logger.info("✅ Bot Telegram initialisé")

    # ─────────────────────────────────────────
    # ENVOI MESSAGES
    # ─────────────────────────────────────────

    async def send_message(self, text: str, parse_mode: str = "HTML") -> bool:
        """Envoie un message texte"""
        if not self.enabled:
            logger.info(f"[TELEGRAM DÉSACTIVÉ] {text[:80]}...")
            return False

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": text,
                        "parse_mode": parse_mode,
                        "disable_web_page_preview": True
                    }
                )
                if resp.status_code == 200:
                    return True
                else:
                    log_warning(f"Telegram erreur {resp.status_code}: {resp.text[:200]}")
                    return False
        except Exception as e:
            log_warning(f"Telegram send_message exception: {e}")
            return False

    def send_message_sync(self, text: str, parse_mode: str = "HTML") -> bool:
        """Version synchrone (pour scripts non-async)"""
        try:
            try:
                asyncio.get_running_loop()
                has_running_loop = True
            except RuntimeError:
                has_running_loop = False

            if has_running_loop:
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    future = pool.submit(asyncio.run, self.send_message(text, parse_mode))
                    return future.result(timeout=20)
            else:
                return asyncio.run(self.send_message(text, parse_mode))
        except Exception as e:
            log_warning(f"send_message_sync: {e}")
            return False

    # ─────────────────────────────────────────
    # MESSAGES FORMATÉS
    # ─────────────────────────────────────────

    def notify_pipeline_start(self, nb_courses: int, date_str: str) -> bool:
        """Notification démarrage pipeline"""
        msg = (
            f"🚀 <b>HYPERION V7 — DÉMARRAGE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 Date : <b>{date_str}</b>\n"
            f"🏇 Courses à analyser : <b>{nb_courses}</b>\n"
            f"⏱️ Démarré : {datetime.now().strftime('%H:%M:%S')}"
        )
        return self.send_message_sync(msg)

    def notify_pipeline_end(self, nb_courses: int, nb_pronostics: int, duree_sec: float) -> bool:
        """Notification fin pipeline"""
        msg = (
            f"✅ <b>HYPERION V7 — TERMINÉ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🏇 Courses analysées : <b>{nb_courses}</b>\n"
            f"🎯 Pronostics générés : <b>{nb_pronostics}</b>\n"
            f"⏱️ Durée : <b>{duree_sec:.0f}s</b>\n"
            f"🕐 Terminé : {datetime.now().strftime('%H:%M:%S')}"
        )
        return self.send_message_sync(msg)

    def notify_course_result(self, course: Dict[str, Any], pronostic: Dict[str, Any]) -> bool:
        """
        Notification pronostic d'une course

        Args:
            course: Dict infos course
            pronostic: Dict résultat analyse
        """
        course_id = html.escape(str(course.get('id_course', 'N/A')))
        hippodrome = html.escape(str(course.get('hippodrome', 'N/A')))
        heure = html.escape(str(course.get('heure', '')))
        distance = course.get('distance', 0)
        nb_partants = course.get('nb_partants', 0)

        top5 = pronostic.get('top5', [])
        confiance = pronostic.get('confiance', 0)
        top5_str = self._format_top5(top5)

        # Emoji confiance
        if confiance >= 75:
            emoji_conf = "🟢"
        elif confiance >= 50:
            emoji_conf = "🟡"
        else:
            emoji_conf = "🔴"

        msg = (
            f"🏇 <b>{hippodrome}</b> — {heure}\n"
            f"📏 {distance}m | {nb_partants} partants\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 <b>TOP 5 HYPERION</b>\n"
            f"{top5_str}\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{emoji_conf} Confiance : <b>{confiance:.0f}%</b>\n"
            f"<code>#{course_id}</code>"
        )
        return self.send_message_sync(msg)

    def notify_rapport_gemini(self, cours_id: str, analyse: str) -> bool:
        """Envoie analyse Gemini (tronquée si trop longue)"""
        max_len = 3500
        if len(analyse) > max_len:
            analyse = analyse[:max_len] + "\n[...tronqué]"

        analyse_safe = html.escape(str(analyse))
        cours_id_safe = html.escape(str(cours_id))
        msg = (
            f"🤖 <b>ANALYSE GEMINI</b> — <code>{cours_id_safe}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{analyse_safe}"
        )
        return self.send_message_sync(msg)

    def notify_error(self, context: str, error_msg: str) -> bool:
        """Notification erreur critique"""
        msg = (
            f"❌ <b>ERREUR HYPERION</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📍 Contexte : <code>{html.escape(str(context))}</code>\n"
            f"💬 Erreur : <code>{html.escape(str(error_msg[:300]))}</code>\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S')}"
        )
        return self.send_message_sync(msg)

    def notify_no_courses(self, date_str: str) -> bool:
        """Notification aucune course trouvée"""
        msg = (
            f"ℹ️ <b>HYPERION V7</b>\n"
            f"Aucune course PMU trouvée pour le <b>{date_str}</b>."
        )
        return self.send_message_sync(msg)

    def notify_firestore_saved(self, nb_docs: int) -> bool:
        """Notification sauvegarde Firestore OK"""
        msg = f"💾 <b>Firestore</b> : {nb_docs} pronostic(s) sauvegardé(s) avec succès."
        return self.send_message_sync(msg)

    # ─────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────

    def _format_top5(self, top5: List[Dict[str, Any]]) -> str:
        """Formate top 5 pour message Telegram"""
        if not top5:
            return "Aucune donnée"

        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
        lines = []

        for i, cheval in enumerate(top5[:5]):
            medal = medals[i] if i < len(medals) else f"{i+1}."
            nom = html.escape(str(cheval.get('nom', f"#{cheval.get('numero', '?')}")))
            score = cheval.get('score_global', 0) or 0
            cote = cheval.get('cote', '?')
            lines.append(f"{medal} <b>{nom}</b> — {score:.1f}/10 (cote {cote})")

        return "\n".join(lines)

    def test_connection(self) -> bool:
        """Teste la connexion Telegram"""
        if not self.enabled:
            return False
        msg = f"✅ Hyperion V7 — Test connexion OK\n{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}"
        return self.send_message_sync(msg)
