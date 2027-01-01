"""Menu chọn dùng chung: nút bấm / danh sách thả xuống, chỉ người gọi lệnh bấm được."""
import discord


class AuthorView(discord.ui.View):
    def __init__(self, author_id: int, timeout: float = 180):
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.message = None

    async def interaction_check(self, interaction) -> bool:
        if interaction.user.id == self.author_id:
            return True
        await interaction.response.send_message("Menu này của người khác, bạn gõ lệnh để mở menu riêng nhé 😉", ephemeral=True)
        return False

    def button(self, label, callback, style=discord.ButtonStyle.secondary, emoji=None, row=None):
        item = discord.ui.Button(label=label, style=style, emoji=emoji, row=row)
        item.callback = callback
        self.add_item(item)
        return item

    def select(self, placeholder, options, on_pick, row=None):
        """options: danh sách (giá trị, nhãn). on_pick(interaction, giá_trị, nhãn)."""
        item = discord.ui.Select(placeholder=placeholder, row=row,
                                 options=[discord.SelectOption(value=v, label=l[:100]) for v, l in options])

        async def callback(interaction):
            value = item.values[0]
            await on_pick(interaction, value, dict(options)[value])

        item.callback = callback
        self.add_item(item)
        return item

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


async def send(interaction, view: AuthorView, content=None, **kwargs):
    await interaction.response.send_message(content, view=view, **kwargs)
    try:
        view.message = await interaction.original_response()
    except (AttributeError, discord.HTTPException):
        pass
