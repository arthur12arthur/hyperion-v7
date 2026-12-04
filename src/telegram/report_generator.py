"""
Hyperion V7 - Générateur de Rapport Telegram
Formate et envoie le rapport complet d'une course
"""

import html
from typing import Dict, Any, List, Optional
from datetime import datetime

from ..utils.logger import logger


class ReportGenerator:
    """Génère les rapports Telegram formatés Hyperion V7"""

    # ─────────────────────────────────────────
    # RAPPORT PRINCIPAL PAR COURSE
    # ─────────────────────────────────────────

    def build_course_report(
        self,
        course: Dict[str, Any],
        top5_final: List[Dict[str, Any]],
        hades_result: Dict[str, Any],
        ev_kelly_data: Dict[str, Any],
        rapport_gemini: Optional[str] = None
    ) -> List[str]:
        """
        Construit les messages Telegram pour une course complète.

        Retourne une liste de messages (Telegram limite à 4096 chars chacun).

        Args:
            course: Infos course
            top5_final: Top 5 méta-fusionné
            hades_result: Résultat analyse HADES
            ev_kelly_data: Résultat EV/Kelly
            rapport_gemini: Analyse narrative Gemini

        Returns:
            Liste de messages HTML à envoyer séquentiellement
        """
        messages = []

        # ── MESSAGE 1 : En-tête + Top 5 ──
        messages.append(self._build_header_and_top5(course, top5_final, hades_result))

        # ── MESSAGE 2 : Analyse financière ──
        from ..financial.ev_kelly import EVKellyCalculator
        ev_calc = EVKellyCalculator()
        financial_msg = ev_calc.format_financial_summary(ev_kelly_data, top3_only=True)
        messages.append(financial_msg)

        # ── MESSAGE 3 : Analyse Gemini (si disponible) ──
        if rapport_gemini:
            gemini_msg = (
                f"🤖 <b>ANALYSE GEMINI</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{html.escape(str(rapport_gemini[:2800]))}"
            )
            messages.append(gemini_msg)

        return messages

    def _build_header_and_top5(
        self,
        course: Dict[str, Any],
        top5_final: List[Dict[str, Any]],
        hades_result: Dict[str, Any]
    ) -> str:
        """En-tête course + Top 5 + niveau HADES"""
        hippodrome = html.escape(str(course.get('hippodrome', '?')))
        heure = html.escape(str(course.get('heure') or ''))
        distance = course.get('distance') or '?'
        nb_partants = course.get('nb_partants') or len(course.get('chevaux', []))
        nom_course = html.escape(str(course.get('nom') or course.get('id_course') or ''))

        # Niveau HADES
        niveau = hades_result.get('niveau_global', 'green')
        hades_emoji = {'green': '🟢', 'yellow': '🟡', 'red': '🔴'}.get(niveau, '🟢')
        nb_suspects = len(hades_result.get('chevaux_suspects', []))
        hades_line = (
            f"{hades_emoji} HADES : {'OK' if niveau == 'green' else f'{nb_suspects} suspect(s)'}\n"
        )

        # Top 5
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
        top5_lines = []
        for i, ch in enumerate(top5_final[:5]):
            medal = medals[i] if i < 5 else f"{i+1}."
            robuste = " 🛡️" if ch.get('robuste') else ""
            score = ch.get('meta_score', 0)
            nom_ch = html.escape(str(ch.get('nom', '?')))
            top5_lines.append(
                f"{medal} <b>N°{ch['numero']} {nom_ch}</b>{robuste} — {score:.2f}"
            )

        msg = (
            f"🏇 <b>{hippodrome}</b>"
            + (f" — {heure}" if heure else "")
            + f"\n<i>{nom_course}</i>\n"
            f"📏 {distance}m | {nb_partants} partants\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 <b>TOP 5 HYPERION V7</b>\n"
            + "\n".join(top5_lines) + "\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            + hades_line
            + f"<i>🛡️ = Cheval ROBUSTE (méta-score ≥ 80%)</i>"
        )

        return msg

    # ─────────────────────────────────────────
    # RÉSUMÉ JOURNALIER
    # ─────────────────────────────────────────

    def build_daily_summary(
        self,
        all_results: List[Dict[str, Any]],
        date_str: str,
        duree_sec: float
    ) -> str:
        """Résumé de fin de journée"""
        nb_courses = len(all_results)

        # Value bets du jour
        all_vb = []
        for r in all_results:
            vb = r.get('ev_kelly', {}).get('value_bets', [])
            if vb:
                hipp = r['course'].get('hippodrome', '?')
                for v in vb:
                    nom_ch = next(
                        (ch['nom'] for ch in r.get('top5_final', []) if ch['numero'] == v),
                        f"#{v}"
                    )
                    all_vb.append(f"  💎 {hipp} → {nom_ch}")

        # HADES alerts
        alerts = [
            r for r in all_results
            if r.get('hades', {}).get('niveau_global', 'green') != 'green'
        ]

        msg = (
            f"📊 <b>RÉSUMÉ HYPERION V7 — {date_str}</b>\n"
            f"{'═'*28}\n"
            f"🏇 Courses analysées : <b>{nb_courses}</b>\n"
            f"⏱️ Durée : <b>{duree_sec:.0f}s</b>\n"
        )

        if all_vb:
            msg += f"\n💎 <b>VALUE BETS du jour ({len(all_vb)}) :</b>\n"
            msg += "\n".join(html.escape(v) for v in all_vb[:5]) + "\n"

        if alerts:
            msg += f"\n⚠️ <b>Alertes HADES : {len(alerts)} course(s)</b>\n"
            for r in alerts[:3]:
                hipp = html.escape(str(r['course'].get('hippodrome', '?')))
                niv = r['hades']['niveau_global']
                e = '🔴' if niv == 'red' else '🟡'
                msg += f"  {e} {hipp}\n"

        if not all_vb and not alerts:
            msg += "\nℹ️ Pas de signal particulier aujourd'hui.\n"

        return msg

    # ─────────────────────────────────────────
    # MESSAGES SYSTÈME
    # ─────────────────────────────────────────

    def build_start_message(self, nb_courses: int, date_str: str, run_id: str) -> str:
        return (
            f"🚀 <b>HYPERION V7 — DÉMARRAGE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 Date : <b>{date_str}</b>\n"
            f"🏇 Courses : <b>{nb_courses}</b>\n"
            f"⏱️ {datetime.now().strftime('%H:%M:%S')}\n"
            f"<code>Run #{run_id}</code>"
        )

    def build_error_message(self, context: str, error: str) -> str:
        return (
            f"❌ <b>ERREUR HYPERION</b>\n"
            f"📍 <code>{html.escape(str(context))}</code>\n"
            f"💬 <code>{html.escape(str(error[:300]))}</code>\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S')}"
        )

    def build_no_courses_message(self, date_str: str) -> str:
        return f"ℹ️ <b>HYPERION V7</b>\nAucun programme LONAB pour le <b>{date_str}</b>."
