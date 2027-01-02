"""
Bot Discord + Gemini - v9.0.0
Chạy trên Render (Web Service): python main.py

Điểm quan trọng để chạy ổn trên Render:
- Web server (health check) mở port NGAY ĐẦU, trước khi bot đăng nhập Discord.
- Dữ liệu (chat, warn, nhắc nhở, cấu hình kênh...) được khởi tạo (db.init_db())
  TRƯỚC khi nạp cogs, vì nhiều cog đọc dữ liệu cũ ngay trong cog_load().
- Cogs được nạp trong setup_hook (chạy 1 lần), KHÔNG nạp trong on_ready
  (on_ready có thể chạy nhiều lần mỗi khi bot reconnect).
- Nếu chưa bật Privileged Intents trên Developer Portal, bot không crash-loop
  mà tự chạy chế độ hạn chế và ghi log hướng dẫn.
- Nếu Discord chặn IP của Render (HTTP 429 / Cloudflare 1015), bot đợi rồi thử lại
  thay vì chết liên tục.
"""
import asyncio
import signal
import time
import traceback

import aiohttp
import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands

import config
import db
import helpers
import persist
import textcmd

START_TIME = time.time()

EXTENSIONS = (
    "cogs.ai_chat",
    "cogs.moderation",
    "cogs.management",
    "cogs.reminders",
    "cogs.fun",
    "cogs.utility",
    "cogs.channels",
    "cogs.owner",
    "cogs.welcome",
    "cogs.levels",
    "cogs.ai_tools",
    "cogs.public",
    "cogs.extras",
    "cogs.ticket",
)


class GeminiBot(commands.Bot):
    async def setup_hook(self):
        # Chạy đúng 1 lần trước khi bot kết nối gateway
        self.db_was_new = await db.init_db()
        print("[DB] Da khoi tao SQLite tai", config.DB_PATH, "(moi tao)" if self.db_was_new else "")
        self.tree.on_error = self.on_app_command_error

        # Khôi phục TRƯỚC khi nạp cogs vì cog đọc dữ liệu cũ trong cog_load()
        if self.db_was_new and config.AUTO_RESTORE:
            result = await persist.restore_latest(self)
            if result == "restored":
                self.db_was_new = False
            elif result == "failed":
                print("[KHOI PHUC] Tạm ngừng tự sao lưu. Gửi file sao lưu cho bot kèm !khoiphuc.")

        for ext in EXTENSIONS:
            # Thử "cogs.ten" trước; nếu repo để file phẳng (không có thư mục cogs/)
            # thì tự thử "ten" ở thư mục gốc.
            flat = ext.split(".")[-1]
            loaded = False
            for candidate in (ext, flat):
                try:
                    await self.load_extension(candidate)
                    print(f"[COG] Da nap {candidate}")
                    loaded = True
                    # gỡ ngay sau mỗi cog để chừa chỗ (Discord tối đa 100 lệnh)
                    for name in config.REMOVED_COMMANDS:
                        self.tree.remove_command(name)
                    break
                except commands.ExtensionNotFound:
                    continue
                except ModuleNotFoundError as e:
                    # Chỉ bỏ qua nếu thiếu chính module/thư mục cogs; lỗi thiếu thư viện khác thì báo
                    if e.name in (candidate, "cogs"):
                        continue
                    print(f"[COG LOI] {candidate} thieu thu vien: {e}")
                    traceback.print_exc()
                    loaded = True
                    break
                except Exception:
                    print(f"[COG LOI] Khong nap duoc {candidate}:")
                    traceback.print_exc()
                    loaded = True
                    break
            if not loaded:
                print(f"[COG LOI] Khong tim thay file cho {ext} (da thu {ext} va {flat})")
        if config.TEXT_ONLY_COMMANDS:
            moved = textcmd.move_to_text(self, config.TEXT_ONLY_COMMANDS)
            print(f"[LENH] Chỉ gọi bằng lời (@bot !): {', '.join(moved) or 'không có lệnh nào khớp'}")
        if config.SYNC_COMMANDS:
            try:
                synced = await self.tree.sync()
                print(f"[SYNC] Dong bo {len(synced)} lenh slash (/)")
            except Exception:
                print("[SYNC LOI]")
                traceback.print_exc()

    async def apply_presence(self):
        """Đặt trạng thái hiển thị: chủ bot đổi được bằng DM `!trangthai: ...` (lưu trong DB)."""
        data = helpers.load_presence(await db.get_kv(0, "presence"))
        data["text"] = data["text"].replace("{servers}", str(len(self.guilds)))
        await self.change_presence(activity=helpers.build_activity(data),
                                   status=helpers.PRESENCE_STATUS[data["status"]])

    async def on_ready(self):
        print(f"[READY] Dang nhap thanh cong: {self.user} (id={self.user.id})")
        print(f"[READY] Dang phuc vu {len(self.guilds)} server")
        await self.apply_presence()

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        """Báo lỗi lệnh slash thân thiện thay vì để người dùng thấy 'ứng dụng không phản hồi'."""
        original = getattr(error, "original", error)
        if isinstance(error, app_commands.CheckFailure) and str(error) == "blacklisted":
            msg = "🚫 Bạn (hoặc server này) đã bị chặn sử dụng bot. Nếu nghĩ đây là nhầm lẫn, dùng `/support` để khiếu nại."
        elif isinstance(error, app_commands.TransformerError):
            msg = "Không dùng được lựa chọn đó. Hãy chọn một thành viên đang ở trong server (lệnh này không chạy trong DM)."
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏳ Từ từ thôi, thử lại sau **{error.retry_after:.0f}s** nhé."
        elif isinstance(error, app_commands.NoPrivateMessage):
            msg = "Lệnh này chỉ dùng được trong server thôi nhé."
        elif isinstance(error, (app_commands.MissingPermissions, app_commands.CheckFailure)):
            msg = "Bạn không có quyền dùng lệnh này 🙅"
        else:
            print(f"[LENH LOI] /{getattr(interaction.command, 'name', '?')}: {type(original).__name__}: {original}")
            traceback.print_exception(type(original), original, original.__traceback__)
            msg = "😵 Có lỗi xảy ra khi chạy lệnh này, thử lại sau nhé."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass


