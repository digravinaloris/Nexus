"""Regression tests for moderator role hierarchy checks."""

import ast
from pathlib import Path
from types import SimpleNamespace

from services.role_permissions import can_manage_role, can_moderate_member, can_use_self_service_role, is_safe_self_service_role


ROOT = Path(__file__).resolve().parents[1]


class FakeRole:
    def __init__(self, position, **permissions):
        self.position = position
        self.permissions = SimpleNamespace(**permissions)
        self.managed = False

    def __ge__(self, other):
        return self.position >= other.position

    def __lt__(self, other):
        return self.position < other.position

    def is_default(self):
        return False


class FakeMember:
    def __init__(self, top_position, *, administrator=False, manage_roles=True):
        self.top_role = FakeRole(top_position)
        self.guild_permissions = SimpleNamespace(
            administrator=administrator,
            manage_roles=manage_roles,
        )


def test_non_admin_can_only_manage_lower_non_privileged_roles():
    actor = FakeMember(10)
    bot_member = FakeMember(20)
    assert can_manage_role(actor, FakeRole(5), bot_member)
    assert not can_manage_role(actor, FakeRole(10), bot_member)
    assert not can_manage_role(actor, FakeRole(12), bot_member)
    assert not can_manage_role(actor, FakeRole(5, administrator=True), bot_member)
    assert not can_manage_role(actor, FakeRole(5, manage_guild=True), bot_member)


def test_administrator_can_manage_privileged_roles_below_bot_top_role():
    actor = FakeMember(2, administrator=True)
    bot_member = FakeMember(20)
    assert can_manage_role(actor, FakeRole(15, administrator=True), bot_member)
    assert not can_manage_role(actor, FakeRole(20), bot_member)


def test_role_removal_can_target_privileged_role_below_invoker():
    actor = FakeMember(10)
    bot_member = FakeMember(20)
    role = FakeRole(5, administrator=True)
    assert not can_manage_role(actor, role, bot_member)
    assert can_manage_role(actor, role, bot_member, allow_privileged=True)


def test_role_commands_and_reaction_role_creation_use_hierarchy_guard():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    names = {"roleadd", "roleremove", "reactionrole"}
    functions = {
        node.name: node
        for node in ast.walk(module)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in names
    }
    assert names.issubset(functions)
    for name in names:
        expected_guard = "can_use_self_service_role" if name == "reactionrole" else "can_manage_role"
        calls = [
            node for node in ast.walk(functions[name])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == expected_guard
        ]
        assert calls, f"{name} must validate the invoker and bot role hierarchy"


def test_reaction_role_grants_revalidate_the_stored_creator():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handler = next(
        node for node in module.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_raw_reaction_add"
    )
    body = ast.get_source_segment(source, handler) or ""
    assert 'doc.get("creator_id")' in body
    assert "guild.fetch_member" in body
    assert "can_use_self_service_role(creator, role, guild.me)" in body


def test_non_admin_cannot_manage_equal_or_higher_ranked_other_members():
    actor = FakeMember(10)
    actor.id = 1
    bot_member = FakeMember(20)
    bot_member.id = 999
    same_rank = FakeMember(10)
    same_rank.id = 2
    higher_rank = FakeMember(12)
    higher_rank.id = 3

    assert can_manage_role(actor, FakeRole(5), bot_member, target_member=actor)
    assert not can_manage_role(actor, FakeRole(5), bot_member, target_member=same_rank)
    assert not can_manage_role(actor, FakeRole(5), bot_member, target_member=higher_rank)


def test_role_commands_pass_target_member_to_hierarchy_guard():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    for name in ("roleadd", "roleremove"):
        function = next(
            node for node in ast.walk(module)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        )
        calls = [
            node for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "can_manage_role"
        ]
        assert calls, f"{name} must call can_manage_role"
        assert any(
            keyword.arg == "target_member"
            and isinstance(keyword.value, ast.Name)
            and keyword.value.id == "member"
            for call in calls
            for keyword in call.keywords
        ), f"{name} must pass the target member to can_manage_role"


def test_reaction_role_creation_does_not_reference_undefined_target_member():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    function = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "reactionrole"
    )
    calls = [
        node for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "can_use_self_service_role"
    ]
    assert calls, "reactionrole must validate creator and bot role hierarchy"
    assert all(
        not any(keyword.arg == "target_member" for keyword in call.keywords)
        for call in calls
    ), "reactionrole creation has no target member; validate the creator only"


def test_administrator_cannot_manage_roles_on_guild_owner():
    actor = FakeMember(10, administrator=True)
    actor.id = 1
    owner = FakeMember(30)
    owner.id = 99
    owner.guild = SimpleNamespace(owner_id=99)
    bot_member = FakeMember(40)

    assert not can_manage_role(
        actor,
        FakeRole(5),
        bot_member,
        target_member=owner,
    )


