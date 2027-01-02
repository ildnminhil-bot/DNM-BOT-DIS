"""/ticket (kèm partner tự động) và /autoreply (trả lời theo từ khoá, độc lập với ticket)."""
import asyncio
import json
import re
import time
import unicodedata

import discord
from discord import app_commands
from discord.ext import commands

import db
import helpers

PARTNER_WORDS = re.compile(r"(?<!\w)(pn|pnsv|ptn|partner|parner|patner|partnersv|hợp tác|hop tac)(?!\w)")
INVITE = re.compile(r"(discord\.gg|discord(app)?\.com/invite)/[\w-]+", re.I)
NONE = discord.AllowedMentions.none()


def norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").casefold().strip()


async def load(guild_id: int, key: str) -> dict:
    try:
        return json.loads(await db.get_kv(guild_id, key) or "{}")
    except ValueError:
        return {}


async def save(guild_id: int, key: str, data: dict):
    await db.set_kv(guild_id, key, json.dumps(data, ensure_ascii=False))


def opener_of(channel) -> int:
    found = re.fullmatch(r"ticket:(\d+)", getattr(channel, "topic", None) or "")
    return int(found.group(1)) if found else 0


async def is_staff(member, guild_id: int) -> bool:
    role = (await load(guild_id, "ticket")).get("role")
    return helpers.has_perm(member, "manage_channels") or any(r.id == role for r in getattr(member, "roles", []))


async def allowed(interaction) -> bool:
    if helpers.has_perm(interaction.user, "manage_guild"):
        return True
    await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
    return False


class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)   # nút vẫn chạy sau khi bot khởi động lại
        self.lock = asyncio.Lock()

    @discord.ui.button(label="Tạo ticket", emoji="🎫", style=discord.ButtonStyle.success, custom_id="ticket:open")
    async def open_ticket(self, interaction: discord.Interaction, _button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild, user = interaction.guild, interaction.user
        async with self.lock:
            old = next((c for c in guild.text_channels if opener_of(c) == user.id), None)
            if old:
                return await interaction.followup.send(f"Bạn đang có ticket rồi: {old.mention}", ephemeral=True)
            role = guild.get_role((await load(guild.id, "ticket")).get("role") or 0)
            allow = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                read_message_history=True, attach_files=True)
            overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                          user: allow, guild.me: allow}
            if role:
                overwrites[role] = allow
            try:
                channel = await guild.create_text_channel(
                    f"support-{user.name}"[:90], category=interaction.channel.category,
                    overwrites=overwrites, topic=f"ticket:{user.id}")
            except discord.HTTPException as e:
                print(f"[TICKET] không tạo được kênh: {e}")
                return await interaction.followup.send("Bot thiếu quyền **Manage Channels** để tạo ticket.", ephemeral=True)
        embed = discord.Embed(
            title="Ticket đã tạo", color=discord.Color.blue(),
            description=f"Chào {user.mention}, bạn cần hỗ trợ gì cứ nhắn ở đây.\nMuốn partner thì nhắn **pn** nhé.")
        await channel.send(f"{user.mention} {role.mention if role else ''}", embed=embed, view=TicketView(),
                           allowed_mentions=discord.AllowedMentions(users=True, roles=True, everyone=False))
        await interaction.followup.send(f"Đã tạo {channel.mention}", ephemeral=True)


class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Đóng", emoji="🔒", style=discord.ButtonStyle.secondary, custom_id="ticket:close")
    async def close(self, interaction: discord.Interaction, _button):
        if interaction.user.id != opener_of(interaction.channel) and not await is_staff(interaction.user, interaction.guild_id):
            return await interaction.response.send_message("Bạn không đóng được ticket này.", ephemeral=True)
        await interaction.response.send_message("🔒 Ticket sẽ bị xóa sau 5 giây.")
        await asyncio.sleep(5)
        try:
            await interaction.channel.delete(reason=f"Đóng ticket bởi {interaction.user}")
        except discord.HTTPException as e:
            print(f"[TICKET] không xóa được kênh: {e}")

    @discord.ui.button(label="Nhận", emoji="🙌", style=discord.ButtonStyle.secondary, custom_id="ticket:claim")
    async def claim(self, interaction: discord.Interaction, _button):
        if not await is_staff(interaction.user, interaction.guild_id):
            return await interaction.response.send_message("Chỉ đội hỗ trợ nhận được ticket.", ephemeral=True)
        await interaction.response.send_message(f"🙌 {interaction.user.mention} đã nhận ticket.", allowed_mentions=NONE)


