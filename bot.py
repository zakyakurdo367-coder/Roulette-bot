import asyncio
import io
import math
import os
import random
import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="+", intents=intents)

PALETTE = [
    (168, 28, 36),
    (28, 128, 78),
    (32, 58, 118),
    (175, 110, 22),
    (95, 38, 122),
]


def get_font(size: int):
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "arial.ttf",
        "DejaVuSans-Bold.ttf",
    ]
    for path in font_candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def generate_wheel_image(
    players: dict[int, discord.Member],
    winner_slot: int | None = None,
    rotation_deg: float = 0.0,
) -> discord.File:
    size = 760
    center = size // 2
    radius = 310

    img = Image.new("RGBA", (size, size), (20, 21, 25, 255))
    draw = ImageDraw.Draw(img)

    draw.ellipse(
        [center - radius - 16, center - radius - 16, center + radius + 16, center + radius + 16],
        fill=(32, 34, 40, 255),
        outline=(212, 175, 55, 255),
        width=4,
    )

    slots = sorted(players.keys())
    n = max(1, len(slots))
    step = 360.0 / n

    font_label = get_font(17)
    font_center = get_font(22)

    for idx, slot in enumerate(slots):
        start_angle = -90 + rotation_deg + idx * step
        end_angle = start_angle + step
        color = PALETTE[idx % len(PALETTE)]

        draw.pieslice(
            [center - radius, center - radius, center + radius, center + radius],
            start=start_angle,
            end=end_angle,
            fill=color,
            outline=(235, 235, 240, 255),
            width=2,
        )

        mid_rad = math.radians(start_angle + step / 2)
        text_r = radius * 0.65
        tx = center + text_r * math.cos(mid_rad)
        ty = center + text_r * math.sin(mid_rad)

        short_name = players[slot].display_name[:10]
        label = f"{slot}-{short_name}"
        bbox = draw.textbbox((0, 0), label, font=font_label)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        draw.text((tx - w / 2, ty - h / 2), label, fill=(255, 255, 255, 255), font=font_label)

    hub_r = 72
    draw.ellipse(
        [center - hub_r, center - hub_r, center + hub_r, center + hub_r],
        fill=(18, 19, 22, 255),
        outline=(212, 175, 55, 255),
        width=4,
    )
    center_text = f"#{winner_slot}" if winner_slot is not None else "ROULETTE"
    tb = draw.textbbox((0, 0), center_text, font=font_center)
    draw.text(
        (center - (tb[2] - tb[0]) / 2, center - (tb[3] - tb[1]) / 2),
        center_text,
        fill=(255, 255, 255, 255),
        font=font_center,
    )

    pointer = [
        (center + radius + 34, center - 18),
        (center + radius + 34, center + 18),
        (center + radius + 2, center),
    ]
    draw.polygon(pointer, fill=(255, 215, 0, 255), outline=(15, 15, 15, 255))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return discord.File(buf, filename="roulette_wheel.png")


