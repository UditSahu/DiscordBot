import os
import re
import time
import asyncio
import discord
import threading
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.common.exceptions import WebDriverException
from dotenv import load_dotenv


# Load environment variables
load_dotenv()


IG_LOGIN_USERNAME = os.getenv("IG_LOGIN_USERNAME")
IG_LOGIN_PASSWORD = os.getenv("IG_LOGIN_PASSWORD")
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")
IMG_BANNED = "./banned.jpg"
IMG_BACK = "./back.jpg"


intents = discord.Intents.default()
intents.message_content = True


watchlist = {}  # {user_id: {"username": str, "mode": str, "running": bool, "start_time": float}}


def is_valid_instagram_username(username):
    if not (1 <= len(username) <= 30):
        return False
    if not re.match(r"^(?!.*\.\.)(?!.*\.$)[a-zA-Z0-9._]+$", username):
        return False
    return True


def get_announcement_channel(guild, channel_name):
    if guild is None:
        return None
    for channel in guild.text_channels:
        if channel.name.lower() == channel_name.lower():
            return channel
    return None


def instagram_login(driver):
    try:
        driver.get("https://www.instagram.com/accounts/login/")
        time.sleep(4)
        username_input = driver.find_element(By.NAME, "username")
        username_input.send_keys(IG_LOGIN_USERNAME)
        password_input = driver.find_element(By.NAME, "password")
        password_input.send_keys(IG_LOGIN_PASSWORD)
        password_input.submit()
        time.sleep(5)
    except Exception as e:
        print(f"[Login Error] {e}")


def is_instagram_active(driver, username):
    try:
        url = f"https://instagram.com/{username}"
        driver.get(url)
        time.sleep(3)
        page_source = driver.page_source
        if "Sorry, this page isn't available." in page_source:
            return False
        return True
    except WebDriverException as e:
        print(f"[WebDriver Error] {e}")
        return False


def precheck_instagram_status(username):
    options = Options()
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--headless")  # Headless = invisible browser
    options.add_argument("--disable-dev-shm-usage")  # Optional, good for containerized envs
    options.add_argument("--window-size=1920,1080")  # Avoid resolution issues
    driver = webdriver.Chrome(options=options)
    try:
        return is_instagram_active(driver, username)
    finally:
        driver.quit()


def build_embed(username, duration_seconds, status, image_filename):
    hours, rem = divmod(duration_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    duration_str = f"{int(hours)} hours, {int(minutes)} minutes, {int(seconds)} seconds"
    color = discord.Color.green() if status == "unban" else discord.Color.red()
    title = "UNBAN DONE" if status == "unban" else "BAN DONE"
    description = f"User @{username} is back." if status == "unban" else f"User @{username} has been vanished successfully."
    
    embed = discord.Embed(
        title=title,
        description=description,
        color=color
    )
    # Removed followers field
    embed.add_field(name="Time taken", value=duration_str, inline=True)
    embed.set_image(url=f"attachment://{os.path.basename(image_filename)}")
    embed.set_footer(text="Monitoring Status")
    return embed


def monitor_with_browser(username, mode, user_id, command_channel, guild, loop, watcher_data):
    options = Options()
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--headless")  # Headless = invisible browser
    options.add_argument("--disable-dev-shm-usage")  # Optional
    options.add_argument("--window-size=1920,1080")
    driver = webdriver.Chrome(options=options)
    try:
        instagram_login(driver)
        prev_active = is_instagram_active(driver, username)
        monitoring_start_time = watcher_data.get("start_time", time.time())
        while watchlist.get(user_id, {}).get("running"):
            cur_active = is_instagram_active(driver, username)
            if mode == "ban" and prev_active and not cur_active:
                dst_channel = get_announcement_channel(guild, "banned") or command_channel
                duration = int(time.time() - monitoring_start_time)
                embed = build_embed(username, duration, "ban", IMG_BANNED)
                file = discord.File(IMG_BANNED, filename=os.path.basename(IMG_BANNED))
                asyncio.run_coroutine_threadsafe(
                    dst_channel.send(embed=embed, file=file),
                    loop
                )
                watchlist[user_id]["running"] = False
                break
            elif mode == "unban" and not prev_active and cur_active:
                dst_channel = get_announcement_channel(guild, "unbanned") or command_channel
                duration = int(time.time() - monitoring_start_time)
                embed = build_embed(username, duration, "unban", IMG_BACK)
                file = discord.File(IMG_BACK, filename=os.path.basename(IMG_BACK))
                asyncio.run_coroutine_threadsafe(
                    dst_channel.send(embed=embed, file=file),
                    loop
                )
                watchlist[user_id]["running"] = False
                break
            prev_active = cur_active
            time.sleep(2)
    finally:
        driver.quit()


class IGDiscordBot(discord.Client):
    async def on_ready(self):
        print(f"✅ Logged in as {self.user} (ID: {self.user.id})")


    async def on_message(self, message):
        if message.author.bot:
            return


        content = message.content.strip()
        author_id = message.author.id


        if content.startswith("!eyeban") or content.startswith("!eyeunban"):
            parts = content.split(" ", maxsplit=1)
            if len(parts) != 2:
                await message.channel.send("❗ Usage: !eyeban or !eyeunban <instagram_username>")
                return
            cmd, username = parts
            username = username.strip('@ ').lower()


            if not is_valid_instagram_username(username):
                await message.channel.send("❌ Invalid Instagram username.")
                return


            checking = await message.channel.send("🔎 Checking username status...")
            is_active = precheck_instagram_status(username)


            if cmd == "!eyeban" and not is_active:
                await checking.edit(content=f"⚠️ @{username} is already banned.")
                return
            elif cmd == "!eyeunban" and is_active:
                await checking.edit(content=f"⚠️ @{username} is already active.")
                return


            await checking.edit(content=f"👁 Watching @{username} for a {'ban' if cmd == '!eyeban' else 'return'}...")


            watchlist[author_id] = {
                "username": username,
                "mode": "ban" if cmd == "!eyeban" else "unban",
                "running": True,
                "start_time": time.time()
            }


            loop = asyncio.get_event_loop()
            t = threading.Thread(
                target=monitor_with_browser,
                args=(username, watchlist[author_id]["mode"], author_id, message.channel, message.guild, loop, watchlist[author_id]),
                daemon=True
            )
            t.start()


        elif content.startswith("!cancel"):
            if author_id in watchlist and watchlist[author_id]["running"]:
                watchlist[author_id]["running"] = False
                await message.channel.send("❎ Monitoring canceled.")
            else:
                await message.channel.send("ℹ️ No active monitoring to cancel.")


        elif content.startswith("!help"):
            await message.channel.send(
                "📖 **Commands:**\n"
                "`!eyeban <username>` - Notify if the user gets banned\n"
                "`!eyeunban <username>` - Notify if the user returns\n"
                "`!cancel` - Stop monitoring"
            )


# Run the bot
if __name__ == "__main__":
    bot = IGDiscordBot(intents=intents)
    bot.run(DISCORD_BOT_TOKEN)