class PostModal(discord.ui.Modal, title="Post server của bạn"):
    def __init__(self, current: str):
        super().__init__()
        self.post = discord.ui.TextInput(label="Nội dung post (có link mời)", style=discord.TextStyle.paragraph,
                                         max_length=4000, default=current or None)
        self.add_item(self.post)

    async def on_submit(self, interaction: discord.Interaction):
        data = await load(interaction.guild_id, "ticket")
        data["post"] = self.post.value
        await save(interaction.guild_id, "ticket", data)
        await interaction.response.send_message("✅ Đã lưu post server.", ephemeral=True)


@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
class Ticket(commands.GroupCog, group_name="ticket", group_description="Ticket và partner"):
    def __init__(self, bot):
        self.bot = bot
        self.busy, self.last_reply = set(), {}

    async def cog_load(self):
        self.bot.add_view(PanelView())
        self.bot.add_view(TicketView())

    @app_commands.command(name="panel", description="Đăng bảng tạo ticket ở kênh này")
    @app_commands.describe(support_role="Role được xem và xử lý ticket", title="Tiêu đề", content="Nội dung bảng")
    async def panel(self, interaction: discord.Interaction, support_role: discord.Role = None,
                    title: str = "Hỗ trợ Thành viên", content: str = None):
        if not await allowed(interaction):
            return
        if support_role:
            data = await load(interaction.guild_id, "ticket")
            data["role"] = support_role.id
            await save(interaction.guild_id, "ticket", data)
        embed = discord.Embed(title=title, color=discord.Color.magenta(), description=content or (
            "**BẠN MUỐN PN SERVER?**\nBạn cần hỗ trợ, thắc mắc hoặc báo lỗi?\n"
            "Hãy bấm nút bên dưới để tạo kênh riêng với đội ngũ.\n\n**Lưu ý:**\n"
            "• Nêu rõ vấn đề ngay khi mở ticket.\n• Không spam mở nhiều ticket."))
        try:
            await interaction.channel.send(embed=embed, view=PanelView())
        except discord.HTTPException:
            return await interaction.response.send_message("Bot không gửi được vào kênh này.", ephemeral=True)
        await interaction.response.send_message("✅ Đã đăng bảng ticket.", ephemeral=True)

    @app_commands.command(name="partner", description="Cài kênh partner và post server của bạn")
    @app_commands.describe(channel="Kênh sẽ dán post của người xin partner")
    async def partner(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if not await allowed(interaction):
            return
        data = await load(interaction.guild_id, "ticket")
        data["channel"] = channel.id
        await save(interaction.guild_id, "ticket", data)
        await interaction.response.send_modal(PostModal(data.get("post", "")))

    # ---------------- nghe tin nhắn ----------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or self.bot.user in message.mentions:
            return
        off = await load(message.guild.id, "chat_off") or []
        if message.channel.id in off:
            return
        if opener_of(message.channel) == message.author.id and await self.partner_flow(message):
            return
        text = norm(message.content)
        if not text:
            return
        for keyword, (reply, anywhere) in (await load(message.guild.id, "autoreply")).items():
            if text == keyword or (anywhere and re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", text)):
                if time.monotonic() - self.last_reply.get(message.channel.id, -9) >= 2:
                    self.last_reply[message.channel.id] = time.monotonic()
                    try:
                        await message.reply(reply, mention_author=False, allowed_mentions=NONE)
                    except discord.HTTPException as e:
                        print(f"[AUTOREPLY] không gửi được: {e}")
                return

    async def partner_flow(self, message) -> bool:
        channel, guild = message.channel, message.guild
        state = await db.get_kv(guild.id, f"tkp:{channel.id}")
        asked = PARTNER_WORDS.search(norm(message.content))
        if state == "done" or not (asked or state == "wait") or channel.id in self.busy:
            return False
        data = await load(guild.id, "ticket")
        target = guild.get_channel(data.get("channel") or 0)
        if not target or not data.get("post"):
            await channel.send("Chủ server chưa cài partner (`/ticket partner`), bạn chờ hỗ trợ nhé.")
            return True
        if not INVITE.search(message.content):
            if state != "wait":
                await db.set_kv(guild.id, f"tkp:{channel.id}", "wait")
                await channel.send("🤝 Bạn dán **post server của bạn** (có link mời `discord.gg/...`) vào đây nhé.")
            elif len(message.content) > 60:
                await channel.send("Post chưa có link mời `discord.gg/...`, bạn gửi lại giúp mình.")
            return True
        self.busy.add(channel.id)
        try:
            files = [await a.to_file() for a in message.attachments[:10]]
            chunks = helpers.chunk_text(message.content, 2000)
            for i, chunk in enumerate(chunks):
                await target.send(chunk, files=files if i == len(chunks) - 1 else [], allowed_mentions=NONE)
            await db.set_kv(guild.id, f"tkp:{channel.id}", "done")
            await channel.send(f"✅ Đã đăng post của bạn ở {target.mention}. Đây là post bên mình, bạn đăng giúp nhé 👇")
            for chunk in helpers.chunk_text(data["post"], 2000):
                await channel.send(chunk, allowed_mentions=NONE)
        except discord.HTTPException as e:
            print(f"[PARTNER] lỗi: {e}")
            await channel.send("Bot chưa đăng được post, bạn chờ đội hỗ trợ nhé.")
        finally:
            self.busy.discard(channel.id)
        return True


@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
class AutoReply(commands.GroupCog, group_name="autoreply", group_description="Trả lời tự động theo từ khoá"):
    @app_commands.command(name="add", description="Nhắn từ khoá thì bot nói câu đã cài")
    @app_commands.describe(keyword="Ví dụ: ?", reply="Câu bot trả lời",
                           anywhere="True: từ khoá nằm trong câu cũng tính")
    async def add(self, interaction: discord.Interaction, keyword: str, reply: str, anywhere: bool = False):
        if not await allowed(interaction):
            return
        rules = await load(interaction.guild_id, "autoreply")
        if not norm(keyword) or (len(rules) >= 100 and norm(keyword) not in rules):
            return await interaction.response.send_message("Từ khoá trống hoặc đã đủ 100 từ.", ephemeral=True)
        rules[norm(keyword)] = [reply[:1500], anywhere]
        await save(interaction.guild_id, "autoreply", rules)
        await interaction.response.send_message(f"✅ Nhắn `{keyword}` → {reply[:1500]}", ephemeral=True)

    @app_commands.command(name="remove", description="Xóa một từ khoá")
    async def remove(self, interaction: discord.Interaction, keyword: str):
        if not await allowed(interaction):
            return
        rules = await load(interaction.guild_id, "autoreply")
        found = rules.pop(norm(keyword), None)
        await save(interaction.guild_id, "autoreply", rules)
        await interaction.response.send_message("🗑️ Đã xóa." if found else "Không có từ khoá đó.", ephemeral=True)

    @app_commands.command(name="list", description="Xem các từ khoá")
    async def list_rules(self, interaction: discord.Interaction):
        rules = await load(interaction.guild_id, "autoreply")
        text = "\n".join(f"`{k}` → {v[0][:80]}" for k, v in rules.items()) or "Chưa có từ khoá nào."
        await interaction.response.send_message(text[:1900], ephemeral=True, allowed_mentions=NONE)


async def setup(bot):
    await bot.add_cog(Ticket(bot))
    await bot.add_cog(AutoReply())