class KickSelectView(discord.ui.View):
    def __init__(self, game: "RouletteGame", active_slot: int, double_mode: bool = False):
        super().__init__(timeout=30)
        self.game = game
        self.active_slot = active_slot
        self.double_mode = double_mode
        self.targets_to_pick = 2 if double_mode else 1
        self.picked_slots: list[int] = []
        self.resolved = False

        other_slots = [s for s in sorted(game.players.keys()) if s != active_slot]
        for slot in other_slots[:20]:
            member = game.players[slot]
            btn = discord.ui.Button(
                label=f"{slot} {member.display_name[:14]}",
                style=discord.ButtonStyle.secondary,
                row=min((slot - 1) // 5, 3),
            )
            btn.callback = self._make_kick_callback(slot)
            self.add_item(btn)

        if not double_mode and len(other_slots) >= 2:
            dk_btn = discord.ui.Button(
                label="Double Kick",
                style=discord.ButtonStyle.primary,
                row=4,
            )
            dk_btn.callback = self._double_kick_callback
            self.add_item(dk_btn)

        wd_btn = discord.ui.Button(
            label="Withdraw",
            style=discord.ButtonStyle.danger,
            row=4,
        )
        wd_btn.callback = self._withdraw_callback
        self.add_item(wd_btn)

    def _is_active_player(self, interaction: discord.Interaction) -> bool:
        actor = self.game.players.get(self.active_slot)
        if not actor or interaction.user.id != actor.id:
            asyncio.create_task(
                interaction.response.send_message("It's not your turn!", ephemeral=True)
            )
            return False
        return True

    def _make_kick_callback(self, target_slot: int):
        async def callback(interaction: discord.Interaction):
            if not self._is_active_player(interaction) or self.resolved:
                return
            if target_slot in self.picked_slots:
                await interaction.response.send_message("You already selected this player.", ephemeral=True)
                return

            self.picked_slots.append(target_slot)
            if len(self.picked_slots) < self.targets_to_pick:
                await interaction.response.send_message(
                    f"1st player selected. Choose the **2nd player** ({len(self.picked_slots)}/2).",
                    ephemeral=True,
                )
                return

            self.resolved = True
            self.stop()
            eliminated_names = []
            for s in self.picked_slots:
                removed = self.game.players.pop(s, None)
                if removed:
                    eliminated_names.append(f"**#{s}** {removed.mention}")

            await interaction.response.edit_message(
                content=f"💥 Eliminated player(s): {', '.join(eliminated_names)}",
                view=None,
            )
            self.game.action_event.set()

        return callback

    async def _double_kick_callback(self, interaction: discord.Interaction):
        if not self._is_active_player(interaction) or self.resolved:
            return
        new_view = KickSelectView(self.game, self.active_slot, double_mode=True)
        await interaction.response.edit_message(
            content=f"⚡ {interaction.user.mention} chose **Double Kick**! Select **2 players** to kick one by one:",
            view=new_view,
        )

    async def _withdraw_callback(self, interaction: discord.Interaction):
        if not self._is_active_player(interaction) or self.resolved:
            return
        self.resolved = True
        self.stop()
        removed = self.game.players.pop(self.active_slot, None)
        name_txt = removed.mention if removed else "Player"
        await interaction.response.edit_message(
            content=f"🏳️ {name_txt} (**#{self.active_slot}**) withdrew from the game!",
            view=None,
        )
        self.game.action_event.set()

    async def on_timeout(self):
        if self.resolved:
            return
        self.resolved = True
        removed = self.game.players.pop(self.active_slot, None)
        if self.game.channel:
            msg = f"⏰ Time's up! **#{self.active_slot}** ({removed.mention if removed else 'Player'}) was eliminated."
            await self.game.channel.send(msg)
        self.game.action_event.set()


class LobbyView(discord.ui.View):
    def __init__(self, game: "RouletteGame"):
        super().__init__(timeout=300)
        self.game = game
        self.slot_buttons: dict[int, discord.ui.Button] = {}

        for slot in range(1, 21):
            row = (slot - 1) // 5
            btn = discord.ui.Button(
                label=str(slot),
                style=discord.ButtonStyle.secondary,
                row=row,
            )
            btn.callback = self._make_slot_callback(slot)
            self.slot_buttons[slot] = btn
            self.add_item(btn)

        rand_btn = discord.ui.Button(label="Random join", style=discord.ButtonStyle.success, row=4)
        rand_btn.callback = self._random_join
        self.add_item(rand_btn)

        leave_btn = discord.ui.Button(label="Leave the game", style=discord.ButtonStyle.danger, row=4)
        leave_btn.callback = self._leave_game
        self.add_item(leave_btn)

        start_btn = discord.ui.Button(label="Start", style=discord.ButtonStyle.primary, row=4)
        start_btn.callback = self._start_game
        self.add_item(start_btn)

    def _remove_user_if_joined(self, user_id: int):
        for s, m in list(self.game.players.items()):
            if m.id == user_id:
                del self.game.players[s]

    def _refresh_buttons(self):
        for slot, btn in self.slot_buttons.items():
            if slot in self.game.players:
                btn.label = f"{slot} {self.game.players[slot].display_name[:8]}"
                btn.style = discord.ButtonStyle.primary
            else:
                btn.label = str(slot)
                btn.style = discord.ButtonStyle.secondary

    def _build_lobby_embed(self) -> discord.Embed:
        lines = []
        for slot in range(1, 21):
            if slot in self.game.players:
                lines.append(f"`{slot:02d}` : {self.game.players[slot].mention}")
        desc = "\n".join(lines) if lines else "*No players yet. Press a number from 1 to 20!*"
        return discord.Embed(
            title="🎰 ROULETTE LOBBY",
            description=f"**Participating players: ({len(self.game.players)}/20)**\n\n{desc}",
            color=discord.Color.blurple(),
        )

    def _make_slot_callback(self, slot: int):
        async def callback(interaction: discord.Interaction):
            if self.game.started:
                await interaction.response.send_message("The game has already started!", ephemeral=True)
                return
            if slot in self.game.players and self.game.players[slot].id != interaction.user.id:
                await interaction.response.send_message(f"Slot **{slot}** is already taken!", ephemeral=True)
                return

            self._remove_user_if_joined(interaction.user.id)
            self.game.players[slot] = interaction.user
            self._refresh_buttons()
            await interaction.response.edit_message(embed=self._build_lobby_embed(), view=self)

        return callback

    async def _random_join(self, interaction: discord.Interaction):
        if self.game.started:
            await interaction.response.send_message("The game has already started!", ephemeral=True)
            return
        free_slots = [s for s in range(1, 21) if s not in self.game.players]
        if not free_slots:
            await interaction.response.send_message("All slots are full!", ephemeral=True)
            return

        self._remove_user_if_joined(interaction.user.id)
        chosen = random.choice(free_slots)
        self.game.players[chosen] = interaction.user
        self._refresh_buttons()
        await interaction.response.edit_message(embed=self._build_lobby_embed(), view=self)

    async def _leave_game(self, interaction: discord.Interaction):
        if self.game.started:
            await interaction.response.send_message("You cannot leave after the game has started.", ephemeral=True)
            return
        self._remove_user_if_joined(interaction.user.id)
        self._refresh_buttons()
        await interaction.response.edit_message(embed=self._build_lobby_embed(), view=self)

    async def _start_game(self, interaction: discord.Interaction):
        if len(self.game.players) < 2:
            await interaction.response.send_message("At least **2 players** are required to start!", ephemeral=True)
            return
        self.game.started = True
        self.stop()
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="🎲 Starting the game...", view=self)
        asyncio.create_task(self.game.run_game())