def test_moderation_rejects_targets_at_or_above_non_admin_invoker():
    actor = FakeMember(10)
    actor.id = 1
    bot_member = FakeMember(20)
    bot_member.id = 999
    lower = FakeMember(5)
    lower.id = 2
    equal = FakeMember(10)
    equal.id = 3
    higher = FakeMember(12)
    higher.id = 4

    assert can_moderate_member(actor, lower, bot_member, guild_owner_id=99)
    assert not can_moderate_member(actor, equal, bot_member, guild_owner_id=99)
    assert not can_moderate_member(actor, higher, bot_member, guild_owner_id=99)


def test_moderation_administrator_and_guild_owner_bypass_invoker_rank_only():
    admin = FakeMember(2, administrator=True)
    admin.id = 1
    owner = FakeMember(2)
    owner.id = 99
    higher_target = FakeMember(15)
    higher_target.id = 3
    bot_member = FakeMember(20)
    bot_member.id = 999

    assert can_moderate_member(admin, higher_target, bot_member, guild_owner_id=99)
    assert can_moderate_member(owner, higher_target, bot_member, guild_owner_id=99)


def test_moderation_never_targets_guild_owner_or_bypasses_bot_hierarchy():
    actor = FakeMember(10, administrator=True)
    actor.id = 1
    guild_owner = FakeMember(1)
    guild_owner.id = 99
    bot_member = FakeMember(20)
    bot_member.id = 999
    too_high = FakeMember(20)
    too_high.id = 2

    assert not can_moderate_member(actor, guild_owner, bot_member, guild_owner_id=99)
    assert not can_moderate_member(actor, too_high, bot_member, guild_owner_id=99)


def test_ban_and_kick_commands_use_shared_moderation_hierarchy_guard():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    for name in ("ban", "kick"):
        function = next(
            node for node in ast.walk(module)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == name
        )
        assert any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "can_moderate_member"
            for node in ast.walk(function)
        ), f"{name} must check both invoker and bot hierarchy"


def test_moderation_commands_use_shared_invoker_target_and_bot_hierarchy_guard():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    for name in ("mute", "unmute", "warn", "softban", "tempban"):
        function = next(
            node for node in ast.walk(module)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == name
        )
        calls = [
            node for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "can_moderate_member"
        ]
        assert calls, f"{name} must check both invoker and bot hierarchy"
        assert any(
            keyword.arg == "guild_owner_id"
            for call in calls
            for keyword in call.keywords
        ), f"{name} must protect the guild owner"


def test_unwarn_command_uses_moderation_hierarchy_guard():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    function = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "unwarn"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "can_moderate_member"
        for node in ast.walk(function)
    ), "unwarn must check the invoker and target hierarchy"


def test_nickname_commands_enforce_invoker_and_bot_hierarchy():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    for name in ("nickname", "groupnickname"):
        function = next(
            node for node in ast.walk(module)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == name
        )
        calls = [
            node for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "can_moderate_member"
        ]
        assert calls, f"{name} must validate invoker, target and bot hierarchy"
        assert any(
            keyword.arg == "guild_owner_id"
            for call in calls
            for keyword in call.keywords
        ), f"{name} must protect the guild owner"


def test_application_decisions_require_staff_permissions_and_role_hierarchy():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    view = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.ClassDef) and node.name == "ApplicationDecisionView"
    )
    methods = {
        node.name: node
        for node in view.body
        if isinstance(node, ast.AsyncFunctionDef)
    }
    for name in ("accept", "refuse"):
        assert any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_is_application_moderator"
            for node in ast.walk(methods[name])
        ), f"{name} must require application moderator permissions"
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "can_manage_role"
        for node in ast.walk(methods["accept"])
    ), "accept must validate the moderator, applicant and bot role hierarchy"
    assert any(
        isinstance(node, ast.Compare)
        and any(isinstance(part, ast.Attribute) and part.attr == "guild_id" for part in [node.left, *node.comparators])
        for node in ast.walk(next(node for node in view.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_resolve_application"))
    ), "application decisions must be bound to their original guild"


def test_public_self_service_roles_reject_all_privileged_permissions():
    actor = FakeMember(10)
    bot_member = FakeMember(20)
    assert can_use_self_service_role(actor, FakeRole(5), bot_member)
    for permission in (
        "administrator",
        "manage_guild",
        "manage_roles",
        "manage_channels",
        "manage_webhooks",
        "manage_messages",
        "manage_threads",
        "manage_nicknames",
        "ban_members",
        "kick_members",
        "moderate_members",
        "mention_everyone",
        "view_audit_log",
        "create_instant_invite",
        "mute_members",
        "deafen_members",
        "move_members",
        "priority_speaker",
        "manage_guild_expressions",
        "create_guild_expressions",
        "create_events",
    ):
        assert not can_use_self_service_role(
            actor, FakeRole(5, **{permission: True}), bot_member
        ), f"public self-service must reject {permission}"


def test_public_self_service_role_requires_creator_permission_and_hierarchy():
    bot_member = FakeMember(20)
    no_permission = FakeMember(10, manage_roles=False)
    admin = FakeMember(10, administrator=True, manage_roles=False)
    too_high = FakeMember(4)
    assert not can_use_self_service_role(no_permission, FakeRole(5), bot_member)
    assert not can_use_self_service_role(too_high, FakeRole(5), bot_member)
    assert can_use_self_service_role(admin, FakeRole(5), bot_member)


def test_reaction_role_add_and_remove_revalidate_safe_creator():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handlers = {
        node.name: node
        for node in module.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name in {"on_raw_reaction_add", "on_raw_reaction_remove"}
    }
    assert set(handlers) == {"on_raw_reaction_add", "on_raw_reaction_remove"}
    for name, handler in handlers.items():
        calls = [
            node for node in ast.walk(handler)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "can_use_self_service_role"
        ]
        assert calls, f"{name} must revalidate creator and safe role permissions"
        source_segment = ast.get_source_segment(source, handler) or ""
        assert 'doc.get("creator_id")' in source_segment


def test_public_verification_and_autorole_paths_revalidate_role_safety():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    functions = {
        node.name: node
        for node in ast.walk(module)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for name in ("config_autorole", "verification_autorole", "verification_setup"):
        assert name in functions
        assert any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "is_safe_self_service_role"
            for node in ast.walk(functions[name])
        ), f"{name} must reject unsafe configured roles"

    verify_view = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.ClassDef) and node.name == "VerificationView"
    )
    verify_handler = next(
        node for node in verify_view.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "verify"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_safe_self_service_role"
        for node in ast.walk(verify_handler)
    ), "public Verify button must revalidate configured roles"

    join_handler = next(
        node for node in module.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_member_join"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_safe_self_service_role"
        for node in ast.walk(join_handler)
    ), "join-time auto-role must fail closed if its configured role becomes unsafe"


