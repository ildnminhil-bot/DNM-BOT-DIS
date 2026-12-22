"""
Cog Welcome: chào thành viên mới, tạm biệt thành viên rời đi, tự cấp role khi vào server.

Kênh lấy từ /setchannel (loại "Chào mừng" / "Tạm biệt") hoặc tự dò theo tên kênh
(`chào-mừng`, `welcome`, `tạm-biệt`...). Tin nhắn dùng mẫu có các biến:
{user} (tag), {name} (tên), {server} (tên server), {count} (số thành viên).
"""
import json
import re
import urllib.parse

import discord
from discord import app_commands
from discord.ext import commands

import db
import helpers
from helpers import has_perm

DEFAULTS = {
    "welcome": "👋 Chào mừng {user} đến với **{server}**! Bạn là thành viên thứ **{count}**. Nhớ ghé đọc luật và chào mọi người nhé!",
    "goodbye": "😢 **{name}** đã rời **{server}**. Hẹn gặp lại nha!",
}
IMG_EXT = (".gif", ".png", ".jpg", ".jpeg", ".webp")
IMG_HOSTS = ("media.giphy.com", "i.giphy.com", "media.tenor.com", "c.tenor.com", "i.imgur.com",
             "cdn.discordapp.com", "media.discordapp.net")
CLEAR_WORDS = ("xoa", "tat", "none", "-")
HEX_RE = re.compile(r"#?([0-9a-fA-F]{6})")


def check_image_url(url: str):
    """Trả về URL hợp lệ, hoặc None nếu không dùng được làm ảnh/GIF cho embed."""
    url = url.strip()
    if len(url) > 500 or " " in url:
        return None
    p = urllib.parse.urlparse(url)
    if p.scheme != "https" or not p.netloc:
        return None
    if p.path.lower().endswith(IMG_EXT) or p.netloc.lower() in IMG_HOSTS:
        return url
    return None


def build_message(cfg: dict, member: discord.Member, guild: discord.Guild, kind: str):
    """Dựng (nội dung chữ, embed) từ cấu hình đã lưu. kieu='text' -> chỉ chữ, không embed."""
    text = render(cfg["message"], member, guild)
    ping = member.mention if (cfg.get("ping") and kind == "welcome") else None
    if cfg.get("style") == "text":
        return (f"{ping} {text}" if ping else text)[:2000], None
    default_color = 0x57F287 if kind == "welcome" else 0x95A5A6
    embed = discord.Embed(description=text, color=discord.Color(cfg.get("color", default_color)))
    if cfg.get("title"):
        embed.title = render(cfg["title"], member, guild)[:250]
    thumb = cfg.get("thumb", "avatar")
    if thumb == "avatar":
        embed.set_thumbnail(url=member.display_avatar.url)
    elif thumb:
        embed.set_thumbnail(url=thumb)
    if cfg.get("image"):
        embed.set_image(url=cfg["image"])
    if cfg.get("footer"):
        embed.set_footer(text=render(cfg["footer"], member, guild)[:200])
    return ping, embed


CHOICES = [app_commands.Choice(name="Chào mừng", value="welcome"), app_commands.Choice(name="Tạm biệt", value="goodbye")]