class RouletteGame:
    def __init__(self, channel: discord.TextChannel):
        self.channel = channel
        self.players: dict[int, discord.Member] = {}
        self.started = False
        self.action_event = asyncio.Event()

    async def run_game(self):
        while len(self.players) > 1:
            spin_angle = random.uniform(0, 360)
            wheel_file = generate_wheel_image(self.players, rotation_deg=spin_angle)
            spin_msg = await self.channel.send("🎡 Spinning the wheel...", file=wheel_file)

            await asyncio.sleep(2)

            chosen_slot = random.choice(list(self.players.keys()))
            chosen_member = self.players[chosen_slot]

            result_file = generate_wheel_image(
                self.players,
                winner_slot=chosen_slot,
                rotation_deg=spin_angle + 45,
            )
            self.action_event.clear()

            kick_view = KickSelectView(self, active_slot=chosen_slot)
            await spin_msg.delete()
            await self.channel.send(
                content=(
                    f"**{chosen_slot}** - {chosen_member.mention} **you have 30 seconds to choose a player to kick**"
                ),
                file=result_file,
                view=kick_view,
            )

            await self.action_event.wait()

        if len(self.players) == 1:
            win_slot, winner = next(iter(self.players.items()))
            await self.channel.send(
                f"🏆 **WINNER:** **#{win_slot}** {winner.mention} won the game as the last player standing!"
            )
        else:
            await self.channel.send("🛑 Game ended because no players remained.")


@bot.command(name="roulette")
async def roulette_cmd(ctx: commands.Context):
    game = RouletteGame(ctx.channel)
    view = LobbyView(game)
    await ctx.send(embed=view._build_lobby_embed(), view=view)


if __name__ == "__main__":
    token = "MTU3OTU4MDA4MTQ0NDA5ODA1MA.GU9hYI.h51YFgnOCkakuUDPs5Lb5ZYhJMnkhbUINRDBQ8"
    bot.run(token)
