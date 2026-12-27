"""web.dashboard -- pages HTML du dashboard (/dashboard/*) : serveurs, réglages, fonctionnalités,
permissions, templates, cases, appels, exports d'audit.

Extrait de main.py (étape 2b-2b). Ce module n'importe JAMAIS main.py (bot -> `core.bot`,
collections -> `core.col`). Les routes sont enregistrées par main.py via `routes.register(api)`
avec leurs noms d'endpoints d'origine (cf. web/routing.py) : les `url_for('dash_...')` des
templates continuent de fonctionner sans modification.
"""
import datetime
from functools import wraps
import secrets
import threading
import time

from flask import current_app, flash, jsonify, redirect, render_template, request, session, url_for

from audit_helpers.visuals import build_sparkline_svg
from audit_helpers.export_utils import _build_audit_csv_bytes, _build_audit_pdf_bytes
from catalogs.commands import COMMAND_TEMPLATES, MODERATION_COMMANDS
from catalogs.features import FEATURE_TOGGLES
from localization.i18n import TRANSLATIONS, current_lang, t
from helpers.utils import normalize_banned_word, normalize_domain, parse_lines_list
from web.dashboard_utils import (
    read_bounded_form_numbers, validate_channel_selection, validate_role_selection,
    is_safe_relative_redirect, build_feature_toggle_updates,
    build_settings_update_plan, get_template_role_names,
    build_template_command_role_mapping,
)
from web.auth import dash_guild_admin_required, dash_login_required, get_user_admin_guilds
from web.bot_service import get_bot_service
from web.routing import Routes

routes = Routes()


def _safe_next_url(default):
    """Cible de redirection tirée de ?next=, uniquement si c'est un chemin RELATIF de ce site.

    Sans ce filtre, `/dashboard/lang/fr?next=https://site-pirate` redirigerait n'importe qui vers
    un site externe (« open redirect », utile pour du phishing depuis un vrai lien Nexus).
    Refusés : URL absolues, `//hote` (protocole relatif), antislash, caractères de contrôle
    (les navigateurs ignorent tab/retour ligne : `/\t/hote` redevient `//hote`)."""
    target = request.args.get("next") or ""
    if is_safe_relative_redirect(target):
        return target
    return default


@routes.route("/dashboard/lang/<lang_code>", methods=["POST"])
def dash_set_lang(lang_code):
    if lang_code in TRANSLATIONS:
        session["lang"] = lang_code
    return redirect(_safe_next_url(url_for("dash_home")))


