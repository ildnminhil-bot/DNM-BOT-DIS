"""
Cog AI Chat: nho lich su hoi thoai (luu trong SQLite, khong mat khi restart),
doc anh/file, persona vui ve hoi che dieu.
Bot tra loi khi: duoc @mention, nhan tin rieng (DM), hoac kenh da bat /chaton.
"""
import asyncio
import base64
import time

import discord
from discord import app_commands
from discord.ext import commands

import ai_client
import config
import db
import helpers
import textcmd


def image_parts_too_big(parts) -> bool:
    """Có ảnh đính kèm thì dùng cách gọi thường (ổn định hơn với dữ liệu ảnh lớn)."""
    return bool(parts)


class AIChat(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # Kenh dang o che do chat tu dong - cache RAM, dong bo voi DB de tra
        # loi nhanh tren hot path (on_message chay cho MOI tin nhan).
        self.active_channels: set = set()
        self._last_ask: dict = {}   # user_id -> thời điểm hỏi gần nhất (chống spam làm cạn quota)

    async def cog_load(self):
        self.active_channels = await db.get_active_channels()
        ai_client.set_override(await db.get_kv(0, "gemini_model"))

    @commands.Cog.listener()
    async def on_db_restored(self):
        self.active_channels = await db.get_active_channels()
        ai_client.set_override(await db.get_kv(0, "gemini_model"))

    # --------------------- Tien ich ---------------------
    def strip_mention(self, text: str) -> str:
        uid = self.bot.user.id if self.bot.user else 0
        return text.replace(f"<@{uid}>", "").replace(f"<@!{uid}>", "").strip()

    async def stream_reply(self, message: discord.Message, messages: list):
        """Trả lời kiểu "chữ chạy dần": gửi ngay mẩu đầu tiên rồi sửa tin nhắn theo từng đợt (~1 giây/lần, tránh rate limit).
        Trả về toàn văn đã gửi; trả về None nếu chưa hiển thị được gì (caller dùng cách thường)."""
        sent, text, last_edit = None, "", 0.0
        error = None
        try:
            async for piece in ai_client.astream(messages, temperature=0.8):
                text += piece
                visible = text[:1900] + (" ▌" if len(text) <= 1900 else "")
                now = time.monotonic()
                try:
                    if sent is None:
                        sent = await message.reply(visible)
                        last_edit = now
                    elif now - last_edit >= 1.0 and len(text) <= 1900:
                        await sent.edit(content=visible)
                        last_edit = now
                except discord.NotFound:
                    sent = None
                except discord.HTTPException:
                    pass
        except Exception as e:  # noqa: BLE001
            error = e
        if not text.strip():
            if sent is not None:
                try:
                    await sent.delete()
                except discord.HTTPException:
                    pass
            if error is not None and isinstance(error, ai_client.AIError) and error.kind in ("auth", "bad"):
                raise error
            return None
        chunks = helpers.chunk_text(text, config.MAX_DISCORD_MSG)
        try:
            if sent is not None:
                await sent.edit(content=chunks[0])
            else:
                await message.reply(chunks[0])
        except discord.HTTPException:
            await message.channel.send(chunks[0])
        for extra in chunks[1:]:
            await message.channel.send(extra)
        if error is not None:
            print(f"[GEMINI STREAM] ngắt giữa chừng: {type(error).__name__}")
        return text

    def context_block(self, message: discord.Message) -> str:
        if not message.guild:
            return ""
        block = (
            f"\nBan dang o trong server '{message.guild.name}' "
            f"({message.guild.member_count} thanh vien)."
        )
        text = (message.content or "").lower()
        members = [m for m in message.guild.members
                   if not m.bot and len(m.display_name) >= 2 and m.display_name.lower() in text][: config.MAX_MEMBERS_LISTED]
        if members:
            listed = "\n".join(f"- {m.display_name}: <@{m.id}>" for m in members)
            block += f"\nThanh vien duoc nhac ten trong tin (dung <@ID> de nhan ho):\n{listed}"
        others = [m for m in message.mentions if m.id != self.bot.user.id]
        if others:
            tagged = ", ".join(f"{m.display_name} (<@{m.id}>)" for m in others)
            block += f"\nNhung nguoi duoc nhan trong tin nhan nay: {tagged}"
        return block

    async def split_and_send(self, target, text: str, reference=None):
        """Gửi tin dài bằng cách chia nhỏ (ưu tiên cắt ở xuống dòng), tránh lỗi 2000 ký tự."""
        for i, chunk in enumerate(helpers.chunk_text(text, config.MAX_DISCORD_MSG)):
            if i == 0 and reference is not None:
                await reference.reply(chunk)
            else:
                await target.send(chunk)

    # --------------------- Lenh slash ---------------------
    @app_commands.command(name="chaton", description="Bat che do bot tu chat trong kenh nay (khong can @bot).")
    @app_commands.guild_only()
    async def chat_on(self, interaction: discord.Interaction):
        if not helpers.has_perm(interaction.user, "manage_channels"):
            await interaction.response.send_message("Cần quyền Manage Channels để bật chế độ này 🙅", ephemeral=True)
            return
        cid = interaction.channel_id
        if cid in self.active_channels:
            await interaction.response.send_message("Minh da ngoi san trong kenh nay roi, cu tro chuyen thoai mai~ 😎")
        else:
            self.active_channels.add(cid)
            await db.add_active_channel(cid)
            await interaction.response.send_message(
                "🚀 **Bat che do tu dong!** Tu gio minh se nhap hoi chuyen trong kenh nay, "
                "khong can nhan @ nua. Dung `/chatoff` neu thay minh noi nhieu qua."
            )

    @app_commands.command(name="chatoff", description="Tat che do tu dong, can @bot de chat lai.")
    @app_commands.guild_only()
    async def chat_off(self, interaction: discord.Interaction):
        if not helpers.has_perm(interaction.user, "manage_channels"):
            await interaction.response.send_message("Cần quyền Manage Channels để tắt chế độ này 🙅", ephemeral=True)
            return
        cid = interaction.channel_id
        if cid in self.active_channels:
            self.active_channels.discard(cid)
            await db.remove_active_channel(cid)
            await interaction.response.send_message("🛑 **Tat che do tu dong.** Muon tro chuyen lai thi nhan @minh nhe.")
        else:
            await interaction.response.send_message("Minh dau co dang tu nhap hoi dau 🤷")

    @app_commands.command(name="reset", description="Xoa sach du lieu va tri nho chat cua ban.")
    async def reset(self, interaction: discord.Interaction):
        await db.clear_all_user_data(interaction.user.id)
        await interaction.response.send_message("🧹 Xoa sach tri nho ve ban roi. Nhu chua tung gap nhau... *xoa nuoc mat*")

    @app_commands.command(name="clear", description="Xoa lich su chat hien tai (giu nguyen cai dat).")
    async def clear(self, interaction: discord.Interaction):
        await db.clear_chat_history(interaction.channel_id, interaction.user.id)
        await interaction.response.send_message("🧹 Don sach lich su chat. Bat dau mot cuoc tinh moi~")

    @app_commands.command(name="language", description="Doi ngon ngu mac dinh cua bot.")
    @app_commands.describe(lang="Vi du: Tieng Viet, English, 日本語...")
    async def language(self, interaction: discord.Interaction, lang: str):
        await db.set_user_setting(interaction.user.id, "language", lang)
        await interaction.response.send_message(f"✅ Ngôn ngữ mac dinh da doi sang: **{lang}**")

    @app_commands.command(name="persona", description="Thay doi tinh cach nhan vat cua bot.")
    @app_commands.describe(mo_ta="Vi du: mot ong gia kho tinh, thich ca khia nhung tam tot")
    @app_commands.rename(mo_ta="description")
    async def persona(self, interaction: discord.Interaction, mo_ta: str):
        await db.set_user_setting(interaction.user.id, "persona", mo_ta)
        await interaction.response.send_message(f"🎭 Ok, gio minh se dong vai:\n> {mo_ta}")

    @app_commands.command(name="settings", description="Xem cai dat hien tai cua ban.")
    async def settings(self, interaction: discord.Interaction):
        prefs = await db.get_user_settings_or_default(interaction.user.id)
        embed = discord.Embed(title="⚙️ Cài đặt của bạn", color=discord.Color.green())
        embed.add_field(name="Ngôn ngữ", value=prefs["language"], inline=True)
        embed.add_field(name="Version", value=config.BOT_VERSION, inline=True)
        embed.add_field(name="Persona", value=prefs["persona"][:300], inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="history", description="Xem lai doan hoi thoai gan day ma bot nho ve ban.")
    async def history(self, interaction: discord.Interaction):
        msgs = await db.get_chat_history(interaction.channel_id, interaction.user.id, limit=config.HISTORY_LENGTH)
        if not msgs:
            await interaction.response.send_message("Minh chua nho gi ve ban ca. Chat voi minh da nao~")
            return
        lines = []
        for m in msgs[-8:]:
            role = "🧑 Bạn" if m["role"] == "user" else "🤖 Bot"
            content = m["content"] if isinstance(m["content"], str) else "[ảnh/file]"
            lines.append(f"**{role}:** {content[:250]}")
        embed = discord.Embed(
            title="🧠 Đoạn hội thoại bot nhớ",
            description="\n\n".join(lines),
            color=discord.Color.blue(),
        )
        await interaction.response.send_message(embed=embed)

    # --------------------- Xu ly tin nhan ---------------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        pub = self.bot.get_cog("Public")
        if pub is not None and pub.is_blacklisted(message.author.id, message.guild.id if message.guild else None):
            return

        is_dm = isinstance(message.channel, discord.DMChannel)
        if is_dm:
            # Tin DM của chủ bot là lệnh (thông báo, !ban...) thì cog OwnerDM xử lý, không trả lời bằng AI
            owner_cog = self.bot.get_cog("OwnerDM")
            if owner_cog is not None and owner_cog.is_owner_command(message):
                return
            # Người dùng đang trả lời tin /dm của mod (trong 60 giây) -> chuyển cho mod thay vì để AI trả lời
            mod_cog = self.bot.get_cog("Moderation")
            if mod_cog is not None and await mod_cog.handle_dm_reply(message):
                return
        is_mentioned = self.bot.user in message.mentions
        in_active = message.channel.id in self.active_channels
        user_text = self.strip_mention(message.content)
        # "@bot !..." = gọi lệnh bằng lời. Cũng nhận khi người dùng tag nhầm role riêng của bot.
        role = getattr(message.guild, "self_role", None) if message.guild else None
        role_tagged = role is not None and role in message.role_mentions
        cmd_text = user_text.replace(f"<@&{role.id}>", "").strip() if role_tagged else user_text
        wants_command = (is_dm or is_mentioned or role_tagged) and cmd_text.startswith(textcmd.MARK)
        if not (is_dm or is_mentioned or in_active or wants_command):
            return

        if not user_text and not message.attachments:
            await helpers.safe_react(message, "👀")
            return

        # Chống spam: mỗi người tối thiểu 3 giây giữa 2 lần hỏi AI
        now = time.time()
        if now - self._last_ask.get(message.author.id, 0) < 3:
            await helpers.safe_react(message, "🕐")
            return
        self._last_ask[message.author.id] = now
        if len(self._last_ask) > 2000:
            self._last_ask = {k: v for k, v in self._last_ask.items() if now - v < 60}

        if wants_command:
            request = cmd_text[len(textcmd.MARK):].strip()
            if await textcmd.handle(self.bot, message, request):
                return
            user_text = request   # không phải lệnh -> trò chuyện bình thường

        react_task = asyncio.create_task(helpers.safe_react(message, "⏳"))

        # Doc dinh kem: anh + file text
        image_parts = []
        file_content = ""
        for att in message.attachments:
            if att.content_type and att.content_type.startswith("image/"):
                if len(image_parts) >= config.MAX_IMAGES_PER_MESSAGE or att.size > config.MAX_IMAGE_BYTES:
                    continue
                try:
                    raw = await att.read()
                    b64 = base64.b64encode(raw).decode("utf-8")
                    image_parts.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{att.content_type};base64,{b64}"},
                    })
                except Exception as e:
                    print(f"[LOI DOC ANH] {e}")
            elif att.size < config.MAX_FILE_BYTES and att.filename.endswith(config.TEXT_FILE_EXTENSIONS):
                try:
                    raw = await att.read()
                    file_content += f"\n\n--- Noi dung file {att.filename} ---\n"
                    file_content += raw.decode("utf-8", errors="ignore")[: config.MAX_FILE_CHARS]
                except Exception as e:
                    print(f"[LOI DOC FILE] {e}")

        prompt = (user_text + file_content).strip()
        if not prompt:
            prompt = "Mo ta giup minh noi dung nay." if image_parts else "Chao ban!"

        api_content = ([{"type": "text", "text": prompt}] + image_parts) if image_parts else prompt

        history_text = prompt
        if image_parts:
            history_text += f"\n[Gui {len(image_parts)} anh - khong luu vao bo nho]"

        prefs, history = await asyncio.gather(
            db.get_user_settings_or_default(message.author.id),
            db.get_chat_history(message.channel.id, message.author.id, limit=config.HISTORY_LENGTH),
        )
        system_prompt = (
            f"{prefs['persona']}\n"
            f"- LUON tra loi bang ngon ngu nay (tru khi nguoi dung yeu cau khac): **{prefs['language']}**.\n"
            f"- Nguoi dang noi chuyen voi ban la: '{message.author.display_name}'.\n"
            "- Tra loi ngan gon, di thang van de, dinh dang Markdown khi can.\n"
            "- Co the tha emoji Discord (:smile:...) cho sinh dong."
            + self.context_block(message)
        )

        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": api_content})

        async with message.channel.typing():
            try:
                reply = await self.stream_reply(message, messages) if config.CHAT_STREAM and not image_parts_too_big(image_parts) else None
                if reply is None:   # không stream được -> gọi bình thường
                    resp = await ai_client.acomplete(messages, temperature=0.8, max_tokens=config.CHAT_MAX_TOKENS)
                    reply = ai_client.reply_text(resp) or "..."
                    await self.split_and_send(message.channel, reply, reference=message)
                await db.add_chat_message(message.channel.id, message.author.id, "user", history_text, config.HISTORY_LENGTH)
                await db.add_chat_message(message.channel.id, message.author.id, "assistant", reply, config.HISTORY_LENGTH)
                await react_task
                try:
                    await message.remove_reaction("⏳", self.bot.user)
                    await message.add_reaction("✅")
                except (discord.Forbidden, discord.HTTPException):
                    pass
            except Exception as e:
                await react_task
                print(f"[GEMINI LOI] {type(e).__name__}: {str(e)[:300]}")
                await helpers.safe_reply(message, ai_client.friendly_error(e))
                try:
                    await message.remove_reaction("⏳", self.bot.user)
                    await message.add_reaction("❌")
                except (discord.Forbidden, discord.HTTPException):
                    pass


async def setup(bot: commands.Bot):
    await bot.add_cog(AIChat(bot))