def render(template: str, member: discord.Member, guild: discord.Guild) -> str:
    """Thay biến bằng chuỗi thường (KHÔNG dùng str.format để mẫu do người dùng nhập không đọc được thuộc tính đối tượng)."""
    out = template
    for key, value in (
        ("{user}", member.mention),
        ("{name}", member.display_name),
        ("{server}", guild.name),
        ("{count}", str(guild.member_count)),
        ("{tag}", str(member)),
        ("{id}", str(member.id)),
        ("{created}", member.created_at.strftime("%d/%m/%Y")),
    ):
        out = out.replace(key, value)
    return out[:1900]


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _get_cfg(self, guild_id: int, kind: str) -> dict:
        raw = await db.get_kv(guild_id, kind)
        cfg = {"enabled": True, "message": DEFAULTS[kind]}
        if raw:
            try:
                cfg.update(json.loads(raw))
            except (ValueError, TypeError):
                pass
        return cfg

    async def _save_cfg(self, guild_id: int, kind: str, cfg: dict):
        await db.set_kv(guild_id, kind, json.dumps(cfg, ensure_ascii=False))

    async def _send(self, guild: discord.Guild, member: discord.Member, kind: str) -> bool:
        cfg = await self._get_cfg(guild.id, kind)
        if not cfg.get("enabled", True):
            return False
        channel = await helpers.resolve_channel(guild, kind)
        if channel is None:
            return False
        content, embed = build_message(cfg, member, guild, kind)
        delay = cfg.get("delete_after") or None
        if kind == "welcome" and cfg.get("dm"):
            try:
                await member.send(f"👋 Tin nhắn chào từ **{guild.name}**:", embed=embed) if embed else await member.send(content)
            except (discord.Forbidden, discord.HTTPException):
                pass
        try:
            await channel.send(content, embed=embed, delete_after=delay,
                               allowed_mentions=discord.AllowedMentions(users=True))
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        await self._send(member.guild, member, "welcome")
        raw = await db.get_kv(member.guild.id, "autorole")
        if raw and raw.isdigit():
            role = member.guild.get_role(int(raw))
            # Không bao giờ tự cấp role có quyền quản trị
            if role is not None and not helpers.role_is_dangerous(role) and helpers.role_block_reason(member.guild, None, role) is None:
                try:
                    await member.add_roles(role, reason="Auto-role khi vào server")
                except (discord.Forbidden, discord.HTTPException):
                    pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        await self._send(member.guild, member, "goodbye")

    # ---------------- Lệnh ----------------
    async def _set(self, interaction: discord.Interaction, kind: str, kenh, tin_nhan):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self._get_cfg(interaction.guild_id, kind)
        cfg["enabled"] = True
        if tin_nhan:
            cfg["message"] = tin_nhan[:1500]
        await self._save_cfg(interaction.guild_id, kind, cfg)
        if kenh is not None:
            await db.set_channel(interaction.guild_id, kind, kenh.id)
            helpers.invalidate_channel_cache(interaction.guild_id, kind)
        channel = await helpers.resolve_channel(interaction.guild, kind)
        where = channel.mention if channel else "❌ chưa có kênh (hãy chọn `channel` hoặc đặt tên kênh phù hợp)"
        label = "chào mừng" if kind == "welcome" else "tạm biệt"
        await interaction.response.send_message(
            f"✅ Đã bật tin nhắn **{label}** tại {where}.\nMẫu: {cfg['message']}\n"
            "*Biến dùng được: `{user}` `{name}` `{server}` `{count}`*"
        )

    @app_commands.command(name="welcome_set", description="Bật & cấu hình tin nhắn chào mừng thành viên mới.")
    @app_commands.describe(kenh="Kênh đăng lời chào (bỏ trống = giữ/tự dò)", tin_nhan="Mẫu tin: dùng {user} {name} {server} {count}")
    @app_commands.guild_only()
    @app_commands.rename(kenh="channel", tin_nhan="message")
    async def welcome_set(self, interaction: discord.Interaction, kenh: discord.TextChannel = None, tin_nhan: str = None):
        await self._set(interaction, "welcome", kenh, tin_nhan)

    @app_commands.command(name="goodbye_set", description="Bật & cấu hình tin nhắn tạm biệt khi có người rời server.")
    @app_commands.describe(kenh="Kênh đăng (bỏ trống = giữ/tự dò)", tin_nhan="Mẫu tin: dùng {name} {server} {count}")
    @app_commands.guild_only()
    @app_commands.rename(kenh="channel", tin_nhan="message")
    async def goodbye_set(self, interaction: discord.Interaction, kenh: discord.TextChannel = None, tin_nhan: str = None):
        await self._set(interaction, "goodbye", kenh, tin_nhan)

    @app_commands.command(name="welcome_style", description="Tùy chỉnh giao diện lời chào / tạm biệt: ảnh GIF, tiêu đề, màu, DM...")
    @app_commands.describe(
        loai="Chỉnh cho lời chào hay tạm biệt",
        tieu_de="Tiêu đề lớn (dùng được {user} {name} {server} {count}). Gõ 'xoa' để bỏ",
        anh_lon="Link ảnh/GIF lớn (https, đuôi .gif/.png/.jpg hoặc giphy/tenor/imgur). 'xoa' để bỏ",
        anh_nho="Ảnh nhỏ góc phải: 'avatar' (mặc định), 'xoa' (không hiện) hoặc link ảnh",
        mau="Màu viền hex, ví dụ #ff66aa. 'xoa' để về mặc định",
        chan_trang="Dòng chữ nhỏ cuối khung. 'xoa' để bỏ",
        kieu="Dạng embed (đẹp, mặc định) hay chữ thường",
        ping="Có tag người mới bên ngoài khung để họ nhận thông báo (chỉ lời chào)",
        gui_dm="Gửi thêm bản chào vào DM người mới (chỉ lời chào)",
        tu_xoa_giay="Tự xóa tin sau N giây (0 = giữ mãi, tối đa 3600)")
    @app_commands.choices(loai=CHOICES, kieu=[app_commands.Choice(name="Embed (đẹp)", value="embed"),
                                              app_commands.Choice(name="Chữ thường", value="text")])
    @app_commands.guild_only()
    @app_commands.rename(loai="type", tieu_de="title", anh_lon="image", anh_nho="thumbnail", mau="color", chan_trang="footer", kieu="style", gui_dm="send_dm", tu_xoa_giay="delete_after")
    async def welcome_style(self, interaction: discord.Interaction, loai: app_commands.Choice[str],
                            tieu_de: str = None, anh_lon: str = None, anh_nho: str = None, mau: str = None,
                            chan_trang: str = None, kieu: app_commands.Choice[str] = None, ping: bool = None,
                            gui_dm: bool = None, tu_xoa_giay: app_commands.Range[int, 0, 3600] = None):
        if not has_perm(interaction.user, "manage_guild"):
            return await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
        cfg = await self._get_cfg(interaction.guild_id, loai.value)
        errors = []

        def clear(v):
            return v.strip().lower() in CLEAR_WORDS

        if tieu_de is not None:
            cfg.pop("title", None) if clear(tieu_de) else cfg.__setitem__("title", tieu_de[:250])
        if chan_trang is not None:
            cfg.pop("footer", None) if clear(chan_trang) else cfg.__setitem__("footer", chan_trang[:200])
        if anh_lon is not None:
            if clear(anh_lon):
                cfg.pop("image", None)
            elif check_image_url(anh_lon):
                cfg["image"] = anh_lon.strip()
            else:
                errors.append("`image` phải là link **https** trực tiếp tới ảnh/GIF (đuôi .gif .png .jpg .webp, hoặc giphy / tenor / imgur).")
        if anh_nho is not None:
            v = anh_nho.strip().lower()
            if v == "avatar":
                cfg["thumb"] = "avatar"
            elif clear(anh_nho):
                cfg["thumb"] = ""
            elif check_image_url(anh_nho):
                cfg["thumb"] = anh_nho.strip()
            else:
                errors.append("`thumbnail` phải là `avatar`, `xoa` hoặc link ảnh https hợp lệ.")
        if mau is not None:
            m = HEX_RE.fullmatch(mau.strip())
            if clear(mau):
                cfg.pop("color", None)
            elif m:
                cfg["color"] = int(m.group(1), 16)
            else:
                errors.append("`color` phải dạng hex 6 ký tự, ví dụ `#ff66aa`.")
        if kieu is not None:
            cfg["style"] = kieu.value
        if ping is not None:
            cfg["ping"] = ping
        if gui_dm is not None:
            cfg["dm"] = gui_dm
        if tu_xoa_giay is not None:
            cfg["delete_after"] = tu_xoa_giay
        await self._save_cfg(interaction.guild_id, loai.value, cfg)
        content, embed = build_message(cfg, interaction.user, interaction.guild, loai.value)
        note = ("⚠️ " + " ".join(errors) + "\n") if errors else ""
        note += ("Lưu ý: link ảnh đính kèm của Discord (cdn.discordapp.com) sẽ **hết hạn** sau một thời gian; "
                 "nên dùng link giphy / tenor / imgur để GIF không bị mất.\n") if (cfg.get("image") or "").startswith("https://cdn.discordapp") else ""
        enabled = "" if cfg.get("enabled", True) else "⚠️ Lời này đang TẮT — bật lại bằng `/welcome_set` hoặc `/goodbye_set`.\n"
        await interaction.response.send_message(f"✅ Đã lưu giao diện. Đây là bản xem thử:\n{note}{enabled}" + (content or ""), embed=embed,
                                                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="welcome_off", description="Tắt tin nhắn chào mừng hoặc tạm biệt.")
    @app_commands.describe(loai="Tắt loại tin nào")
    @app_commands.choices(loai=CHOICES)
    @app_commands.guild_only()
    @app_commands.rename(loai="type")
    async def welcome_tat(self, interaction: discord.Interaction, loai: app_commands.Choice[str]):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self._get_cfg(interaction.guild_id, loai.value)
        cfg["enabled"] = False
        await self._save_cfg(interaction.guild_id, loai.value, cfg)
        await interaction.response.send_message(f"🔕 Đã tắt tin nhắn **{loai.name.lower()}**. Bật lại bằng `/{loai.value}_set`.")

    @app_commands.command(name="welcome_test", description="Xem thử tin nhắn chào mừng / tạm biệt với chính bạn.")
    @app_commands.describe(loai="Loại tin cần xem thử")
    @app_commands.choices(loai=CHOICES)
    @app_commands.guild_only()
    @app_commands.rename(loai="type")
    async def welcome_test(self, interaction: discord.Interaction, loai: app_commands.Choice[str]):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self._get_cfg(interaction.guild_id, loai.value)
        content, embed = build_message(cfg, interaction.user, interaction.guild, loai.value)
        status = "" if cfg.get("enabled", True) else "\n*(Đang TẮT)*"
        head = f"👀 **Xem thử:**{status}" + (f"\n{content}" if content else "")
        await interaction.response.send_message(head, embed=embed, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="autorole", description="Đặt role tự cấp cho thành viên mới vào server.")
    @app_commands.describe(role="Role tự cấp")
    @app_commands.guild_only()
    async def autorole(self, interaction: discord.Interaction, role: discord.Role):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        reason = helpers.role_block_reason(interaction.guild, interaction.user, role)
        if reason is None and helpers.role_is_dangerous(role):
            reason = "Role có quyền quản trị không được dùng làm auto-role."
        if reason:
            await interaction.response.send_message(f"🚫 {reason}", ephemeral=True)
            return
        await db.set_kv(interaction.guild_id, "autorole", str(role.id))
        await interaction.response.send_message(f"✅ Thành viên mới sẽ tự nhận role **{role.name}**.",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="autorole_off", description="Tắt auto-role cho thành viên mới.")
    @app_commands.guild_only()
    async def autorole_tat(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        await db.delete_kv(interaction.guild_id, "autorole")
        await interaction.response.send_message("🔕 Đã tắt auto-role.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Welcome(bot))