@routes.route("/dashboard/<guild_id>/presence/ping", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
def dash_presence_ping(guild_id):
    user = session.get("dash_user") or {}
    name = user.get("global_name") or user.get("username") or "?"
    try:
        get_bot_service().dashboard_presence_ping(guild_id, user.get("id"), name)
    except Exception:
        current_app.logger.warning("Dashboard presence ping unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return jsonify({"ok": True})


@routes.route("/dashboard/<guild_id>/presence/who", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
def dash_presence_who(guild_id):
    try:
        viewers = get_bot_service().dashboard_presence_viewers(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard presence viewer lookup unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return jsonify({"viewers": viewers})


# Valeurs par défaut utilisées à l'AFFICHAGE : le snapshot de configuration ne remplit les
# défauts qu'à la création d'un doc, donc un vieux serveur peut ne pas avoir
# certaines clés (ex: remindme_enabled est actif par défaut dans le code).
SETTINGS_DEFAULTS = {
    "automod_spam_count": 10, "automod_spam_window": 5, "automod_caps_ratio": 0.7,
    "automod_raid_count": 5, "automod_raid_window": 10,
    "mention_spam_threshold": 5, "media_flood_count": 5, "media_flood_window": 10,
    "auto_slowmode_threshold": 10, "auto_slowmode_window": 10,
    "auto_slowmode_seconds": 10, "auto_slowmode_duration_minutes": 5,
    "warn_escalation_enabled": False, "warn_mute_threshold": 3,
    "warn_mute_minutes": 10, "warn_kick_threshold": 5,
    "min_account_age_days": 0, "antinuke_threshold": 5,
    "quarantine_suspicion_days": 7, "quarantine_hold_minutes": 30,
}


FEATURE_DEFAULT_ENABLED = {"remindme_enabled": True}


# (clé de config = nom du champ de formulaire, type, min, max). Les minimums
# sont ceux des commandes /config ; les maximums sont des garde-fous de bon
# sens que les commandes Discord n'ont pas.
AUTOMOD_NUMBER_FIELDS = [
    ("automod_spam_count", int, 1, 1000), ("automod_spam_window", int, 1, 3600),
    ("automod_caps_ratio", float, 0.1, 1.0),
    ("automod_raid_count", int, 2, 1000), ("automod_raid_window", int, 2, 3600),
    ("mention_spam_threshold", int, 2, 100),
    ("media_flood_count", int, 2, 100), ("media_flood_window", int, 2, 3600),
    ("auto_slowmode_threshold", int, 3, 1000), ("auto_slowmode_window", int, 2, 3600),
    ("auto_slowmode_seconds", int, 1, 21600), ("auto_slowmode_duration_minutes", int, 1, 10080),
]


PROTECTION_NUMBER_FIELDS = [
    ("warn_mute_threshold", int, 1, 100), ("warn_mute_minutes", int, 1, 40320),
    ("warn_kick_threshold", int, 2, 200),
    ("min_account_age_days", int, 0, 365), ("antinuke_threshold", int, 2, 20),
]


QUARANTINE_NUMBER_FIELDS = [
    ("quarantine_suspicion_days", int, 1, 365), ("quarantine_hold_minutes", int, 1, 1440),
]


TEXT_CHANNEL_SETTINGS = ["welcome_channel_id", "appeal_channel_id", "boost_channel_id", "trap_channel_id"]
VOICE_CHANNEL_SETTINGS = ["member_count_channel_id", "jtc_channel_id"]


# Features qui ne font rien tant qu'un réglage n'est pas fait : la page
# Features affiche un avertissement (même piège que sur Discord, où activer
# sans configurer ne dit rien).
FEATURE_REQUIREMENTS = {
    "welcome_banner": (("welcome_channel_id",), "req_welcome_channel"),
    "verification": (("verified_role_id", "unverified_role_id"), "req_verification_roles"),
    "quarantine": (("quarantine_role_id", "quarantine_channel_id"), "req_quarantine"),
    "trap_channel": (("trap_channel_id",), "req_trap_channel"),
}


def _t_or(key, default):
    """Traduction si elle existe, sinon le texte par défaut (t() renverrait la clé brute)."""
    translations = TRANSLATIONS.get(session.get("lang", "en"), TRANSLATIONS["en"])
    return translations.get(key) or TRANSLATIONS["en"].get(key) or default


def _read_numbers(fields):
    """Read bounded numeric form fields; blank values remain unchanged."""
    try:
        return read_bounded_form_numbers(request.form, fields)
    except ValueError as exc:
        raise ValueError(str(exc))


def _read_channel(key, channels):
    """Validate a channel selection against this server's actual channels."""
    try:
        return validate_channel_selection(request.form.get(key, ""), channels)
    except ValueError as exc:
        raise ValueError(key) from exc


def _read_role(key, guild):
    """Validate a role selection against actual server roles, excluding @everyone."""
    try:
        return validate_role_selection(request.form.get(key, ""), guild)
    except ValueError as exc:
        raise ValueError(key) from exc




@routes.route("/dashboard/<guild_id>/features", methods=["GET", "POST"])
@dash_login_required
@dash_guild_admin_required
def dash_features_page(guild_id):
    """Équivalent web de /feature enable|disable|list -- construit depuis
    FEATURE_TOGGLES, donc tout nouveau toggle côté Discord apparaît ici tout seul."""
    try:
        service = get_bot_service()
        guild_name = service.guild_name(guild_id)
        cfg = service.dashboard_config_snapshot(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard features snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503

    def is_enabled(meta):
        return bool(cfg.get(meta["config_key"], FEATURE_DEFAULT_ENABLED.get(meta["config_key"], False)))

    if request.method == "POST":
        submitted_keys = {key for key in FEATURE_TOGGLES if f"feat__{key}" in request.form}
        updates, enabled_now, disabled_now = build_feature_toggle_updates(
            FEATURE_TOGGLES, cfg, submitted_keys, FEATURE_DEFAULT_ENABLED
        )
        try:
            if updates:
                service.dashboard_set_feature_toggles(guild_id, dict(updates))
        except Exception:
            current_app.logger.warning("Dashboard feature toggle update unavailable")
            return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
        if enabled_now or disabled_now:
            parts = []
            if enabled_now:
                parts.append("enabled: " + ", ".join(enabled_now))
            if disabled_now:
                parts.append("disabled: " + ", ".join(disabled_now))
            try:
                dash_log_action(guild_id, "Updated feature toggles", " | ".join(parts))
            except Exception:
                current_app.logger.warning("Dashboard feature toggle audit unavailable")
                flash(
                    "Features updated, but the audit log is temporarily unavailable."
                    if current_lang() == "en"
                    else "Fonctionnalités mises à jour, mais le journal d'audit est temporairement indisponible.",
                    "warning",
                )
            else:
                flash(t("flash_features_saved"))
        else:
            flash(t("flash_features_saved"))
        return redirect(url_for("dash_features_page", guild_id=guild_id))

    rows = []
    for key, meta in FEATURE_TOGGLES.items():
        requirement = FEATURE_REQUIREMENTS.get(key)
        needs = t(requirement[1]) if requirement and not all(cfg.get(k) for k in requirement[0]) else None
        rows.append({"key": key, "label": _t_or(f"feat_{key}", meta["label"]), "enabled": is_enabled(meta), "needs": needs})
    return render_template("features.html", guild_id=guild_id, guild_name=guild_name, rows=rows, user=session.get("dash_user"))


@routes.route("/dashboard/<guild_id>/settings", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
def dash_settings_page(guild_id):
    try:
        service = get_bot_service()
        snapshot = service.dashboard_settings_snapshot(guild_id)
        if snapshot is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        cfg = service.dashboard_config_snapshot(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard settings snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    values = {key: cfg.get(key, default) for key, default in SETTINGS_DEFAULTS.items()}
    user_id = (session.get("dash_user") or {}).get("id")
    return render_template(
        "settings.html", guild=snapshot, cfg=cfg, values=values,
        text_channels=snapshot["text_channels"],
        voice_channels=snapshot["voice_channels"],
        roles=snapshot["roles"],
        banned_words_text="\n".join(cfg.get("banned_words", [])),
        banned_domains_text="\n".join(cfg.get("banned_domains", [])),
        languages=sorted(TRANSLATIONS.keys()),
        is_owner=str(snapshot["owner_id"]) == str(user_id),
        user=session.get("dash_user"),
    )


@routes.route("/dashboard/<guild_id>/settings/<section>", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
def dash_settings_save(guild_id, section):
    """Une section = un formulaire = une sauvegarde indépendante (sauvegarder
    l'automod n'écrase jamais les champs d'une autre section)."""
    try:
        service = get_bot_service()
        guild = service.dashboard_settings_snapshot(guild_id)
        if guild is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        cfg = service.dashboard_config_snapshot(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard settings save snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    updates = {}
    try:
        if section == "automod":
            updates = _read_numbers(AUTOMOD_NUMBER_FIELDS)
        elif section == "protection":
            updates = _read_numbers(PROTECTION_NUMBER_FIELDS)
            updates["warn_escalation_enabled"] = "warn_escalation_enabled" in request.form
            mute_at = updates.get("warn_mute_threshold", cfg.get("warn_mute_threshold", 3))
            kick_at = updates.get("warn_kick_threshold", cfg.get("warn_kick_threshold", 5))
            # même règle que /config warnescalation : le kick vient toujours après le mute
            updates["warn_kick_threshold"] = max(mute_at + 1, kick_at)
        elif section == "channels":
            for key in TEXT_CHANNEL_SETTINGS:
                updates[key] = _read_channel(key, guild["text_channels"])
            for key in VOICE_CHANNEL_SETTINGS:
                updates[key] = _read_channel(key, guild["voice_channels"])
        elif section == "quarantine":
            updates = _read_numbers(QUARANTINE_NUMBER_FIELDS)
            updates["quarantine_role_id"] = _read_role("quarantine_role_id", guild)
            updates["quarantine_channel_id"] = _read_channel("quarantine_channel_id", guild["text_channels"])
        elif section == "verification":
            verified = _read_role("verified_role_id", guild)
            unverified = _read_role("unverified_role_id", guild)
            if verified is not None and verified == unverified:
                raise ValueError("verified_role_id")
            updates = {"verified_role_id": verified, "unverified_role_id": unverified}
        elif section == "lists":
            try:
                updates["banned_words"] = parse_lines_list(request.form.get("banned_words", ""), normalize_banned_word, 1000, 100)
            except ValueError:
                raise ValueError("banned_words")
            try:
                updates["banned_domains"] = parse_lines_list(request.form.get("banned_domains", ""), normalize_domain, 500, 253)
            except ValueError:
                raise ValueError("banned_domains")
        elif section == "language":
            if not dash_is_owner(guild):
                return jsonify({"error": "Server owner required"}), 403
            language = request.form.get("language", "")
            if language not in TRANSLATIONS:
                raise ValueError("language")
            updates["language"] = language
        else:
            return jsonify({"error": "Unknown settings section"}), 404
    except ValueError as e:
        flash(f"{t('flash_settings_invalid')} ({e})", f"error-{section}")
        return redirect(url_for("dash_settings_page", guild_id=guild_id) + f"#sec-{section}")

    writes, changes = build_settings_update_plan(updates, cfg, SETTINGS_DEFAULTS)
    write_map = dict(writes)
    completed_writes = 0
    try:
        if "language" in write_map:
            service.dashboard_set_language(guild_id, write_map.pop("language"))
            completed_writes += 1
        if "banned_words" in write_map or "banned_domains" in write_map:
            service.dashboard_set_moderation_lists(
                guild_id, write_map.pop("banned_words", None), write_map.pop("banned_domains", None)
            )
            completed_writes += 1
        numeric_keys = {
            "automod_spam_count", "automod_spam_window", "automod_caps_ratio",
            "automod_raid_count", "automod_raid_window", "mention_spam_threshold",
            "media_flood_count", "media_flood_window", "auto_slowmode_threshold",
            "auto_slowmode_window", "auto_slowmode_seconds", "auto_slowmode_duration_minutes",
            "warn_escalation_enabled", "warn_mute_threshold", "warn_mute_minutes",
            "warn_kick_threshold", "min_account_age_days", "antinuke_threshold",
            "quarantine_suspicion_days", "quarantine_hold_minutes",
        }
        numeric_updates = {key: value for key, value in write_map.items() if key in numeric_keys}
        remaining_updates = {key: value for key, value in write_map.items() if key not in numeric_keys}
        if numeric_updates:
            service.dashboard_update_numeric_settings(guild_id, numeric_updates)
            completed_writes += 1
        if remaining_updates:
            service.dashboard_update_resource_settings(guild_id, remaining_updates)
            completed_writes += 1
    except Exception:
        current_app.logger.warning("Dashboard settings save unavailable")
        if completed_writes:
            flash(
                "Some settings were saved before another update failed. Review this section."
                if current_lang() == "en"
                else "Certains paramètres ont été enregistrés avant l'échec d'une autre modification. Vérifiez cette section.",
                "warning",
            )
            return redirect(url_for("dash_settings_page", guild_id=guild_id) + f"#sec-{section}")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    if changes:
        try:
            dash_log_action(guild_id, f"Updated settings ({section})", "; ".join(changes)[:900])
        except Exception:
            # Settings have already been persisted; a failed audit write must not
            # turn the successful save into a retry-inducing service error.
            current_app.logger.warning("Dashboard settings audit unavailable")
            flash(
                "Settings saved, but the audit log is temporarily unavailable."
                if current_lang() == "en"
                else "Paramètres enregistrés, mais le journal d'audit est temporairement indisponible.",
                "warning",
            )
        else:
            flash(t("flash_settings_saved"), section)
    else:
        flash(t("flash_settings_saved"), section)
    return redirect(url_for("dash_settings_page", guild_id=guild_id) + f"#sec-{section}")


@routes.route("/dashboard/<guild_id>/templates", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
def dash_template_marketplace(guild_id):
    try:
        service = get_bot_service()
        guild_name = service.guild_name(guild_id)
        templates = service.dashboard_public_templates_snapshot()
    except Exception:
        current_app.logger.warning("Dashboard template marketplace unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return render_template("template_marketplace.html", guild_id=guild_id, guild_name=guild_name, templates=templates, user=session.get("dash_user"))


@routes.route("/dashboard/<guild_id>/templates/import/<code>", methods=["GET", "POST"])
@dash_login_required
@dash_guild_admin_required
def dash_template_import(guild_id, code):
    try:
        service = get_bot_service()
        guild = service.dashboard_settings_snapshot(guild_id)
        if guild is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        doc = service.dashboard_template_snapshot(code)
    except Exception:
        current_app.logger.warning("Dashboard template import snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    if not doc:
        flash("No template found with that code." if current_lang() == "en" else "Aucun template trouvé avec ce code.")
        return redirect(url_for("dash_template_marketplace", guild_id=guild_id))

    snapshot = doc.get("snapshot") or {}
    try:
        if not isinstance(snapshot, dict):
            raise ValueError("invalid template snapshot")
        command_roles_by_name = snapshot.get("command_roles_by_name", {})
        distinct_names = get_template_role_names(command_roles_by_name)
    except ValueError:
        flash("This template contains invalid role mappings." if current_lang() == "en" else "Ce template contient des associations de rôles invalides.")
        return redirect(url_for("dash_template_marketplace", guild_id=guild_id))

    if request.method == "POST":
        service = get_bot_service()
        submitted_mappings = {
            f"map__{i}": request.form.get(f"map__{i}", "")
            for i in range(len(distinct_names))
        }
        try:
            build_template_command_role_mapping(
                command_roles_by_name, submitted_mappings, guild.get("roles", []), {}
            )
        except ValueError:
            flash("One or more selected roles are invalid." if current_lang() == "en" else "Un ou plusieurs rôles sélectionnés sont invalides.")
            return redirect(url_for("dash_template_import", guild_id=guild_id, code=code))

        template_settings_applied = False
        completed_role_writes = 0
        try:
            service.dashboard_apply_template_snapshot(guild_id, snapshot)
            template_settings_applied = True
            current_command_roles = service.dashboard_config_snapshot(guild_id).get("command_roles", {}) or {}
            new_command_roles = build_template_command_role_mapping(
                command_roles_by_name, submitted_mappings, guild.get("roles", []), current_command_roles
            )
            # Command-role changes are owner-only in the Worker transport. Admins may
            # still import portable settings, but must not trigger rejected role writes.
            if dash_is_owner(guild):
                # Use dedicated owner-authorized operations; never generic config writes.
                for command in sorted(set(current_command_roles) | set(new_command_roles)):
                    current_role_ids = {int(role_id) for role_id in current_command_roles.get(command, [])}
                    new_role_ids = {int(role_id) for role_id in new_command_roles.get(command, [])}
                    for role_id in sorted(current_role_ids - new_role_ids):
                        service.dashboard_remove_command_role(guild_id, command, role_id)
                        completed_role_writes += 1
                    for role_id in sorted(new_role_ids - current_role_ids):
                        service.dashboard_add_command_role(guild_id, command, role_id)
                        completed_role_writes += 1
        except Exception:
            current_app.logger.warning("Dashboard template import write unavailable")
            if template_settings_applied or completed_role_writes:
                flash(
                    "Template settings were applied, but command-role changes may be incomplete. Review permissions."
                    if current_lang() == "en"
                    else "Les paramètres du modèle ont été appliqués, mais les permissions de commandes peuvent être incomplètes. Vérifiez-les.",
                    "warning",
                )
                return redirect(url_for("dash_guild_page", guild_id=guild_id))
            return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
        try:
            dash_log_action(guild_id, f"Imported template '{doc.get('name', doc['code'])}' from {doc['created_guild_name']}")
        except Exception:
            # Template settings and role mappings have already been applied.
            # Do not report a failed import when only audit persistence failed.
            current_app.logger.warning("Dashboard template import audit unavailable")
            flash(
                "Template applied, but the audit log is temporarily unavailable."
                if current_lang() == "en"
                else "Modèle appliqué, mais le journal d'audit est temporairement indisponible.",
                "warning",
            )
        if dash_is_owner(guild):
            flash("Template applied." if current_lang() == "en" else "Template appliqué.")
        else:
            flash(
                "Template settings applied; command-role mappings were skipped because only the server owner can change them."
                if current_lang() == "en"
                else "Paramètres du modèle appliqués ; les permissions de commandes ont été ignorées car seul le propriétaire peut les modifier."
            )
        return redirect(url_for("dash_guild_page", guild_id=guild_id))

    return render_template("template_import.html", guild_id=guild_id, tpl=doc, distinct_names=distinct_names,
        roles=guild["roles"], user=session.get("dash_user"),
    )


@routes.route("/dashboard/theme/<theme_name>", methods=["POST"])
def dash_set_theme(theme_name):
    if theme_name in ("dark", "light"):
        session["theme"] = theme_name
    return redirect(_safe_next_url(url_for("dash_home")))


def dash_is_owner(guild):
    user = session.get("dash_user") or {}
    owner_id = guild.get("owner_id") if isinstance(guild, dict) else guild.owner_id
    return str(owner_id) == str(user.get("id"))


def dash_actor():
    """Identité de la personne connectée sur le dashboard, pour l'audit log
    et le log Discord optionnel des actions du dashboard."""
    user = session.get("dash_user") or {}
    name = user.get("global_name") or user.get("username") or "Unknown"
    return user.get("id"), name


def dash_log_action(guild_id, action, details=""):
    """Persist the audit event immediately; send the optional Discord copy in the background."""
    actor_id, actor_name = dash_actor()
    service = get_bot_service()
    service.dashboard_record_audit(guild_id, actor_id, actor_name, action, details)
    if current_app.config.get("NEXUS_DASHBOARD_DISCORD_LOG_ENABLED", True) is False:
        return

    def post_discord_log():
        try:
            posted, error = service.api_log_dashboard_action(
                guild_id, actor_name, action, details
            )
            if not posted:
                # Provider errors may contain webhook URLs, tokens, or request details.
                print("[DASHLOG] Failed to send Discord log (provider error)", flush=True)
        except Exception as exc:
            print(f"[DASHLOG] Failed to send Discord log ({type(exc).__name__})", flush=True)

    # Discord webhook creation/delivery can take several seconds. It is best-effort
    # and must not hold the dashboard response open after the audit record is saved.
    threading.Thread(
        target=post_discord_log,
        name="nexus-dashboard-discord-log",
        daemon=True,
    ).start()


def _current_user_owns_guild(snapshot):
    """Compare the authenticated session user with the bot-sourced guild owner ID.

    Do not send a caller-supplied user ID to the BotService authorization method:
    the Worker transport deliberately keeps identity-based operations disabled.
    The guild owner ID comes from the bot's trusted guild snapshot, while the
    user ID comes from the already-authenticated Flask session.
    """
    user = session.get("dash_user")
    user_id = user.get("id") if isinstance(user, dict) else None
    owner_id = snapshot.get("owner_id") if isinstance(snapshot, dict) else None

    def canonical_id(value):
        # Discord's guild snapshot exposes owner_id as an integer, while OAuth
        # session IDs are strings. Normalize both without accepting bools,
        # signs, whitespace, Unicode digits, or zero.
        if type(value) is int:
            if value <= 0:
                return None
            value = str(value)
        if (
            not isinstance(value, str)
            or not value.isascii()
            or not value.isdecimal()
            or not 1 <= len(value) <= 20
            or value.startswith("0")
        ):
            return None
        return value

    user_id = canonical_id(user_id)
    owner_id = canonical_id(owner_id)
    return (
        user_id is not None
        and owner_id is not None
        and secrets.compare_digest(user_id, owner_id)
    )


def dash_owner_required(f):
    @wraps(f)
    def wrapper(guild_id, *args, **kwargs):
        try:
            snapshot = get_bot_service().dashboard_overview_snapshot(guild_id)
        except Exception:
            current_app.logger.warning("Dashboard guild owner check unavailable")
            return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
        if not _current_user_owns_guild(snapshot):
            return jsonify({"error": "Server owner required"}), 403
        return f(guild_id, *args, **kwargs)
    return wrapper


@routes.route("/dashboard")
@dash_login_required
def dash_home():
    admin_guilds = get_user_admin_guilds()
    if admin_guilds is None:
        return redirect(url_for("dash_login"))
    # ne montre que les serveurs où l'utilisateur est admin ET où le bot est présent
    try:
        bot_guild_ids = set(get_bot_service().available_guild_ids([g_["id"] for g_ in admin_guilds]))
    except Exception:
        current_app.logger.warning("Dashboard server list unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    manageable = [g_ for g_ in admin_guilds if g_["id"] in bot_guild_ids]
    return render_template("dashboard_list.html", guilds=manageable, user=session.get("dash_user")
    )


@routes.route("/dashboard/<guild_id>", methods=["GET", "POST"])
@dash_login_required
@dash_guild_admin_required
def dash_guild_page(guild_id):
    try:
        service = get_bot_service()
        cfg = service.dashboard_config_snapshot(guild_id)
        guild = service.dashboard_overview_snapshot(guild_id, cfg.get("ticket_category_id"))
    except Exception:
        current_app.logger.warning("Dashboard guild overview snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    if guild is None:
        return jsonify({"error": "Bot not present on this server"}), 403
    channels_by_id = {int(channel["id"]): channel for channel in guild["text_channels"]}
    roles_by_id = {int(role["id"]): role for role in guild["roles"]}

    if request.method == "POST":
        changes = []
        updates = {}
        logs_channel_to_set = None
        logs_channel_id = request.form.get("logs_channel", "")
        if isinstance(logs_channel_id, str) and logs_channel_id.isascii() and logs_channel_id.isdecimal():
            channel = channels_by_id.get(int(logs_channel_id))
            if channel is not None:
                logs_channel_to_set = int(channel["id"])
                changes.append(f"logs channel → #{channel['name']}")

        autorole_id = request.form.get("autorole", "none")
        if autorole_id == "none":
            updates["autorole"] = None
            changes.append("autorole → none")
        elif autorole_id.isdigit():
            role = roles_by_id.get(int(autorole_id))
            if role is not None:
                if role.get("safe_for_autorole") is True:
                    updates["autorole"] = int(role["id"])
                    changes.append(f"autorole → @{role['name']}")
                else:
                    flash(
                        f"❌ {role['name']}: " + (
                            "this role is managed, above Nexus, or has permissions that are unsafe for automatic assignment."
                            if current_lang() == "en"
                            else "ce rôle est géré, au-dessus de Nexus ou possède des permissions incompatibles avec une attribution automatique."
                        )
                    )

        log_toggle = request.form.get("log_dashboard_actions") == "on"
        if log_toggle != bool(cfg.get("log_dashboard_actions")):
            updates["log_dashboard_actions"] = log_toggle
            changes.append(f"Discord logging of dashboard actions → {'on' if log_toggle else 'off'}")

        completed_writes = 0
        try:
            if "autorole" in updates:
                service.dashboard_set_autorole(guild_id, updates.pop("autorole"))
                completed_writes += 1
            if "log_dashboard_actions" in updates:
                service.dashboard_set_feature_toggles(
                    guild_id, {"log_dashboard_actions": updates.pop("log_dashboard_actions")}
                )
                completed_writes += 1
            if logs_channel_to_set is not None:
                service.dashboard_set_logs_channel(guild_id, logs_channel_to_set)
                completed_writes += 1
        except Exception:
            current_app.logger.warning("Dashboard general config update unavailable")
            if completed_writes:
                flash(
                    "Some configuration changes were saved before another update failed. Review the settings."
                    if current_lang() == "en"
                    else "Certaines modifications ont été enregistrées avant l'échec d'une autre opération. Vérifiez les paramètres.",
                    "warning",
                )
                return redirect(url_for("dash_guild_page", guild_id=guild_id))
            return jsonify({"error": "Dashboard service temporarily unavailable"}), 503

        if changes:
            try:
                dash_log_action(guild_id, "Updated general config", "; ".join(changes))
            except Exception:
                # Config writes have already succeeded; audit persistence must not
                # turn a successful update into an apparent failure.
                current_app.logger.warning("Dashboard general config audit unavailable")
                flash(
                    "Configuration updated, but the audit log is temporarily unavailable."
                    if current_lang() == "en"
                    else "Configuration mise à jour, mais le journal d'audit est temporairement indisponible.",
                    "warning",
                )

        flash("Configuration updated." if current_lang() == "en" else "Configuration mise à jour.")
        return redirect(url_for("dash_guild_page", guild_id=guild_id))

    # Si l'utilisateur n'a pas déjà choisi une langue pour sa session, on
    # applique la langue par défaut configurée pour CE serveur via
    # /config language (sans écraser un choix explicite déjà fait).
    if "lang" not in session and cfg.get("language") in TRANSLATIONS:
        session["lang"] = cfg["language"]

    is_owner = _current_user_owns_guild(guild)
    role_names = {int(role_id): name for role_id, name in guild["role_names"].items()}

    onboarding_missing = []
    if not any(channel["name"] == cfg.get("logs_channel", "logs") for channel in guild["text_channels"]):
        onboarding_missing.append(t("onboard_logs"))
    if not cfg.get("autorole"):
        onboarding_missing.append(t("onboard_autorole"))
    if not cfg.get("tickets_enabled"):
        onboarding_missing.append(t("onboard_tickets"))
    if not cfg.get("appeal_channel_id"):
        onboarding_missing.append(t("onboard_appeals"))
    if not cfg.get("antinuke_enabled"):
        onboarding_missing.append(t("onboard_antinuke"))

    open_tickets = guild["open_tickets"]

    try:
        stats_series = service.dashboard_sanction_stats_snapshot(guild_id, days=30)
        audit_entries = service.api_audit_snapshot(guild_id) if is_owner else []
        is_locked = service.api_health_snapshot(guild_id).get("locked", False) if is_owner else None
    except Exception:
        current_app.logger.warning("Dashboard guild overview details unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    has_any_activity = any(v for _, v in stats_series)
    sanction_chart = build_sparkline_svg(stats_series) if has_any_activity else ""

    return render_template("dashboard_guild.html",
        guild=guild,
        cfg=cfg,
        channels=guild["text_channels"],
        roles=guild["roles"],
        role_names=role_names,
        moderation_commands=MODERATION_COMMANDS,
        templates=COMMAND_TEMPLATES,
        custom_templates=cfg.get("command_templates", {}),
        audit_entries=audit_entries,
        onboarding_missing=onboarding_missing,
        open_tickets=open_tickets,
        sanction_chart=sanction_chart,
        chart_start=stats_series[0][0] if stats_series else "",
        chart_end=stats_series[-1][0] if stats_series else "",
        is_owner=is_owner,
        is_locked=is_locked,
        user=session.get("dash_user"),
    )


@routes.route("/dashboard/<guild_id>/automod", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
def dash_automod(guild_id):
    try:
        service = get_bot_service()
        roles = service.dashboard_roles_snapshot(guild_id)
        if roles is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        submitted = request.form.getlist("allowed_roles")
        valid_role_ids = {int(role["id"]) for role in roles}
        # Keep only real roles from this guild and collapse duplicate form values.
        clean = list(dict.fromkeys(
            int(role_id) for role_id in submitted
            if isinstance(role_id, str) and role_id.isascii()
            and role_id.isdecimal() and int(role_id) in valid_role_ids
        ))
        service.dashboard_set_automod_exempt_roles(guild_id, clean)
    except Exception:
        current_app.logger.warning("Dashboard anti-raid exemption update unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    role_names = ", ".join(f"@{role['name']}" for role in roles if int(role["id"]) in clean) or "none"
    try:
        dash_log_action(guild_id, "Updated anti-raid exemptions", f"exempt roles: {role_names}")
    except Exception:
        # The exemption update has already been persisted. Avoid a 503 that
        # could make the user retry an operation that actually succeeded.
        current_app.logger.warning("Dashboard anti-raid exemption audit unavailable")
        flash(
            "Anti-raid exemptions updated, but the audit log is temporarily unavailable."
            if current_lang() == "en"
            else "Exemptions anti-raid mises à jour, mais le journal d'audit est temporairement indisponible.",
            "warning",
        )
    else:
        flash("Anti-raid exemptions updated." if current_lang() == "en" else "Exemptions anti-raid mises à jour.")
    return redirect(url_for("dash_guild_page", guild_id=guild_id))


@routes.route("/dashboard/<guild_id>/permissions/add", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
@dash_owner_required
def dash_permission_add(guild_id):
    completed_writes = 0
    try:
        service = get_bot_service()
        role_list = service.dashboard_roles_snapshot(guild_id)
        if role_list is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        roles = {int(role["id"]): role for role in role_list}
        commands = request.form.getlist("commands")
        role_id = request.form.get("role_id", "")
        valid_commands = [c for c in commands if c in MODERATION_COMMANDS]
        if valid_commands and role_id.isdigit():
            role = roles.get(int(role_id))
            if role is not None:
                for cmd in valid_commands:
                    service.dashboard_add_command_role(guild_id, cmd, int(role["id"]))
                    completed_writes += 1
                cmd_list = ", ".join(f"/{c}" for c in valid_commands)
                try:
                    dash_log_action(guild_id, "Added command permissions", f"@{role['name']}: {cmd_list}")
                except Exception:
                    current_app.logger.warning("Dashboard command permission audit unavailable")
                    flash(
                        "Permissions updated, but the audit log is temporarily unavailable."
                        if current_lang() == "en"
                        else "Permissions mises à jour, mais le journal d'audit est temporairement indisponible.",
                        "warning",
                    )
                else:
                    if current_lang() == "en":
                        flash(f"{role['name']} can now use {len(valid_commands)} command(s): {cmd_list}.")
                    else:
                        flash(f"{role['name']} peut maintenant utiliser {len(valid_commands)} commande(s) : {cmd_list}.")
    except Exception:
        current_app.logger.warning("Dashboard command permission update unavailable")
        if completed_writes:
            flash(
                "Some permissions were added before another update failed. Review the command permissions."
                if current_lang() == "en"
                else "Certaines permissions ont été ajoutées avant l'échec d'une autre modification. Vérifiez les permissions des commandes.",
                "warning",
            )
            return redirect(url_for("dash_guild_page", guild_id=guild_id))
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return redirect(url_for("dash_guild_page", guild_id=guild_id))


@routes.route("/dashboard/<guild_id>/permissions/template", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
@dash_owner_required
def dash_permission_template(guild_id):
    completed_writes = 0
    try:
        service = get_bot_service()
        role_list = service.dashboard_roles_snapshot(guild_id)
        if role_list is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        roles = {int(role["id"]): role for role in role_list}
        template_id = request.form.get("template_id", "")
        role_id = request.form.get("role_id", "")
        if not role_id.isdigit():
            return redirect(url_for("dash_guild_page", guild_id=guild_id))
        role = roles.get(int(role_id))
        if role is None:
            return redirect(url_for("dash_guild_page", guild_id=guild_id))

        source, _, key = template_id.partition(":")
        commands_list = None
        label = None

        if source == "builtin" and key in COMMAND_TEMPLATES:
            tpl = COMMAND_TEMPLATES[key]
            commands_list = tpl["commands"]
            label = t(tpl["label_key"])
        elif source == "custom":
            cfg = service.dashboard_config_snapshot(guild_id)
            custom_templates = cfg.get("command_templates", {})
            if key in custom_templates:
                commands_list = custom_templates[key]
                label = key

        if commands_list:
            for cmd in commands_list:
                service.dashboard_add_command_role(guild_id, cmd, int(role["id"]))
                completed_writes += 1
            try:
                dash_log_action(guild_id, "Applied permission template", f"template « {label} » → @{role['name']}")
            except Exception:
                current_app.logger.warning("Dashboard permission template audit unavailable")
                flash(
                    "Permission template applied, but the audit log is temporarily unavailable."
                    if current_lang() == "en"
                    else "Modèle de permissions appliqué, mais le journal d'audit est temporairement indisponible.",
                    "warning",
                )
            else:
                if current_lang() == "en":
                    flash(f"Template « {label} » applied to {role['name']} ({len(commands_list)} commands).")
                else:
                    flash(f"Modèle « {label} » appliqué à {role['name']} ({len(commands_list)} commandes).")
    except Exception:
        current_app.logger.warning("Dashboard permission template update unavailable")
        if completed_writes:
            flash(
                "Some template permissions were applied before another update failed. Review the command permissions."
                if current_lang() == "en"
                else "Certaines permissions du modèle ont été appliquées avant l'échec d'une autre modification. Vérifiez les permissions des commandes.",
                "warning",
            )
            return redirect(url_for("dash_guild_page", guild_id=guild_id))
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503

    return redirect(url_for("dash_guild_page", guild_id=guild_id))


@routes.route("/dashboard/<guild_id>/permissions/remove", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
@dash_owner_required
def dash_permission_remove(guild_id):
    try:
        service = get_bot_service()
        role_list = service.dashboard_roles_snapshot(guild_id)
        if role_list is None:
            return jsonify({"error": "Bot not present on this server"}), 403
        roles = {int(role["id"]): role for role in role_list}
        command = request.form.get("command", "")
        role_id = request.form.get("role_id", "")
        # Pas de whitelist ici : la commande vient d'un chip déjà affiché depuis
        # la DB (donc déjà existante), et retirer une permission ne présente
        # aucun risque même pour un nom de commande hors de MODERATION_COMMANDS
        # (ex: ajouté via /config allow avec une casse différente, ou une
        # commande hors de notre liste curatée).
        if command and role_id.isdigit():
            service.dashboard_remove_command_role(guild_id, command, int(role_id))
            role = roles.get(int(role_id))
            try:
                dash_log_action(guild_id, "Removed command permission", f"/{command} for {'@' + role['name'] if role else role_id}")
            except Exception:
                current_app.logger.warning("Dashboard command permission removal audit unavailable")
                flash(
                    "Permission removed, but the audit log is temporarily unavailable."
                    if current_lang() == "en"
                    else "Permission retirée, mais le journal d'audit est temporairement indisponible.",
                    "warning",
                )
            else:
                flash(f"Permission removed for /{command}." if current_lang() == "en" else f"Permission retirée pour /{command}.")
    except Exception:
        current_app.logger.warning("Dashboard command permission removal unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return redirect(url_for("dash_guild_page", guild_id=guild_id))


@routes.route("/dashboard/<guild_id>/audit/export.csv", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
@dash_owner_required
def dash_export_audit_csv(guild_id):
    from flask import Response
    try:
        records = get_bot_service().dashboard_audit_export_records(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard CSV audit export unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return Response(
        _build_audit_csv_bytes(records),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=audit_{guild_id}.csv"},
    )


@routes.route("/dashboard/<guild_id>/audit/export.pdf", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
@dash_owner_required
def dash_export_audit_pdf(guild_id):
    from flask import Response
    try:
        service = get_bot_service()
        guild_name = service.guild_name(guild_id)
        records = service.dashboard_audit_export_records(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard PDF audit export unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return Response(
        _build_audit_pdf_bytes(records, guild_name if guild_name != "the server" else guild_id),
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=audit_{guild_id}.pdf"},
    )


@routes.route("/dashboard/<guild_id>/lock", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
@dash_owner_required
def dash_toggle_lock(guild_id):
    try:
        service = get_bot_service()
        currently_locked = service.api_health_snapshot(guild_id).get("locked", False)
        changed = service.set_guild_locked(guild_id, not currently_locked)
    except Exception:
        current_app.logger.warning("Dashboard bot lock update unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    if not changed:
        flash("Bot is unavailable; lock state was not changed." if current_lang() == "en" else "Le bot est indisponible ; le verrouillage n'a pas été modifié.", "error")
        return redirect(url_for("dash_guild_page", guild_id=guild_id))
    action = "Unlocked the bot" if currently_locked else "Locked the bot"
    try:
        dash_log_action(guild_id, action)
    except Exception:
        # The lock state has already changed. Do not return an error that could
        # encourage a retry and immediately toggle it back.
        current_app.logger.warning("Dashboard bot lock audit unavailable")
        flash(
            "Bot lock state changed, but the audit log is temporarily unavailable."
            if current_lang() == "en"
            else "Le verrouillage du bot a changé, mais le journal d'audit est temporairement indisponible.",
            "warning",
        )
    else:
        if currently_locked:
            flash("Bot unlocked." if current_lang() == "en" else "Bot déverrouillé.")
        else:
            flash("Bot locked — only you can use its commands here." if current_lang() == "en" else "Bot verrouillé — seul toi peux utiliser ses commandes ici.")
    return redirect(url_for("dash_guild_page", guild_id=guild_id))


@routes.route("/dashboard/<guild_id>/cases", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
def dash_cases_page(guild_id):
    try:
        service = get_bot_service()
        guild_name = service.guild_name(guild_id)
        filter_type = request.args.get("type", "")
        cases = service.api_sanction_cases_snapshot(guild_id, filter_type, 200)
        all_types = service.dashboard_sanction_types_snapshot(guild_id)
    except Exception:
        current_app.logger.warning("Dashboard cases page snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return render_template("cases.html", guild_id=guild_id, guild_name=guild_name, cases=cases,
        all_types=all_types, filter_type=filter_type, user=session.get("dash_user"),
    )


@routes.route("/dashboard/<guild_id>/appeals", methods=["GET"])
@dash_login_required
@dash_guild_admin_required
def dash_appeals_page(guild_id):
    try:
        service = get_bot_service()
        guild_name = service.guild_name(guild_id)
        appeals = service.dashboard_submitted_appeals_snapshot(guild_id, 100)
    except Exception:
        current_app.logger.warning("Dashboard appeals page snapshot unavailable")
        return jsonify({"error": "Dashboard service temporarily unavailable"}), 503
    return render_template("appeals_review.html", guild_id=guild_id, guild_name=guild_name,
        appeals=appeals, user=session.get("dash_user"))


def _release_dashboard_appeal_claim(service, guild_id, case_id):
    """Best-effort release after an appeal finalization failure."""
    try:
        service.api_release_appeal_claim_by_case(guild_id, case_id)
    except Exception as exc:
        print(f"[APPEAL] Failed to release dashboard claim ({type(exc).__name__})", flush=True)


@routes.route("/dashboard/<guild_id>/appeals/<int:case_id>/accept", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
def dash_appeal_accept(guild_id, case_id):
    service = get_bot_service()
    appeal = next((item for item in service.dashboard_submitted_appeals_snapshot(guild_id, 100) if item["case_id"] == case_id), None)
    if appeal is None or not service.api_claim_appeal_by_case(guild_id, case_id):
        flash("This appeal is no longer available.")
        return redirect(url_for("dash_appeals_page", guild_id=guild_id))

    sanction_type = appeal.get("sanction_type", "ban")
    acceptance = service.api_accept_appeal_by_case(guild_id, case_id)
    success = isinstance(acceptance, dict) and acceptance.get("success") is True
    result = acceptance.get("message", "") if isinstance(acceptance, dict) else ""
    if not success:
        _release_dashboard_appeal_claim(service, guild_id, case_id)
        raise RuntimeError(result or "Unable to resolve appeal")
    try:
        resolved = service.api_resolve_appeal_by_case(guild_id, case_id, "accepted")
    except Exception as exc:
        # The sanction reversal may already have succeeded. Keep the processing
        # claim so a retry cannot apply a non-idempotent reversal a second time.
        print(
            f"[APPEAL] Accepted appeal finalization failed; claim retained "
            f"({type(exc).__name__})",
            flush=True,
        )
        return jsonify({
            "error": (
                "The appeal action may already have been applied. This case remains "
                "locked to prevent duplicate changes and requires staff review."
            )
        }), 503
    if not resolved:
        # A false result can also mean the write outcome is ambiguous. Do not
        # release the claim after reversing the sanction.
        current_app.logger.warning(
            "Accepted appeal finalization was not confirmed; processing claim retained"
        )
        return jsonify({
            "error": (
                "The appeal action may already have been applied. This case remains "
                "locked to prevent duplicate changes and requires staff review."
            )
        }), 503
    try:
        service.dashboard_record_audit(
            guild_id, *dash_actor(), "Accepted appeal (via dashboard)",
            f"Case #{case_id} ({sanction_type}) — {result}",
        )
    except Exception:
        current_app.logger.warning("Dashboard accepted-appeal audit recording failed")
        flash(
            "Appeal accepted, but the audit log is temporarily unavailable."
            if current_lang() == "en"
            else "Recours accepté, mais le journal d'audit est temporairement indisponible.",
            "warning",
        )
    try:
        service.api_notify_appeal_result(
            guild_id, str(appeal["user_id"]), str(case_id), True, result
        )
    except Exception:
        current_app.logger.warning("Dashboard accepted-appeal notification failed")
        flash(
            "Appeal accepted, but the member could not be notified."
            if current_lang() == "en"
            else "Recours accepté, mais le membre n'a pas pu être notifié.",
            "warning",
        )
    flash(f"Case #{case_id} accepted — {result}.")
    return redirect(url_for("dash_appeals_page", guild_id=guild_id))


@routes.route("/dashboard/<guild_id>/appeals/<int:case_id>/deny", methods=["POST"])
@dash_login_required
@dash_guild_admin_required
def dash_appeal_deny(guild_id, case_id):
    service = get_bot_service()
    appeal = next((item for item in service.dashboard_submitted_appeals_snapshot(guild_id, 100) if item["case_id"] == case_id), None)
    if appeal is None or not service.api_claim_appeal_by_case(guild_id, case_id):
        flash("This appeal is no longer available.")
        return redirect(url_for("dash_appeals_page", guild_id=guild_id))
    try:
        resolved = service.api_resolve_appeal_by_case(guild_id, case_id, "denied")
    except Exception as exc:
        print(f"[APPEAL] Failed to finalize denied dashboard appeal ({type(exc).__name__})", flush=True)
        _release_dashboard_appeal_claim(service, guild_id, case_id)
        return jsonify({"error": "Unable to finalize this appeal. Please retry later."}), 503
    if not resolved:
        _release_dashboard_appeal_claim(service, guild_id, case_id)
        flash("This appeal is no longer available.")
        return redirect(url_for("dash_appeals_page", guild_id=guild_id))
    try:
        service.dashboard_record_audit(
            guild_id, *dash_actor(), "Denied appeal (via dashboard)", f"Case #{case_id}"
        )
    except Exception:
        current_app.logger.warning("Dashboard denied-appeal audit recording failed")
        flash(
            "Appeal denied, but the audit log is temporarily unavailable."
            if current_lang() == "en"
            else "Recours refusé, mais le journal d'audit est temporairement indisponible.",
            "warning",
        )
    try:
        service.api_notify_appeal_result(
            guild_id, str(appeal["user_id"]), str(case_id), False, None
        )
    except Exception:
        current_app.logger.warning("Dashboard denied-appeal notification failed")
        flash(
            "Appeal denied, but the member could not be notified."
            if current_lang() == "en"
            else "Recours refusé, mais le membre n'a pas pu être notifié.",
            "warning",
        )
    flash(f"Case #{case_id} denied.")
    return redirect(url_for("dash_appeals_page", guild_id=guild_id))
