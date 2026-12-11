# Nexus minimal fallback

This branch is a deliberately small emergency runtime. It is separate from the
full Nexus application and is not merged into \`main\`.

## Included

- Autorole on member join (\`AUTOROLE_ID\`).
- Join/leave logs (\`JOIN_LEAVE_CHANNEL_ID\`).
- Prefix commands: \`!addrole\`, \`!removerole\`, \`!kick\`, and \`!ban\`.
- Basic AutoMod: delete Discord invite links and repeated-message bursts.
- Flask JSON health endpoints at \`/\` and \`/healthz\`.
- A minimal OLED-black, blue-accent error page at \`/error\` and for HTTP 404/500 errors.
- No database, dashboard, OAuth, ticket system, external assets, or gradients.

## Runtime

Install the repository's existing dependencies and start with:

\`\`\`bash
python -m pip install --upgrade pip
python -m pip install --upgrade -r requirements.txt
python fallback/main.py
\`\`\`

Required environment variable:

- \`DISCORD_TOKEN\`: bot token (set it only in the hosting provider's secret environment).

Optional environment variables:

- \`AUTOROLE_ID\`: role ID assigned to new members.
- \`JOIN_LEAVE_CHANNEL_ID\`: channel ID receiving join/leave messages.
- \`PORT\`: HTTP port (defaults to \`10000\`).

Enable the **Server Members Intent** and **Message Content Intent** in the
Discord Developer Portal. Grant the bot only the permissions it needs:
View Channels, Send Messages, Read Message History, Manage Messages,
Manage Roles, Kick Members, and Ban Members. Keep the bot's highest role
above any role it must assign or remove.

Commands require the corresponding Discord permissions:
- \`!addrole @member @role\` and \`!removerole @member @role\`: Manage Roles.
- \`!kick @member [reason]\`: Kick Members.
- \`!ban @member [reason]\`: Ban Members.

## Safety and limitations

- AutoMod is intentionally conservative and basic. It does not issue bans,
  timeouts, or mass actions.
- Staff with Manage Messages are exempt from these two AutoMod checks.
- The fallback uses environment-based single-server role/log IDs; it does not
  provide the full multi-server configuration system.
- This is a recovery runtime, not a replacement for the full Nexus bot.
- No secrets, hosting services, DNS, or deployment configuration are stored
  in this branch.