def test_join_unverified_assignment_revalidates_current_role_safety():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handler = next(
        node for node in module.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_member_join"
    )
    parents = {
        child: parent
        for parent in ast.walk(handler)
        for child in ast.iter_child_nodes(parent)
    }
    guarded_assignments = []
    for node in ast.walk(handler):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_roles" or not any(
            keyword.arg == "reason"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value == "Awaiting verification"
            for keyword in node.keywords
        ):
            continue
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(current, ast.If):
                test_source = ast.get_source_segment(source, current.test) or ""
                if "is_safe_self_service_role" in test_source:
                    guarded_assignments.append(node)
                    break
    assert guarded_assignments, "join-time Unverified role assignment must be guarded by a live safety check"


def test_quarantine_role_configuration_rejects_unsafe_roles():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    function = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "config_quarantine"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_safe_self_service_role"
        for node in ast.walk(function)
    ), "quarantine configuration must reject privileged or above-bot roles"


def test_join_quarantine_role_is_revalidated_and_fails_closed():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    handler = next(
        node for node in module.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_member_join"
    )
    parents = {
        child: parent
        for parent in ast.walk(handler)
        for child in ast.iter_child_nodes(parent)
    }
    guarded_assignments = []
    for node in ast.walk(handler):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_roles" or not any(
            keyword.arg == "reason"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value == "Quarantine: new account held for review"
            for keyword in node.keywords
        ):
            continue
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(current, ast.If):
                test_source = ast.get_source_segment(source, current.test) or ""
                if "is_safe_self_service_role" in test_source:
                    guarded_assignments.append(node)
                    break
    assert guarded_assignments, "quarantine role must be checked at the moment it is granted"
    assert "quarantined = True" in (ast.get_source_segment(source, handler) or ""), (
        "suspicious joins must not fall through to ordinary autorole if quarantine configuration is stale"
    )


def test_non_admin_cannot_grant_any_privileged_permission_role():
    actor = FakeMember(10)
    bot_member = FakeMember(20)
    privileged_permissions = (
        "administrator", "manage_guild", "view_audit_log", "manage_roles",
        "manage_channels", "manage_webhooks", "manage_messages", "manage_threads",
        "manage_nicknames", "ban_members", "kick_members", "moderate_members",
        "mention_everyone", "create_instant_invite", "mute_members",
        "deafen_members", "move_members", "priority_speaker",
        "manage_emojis_and_stickers", "manage_guild_expressions",
        "create_guild_expressions", "manage_events", "create_events",
    )
    for permission in privileged_permissions:
        role = FakeRole(5, **{permission: True})
        assert not can_manage_role(actor, role, bot_member), (
            f"non-admin role assignment must reject {permission}"
        )
        # Removal remains available to a sufficiently ranked moderator.
        assert can_manage_role(
            actor, role, bot_member, allow_privileged=True
        ), f"privileged role removal should remain possible for {permission}"


def test_privileged_role_removal_still_obeys_actor_and_bot_hierarchy():
    actor = FakeMember(10)
    bot_member = FakeMember(20)
    assert not can_manage_role(
        actor, FakeRole(10, administrator=True), bot_member, allow_privileged=True
    )
    assert not can_manage_role(
        actor, FakeRole(5, administrator=True), FakeMember(5), allow_privileged=True
    )