def create_bot(privileged: bool = True) -> GeminiBot:
    intents = discord.Intents.default()
    # Hai intent này là "Privileged": phải bật trong Developer Portal -> Bot
    intents.message_content = privileged
    intents.members = privileged

    safe_mentions = discord.AllowedMentions(everyone=False, roles=False, users=True)
    bot = GeminiBot(
        command_prefix="!",
        intents=intents,
        allowed_mentions=safe_mentions,
        help_command=None,
    )
    bot.start_time = START_TIME
    return bot


# Bot hiện tại (được thay thế khi phải khởi tạo lại với intents hạn chế)
bot = create_bot()


# ---------------- Web server giúp Render thấy service "còn sống" ----------------
async def handle_health(request: web.Request) -> web.Response:
    return web.json_response(
        {
            "status": "alive",
            "bot": str(bot.user) if bot.user else "starting",
            "uptime_seconds": int(time.time() - START_TIME),
            "guilds": len(bot.guilds),
            "version": config.BOT_VERSION,
        }
    )


async def start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", handle_health)
    app.router.add_get("/healthz", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", config.PORT)
    await site.start()
    print(f"[WEB] Health server chay o port {config.PORT}")
    return runner


async def keep_alive():
    """Tự gọi URL public của service mỗi 10 phút để Render free không ngủ (ngủ sau 15 phút)."""
    url = config.KEEPALIVE_URL
    if not url:
        return
    print(f"[KEEPALIVE] Tu ping {url} moi {config.KEEPALIVE_INTERVAL}s")
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        while True:
            await asyncio.sleep(config.KEEPALIVE_INTERVAL)
            try:
                async with session.get(url) as resp:
                    print(f"[KEEPALIVE] ping -> {resp.status}")
            except Exception as e:
                print(f"[KEEPALIVE LOI] {e}")


# ---------------- Chạy bot ----------------
async def pause(stop: asyncio.Event, seconds: float) -> bool:
    """Đợi `seconds` giây; trả về True ngay khi có yêu cầu tắt."""
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
        return True
    except asyncio.TimeoutError:
        return False


def retry_after(error) -> float:
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return min(float(headers.get("Retry-After", 0)), 3600.0)
    except (TypeError, ValueError):
        return 0.0


async def run_bot(stop: asyncio.Event):
    """Chạy bot. Lỗi đăng nhập / mạng thì đợi rồi thử lại, không để process chết liên tục
    (Render khởi động lại liên tục sẽ làm Discord chặn IP lâu hơn)."""
    global bot
    privileged = True
    wait = 60

    while not stop.is_set():
        try:
            async with bot:
                await bot.start(config.DISCORD_TOKEN)
            return
        except discord.PrivilegedIntentsRequired:
            if not privileged:
                raise
            print(
                "\n[LOI INTENTS] Chua bat Privileged Intents! Vao "
                "https://discord.com/developers/applications -> app cua ban -> Bot -> "
                "bat 'MESSAGE CONTENT INTENT' va 'SERVER MEMBERS INTENT' -> Save, roi Restart service.\n"
                "[LOI INTENTS] Tam thoi chay che do han che (chi tra loi khi @mention/DM, "
                "bo loc tu cam se khong hoat dong)."
            )
            privileged = False
            bot = create_bot(privileged=False)
            continue
        except discord.LoginFailure:
            print("[LOI TOKEN] DISCORD_TOKEN sai hoac da bi reset. Lay token moi o Developer Portal -> Bot -> "
                  "Reset Token, cap nhat Environment tren Render (service tu khoi dong lai).")
            await stop.wait()   # không thử lại bằng token sai
            return
        except discord.HTTPException as e:
            if e.status != 429 and e.status < 500:
                raise
            delay = max(wait, retry_after(e))
            print(f"[DISCORD {e.status}] Dang nhap bi tu choi (429 thuong do IP chung cua Render). "
                  f"Doi {delay:.0f}s roi thu lai...")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            delay = wait
            print(f"[MANG] {type(e).__name__}: {e}. Doi {delay:.0f}s roi thu lai...")
        if await pause(stop, delay):
            return
        wait = min(wait * 2, 900)
        bot = create_bot(privileged=privileged)


async def shutdown(task: asyncio.Task):
    """Render gửi SIGTERM rồi chờ 30s: sao lưu dữ liệu xong mới đóng bot."""
    print("[TAT] Nhan tin hieu dung, dang sao luu...")
    if bot.is_ready():
        try:
            await asyncio.wait_for(persist.send_backup(bot, "Sao lưu trước khi bot khởi động lại"), timeout=20)
        except Exception as e:  # noqa: BLE001
            print(f"[BACKUP LOI] {type(e).__name__}: {e}")
    try:
        await asyncio.wait_for(bot.close(), timeout=5)
    except Exception as e:  # noqa: BLE001
        print(f"[TAT] {type(e).__name__}: {e}")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def main():
    if not config.DISCORD_TOKEN:
        raise RuntimeError("Thieu DISCORD_TOKEN trong Environment Variables!")
    if not config.GEMINI_API_KEY:
        print("[CANH BAO] Thieu GEMINI_API_KEY - chuc nang AI se loi.")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:   # Windows
            pass
    runner = await start_web_server()   # mở port trước để Render coi service đã sẵn sàng
    keepalive_task = asyncio.create_task(keep_alive())  # giữ tham chiếu để không bị GC
    try:
        # Khi deploy, bản cũ còn chạy thêm ~60s rồi mới nhận SIGTERM: đợi nó tắt và sao lưu xong
        # rồi mới đăng nhập, tránh trả lời 2 lần và khôi phục nhầm bản cũ.
        if config.STARTUP_DELAY > 0:
            print(f"[KHOI DONG] Doi {config.STARTUP_DELAY:.0f}s cho ban cu tat han...")
            if await pause(stop, config.STARTUP_DELAY):
                return
        task = asyncio.create_task(run_bot(stop))
        stopper = asyncio.create_task(stop.wait())
        await asyncio.wait({task, stopper}, return_when=asyncio.FIRST_COMPLETED)
        if stop.is_set():
            await shutdown(task)
        else:
            stopper.cancel()
            task.result()   # lỗi không lường trước -> thoát để Render khởi động lại
    finally:
        keepalive_task.cancel()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
