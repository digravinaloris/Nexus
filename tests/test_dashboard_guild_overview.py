"""Contract tests for the server dashboard overview presentation."""


def test_server_dashboard_has_responsive_overview_and_existing_actions():
    from pathlib import Path

    template = (Path(__file__).parents[1] / "templates" / "dashboard_guild.html").read_text()
    assert 'class="wrap guild-overview"' in template
    assert 'class="guild-stat-grid"' in template
    assert 'class="guild-stat"' in template
    assert 'class="guild-quick-links"' in template
    assert "channels|length" in template
    assert "roles|length" in template
    assert "grid-template-columns:repeat(3,minmax(0,1fr))" in template
    assert "@media(max-width:640px)" in template


def test_server_dashboard_preserves_existing_routes_and_csrf_protected_forms():
    from pathlib import Path

    template = (Path(__file__).parents[1] / "templates" / "dashboard_guild.html").read_text()
    for endpoint in (
        "dash_home",
        "dash_cases_page",
        "dash_appeals_page",
        "dash_template_marketplace",
        "dash_features_page",
        "dash_settings_page",
        "dash_guild_page",
        "dash_automod",
        "dash_permission_add",
        "dash_toggle_lock",
    ):
        assert "url_for('" + endpoint + "'" in template
    assert 'name="csrf_token"' in template
    assert 'name="logs_channel"' in template
    assert 'name="autorole"' in template


def test_dashboard_presence_polling_pauses_in_background_and_avoids_overlap():
    from pathlib import Path

    template = (Path(__file__).parents[1] / "templates" / "dashboard_guild.html").read_text()
    assert "setInterval(pollPresence, 20000)" in template
    assert "if (document.hidden || presenceInFlight) return;" in template
    assert "document.addEventListener('visibilitychange'" in template
    assert "stopPresencePolling();" in template
    assert "startPresencePolling();" in template
    assert "setInterval(pollPresence, 10000)" not in template
